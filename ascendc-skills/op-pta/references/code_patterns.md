# 适配代码模式参考

> 路径 A 在 op-plugin 中的适配代码模式（模式 1-8），按场景组织。
> 模式 9 是路径 B 的 `*_torch_adpt.h` 通用模板。

## 目录

- 模式 1: 简单 Elementwise（Add 模式，路径 A）
- 模式 2: 带属性的 Unary Op（Gelu 模式，路径 A）
- 模式 3: Reduction Op（Cumsum 模式，路径 A）
- 模式 4: 多输出 Op（LayerNorm 模式，路径 A）
- 模式 5: Custom NPU Op（npu_xxx 模式，路径 A）
- 模式 6: kernel_launch 直接注册（路径 C，提示性）
- 模式 7: 带 Workspace 的算子（路径 A/B）
- 模式 8: 版本分支（路径 A）
- 模式 9: TORCH_LIBRARY + EXEC_NPU_CMD（路径 B 通用模板）
- 常用输出 Shape 推导函数
- 常用类型检查函数

---

## 模式 1: 简单 Elementwise（Add 模式）

特点：两个输入 broadcast、需区分 Tensor/Scalar 输入。

```cpp
#include "op_plugin/AclOpsInterface.h"
#include "op_plugin/OpApiInterface.h"
#include "op_plugin/utils/op_api_common.h"

namespace op_api {
using npu_preparation = at_npu::native::OpPreparation;

at::Tensor add(const at::Tensor& self, const at::Tensor& other, const at::Scalar& alpha) {
    DO_COMPATIBILITY(aclnnAdd, acl_op::add(self, other, alpha));

    auto output_size = op_infer::broadcast_ops_npu_output_size(self, other);
    at::ScalarType result_type = at::native::result_type(self, other);

    at::Tensor result = npu_preparation::apply_tensor_without_format(
        output_size, self.options().dtype(result_type));

    // 区分 Tensor 和 Scalar 输入
    if (other.dim() == 0 && !torch_npu::utils::is_npu(other)) {
        c10::Scalar others = other.item();
        EXEC_NPU_CMD(aclnnAdds, self, others, alpha, result);
    } else {
        EXEC_NPU_CMD(aclnnAdd, self, other, alpha, result);
    }
    return result;
}

// Scalar 重载
at::Tensor add(const at::Tensor& self, const at::Scalar& other, const at::Scalar& alpha) {
    DO_COMPATIBILITY(aclnnAdds, acl_op::add(self, other, alpha));
    auto output_size = op_infer::input_same_output_size(self);
    at::ScalarType result_type = at::native::result_type(self, other);
    at::Tensor result = npu_preparation::apply_tensor_without_format(
        output_size, self.options().dtype(result_type));
    EXEC_NPU_CMD(aclnnAdds, self, other, alpha, result);
    return result;
}

// Inplace
at::Tensor& add_(at::Tensor& self, const at::Tensor& other, const at::Scalar& alpha) {
    DO_COMPATIBILITY(aclnnInplaceAdd, acl_op::add_(self, other, alpha));
    npu_preparation::check_memory({self, other}, {self});
    if (other.dim() == 0 && !torch_npu::utils::is_npu(other)) {
        c10::Scalar other_scalar = other.item();
        EXEC_NPU_CMD(aclnnInplaceAdds, self, other_scalar, alpha);
    } else {
        EXEC_NPU_CMD(aclnnInplaceAdd, self, other, alpha);
    }
    return self;
}

// Out
at::Tensor& add_out(const at::Tensor& self, const at::Tensor& other,
                     const at::Scalar& alpha, at::Tensor& result) {
    DO_COMPATIBILITY(aclnnAdd, acl_op::add_out(self, other, alpha, result));
    auto output_size = op_infer::broadcast_ops_npu_output_size(self, other);
    npu_preparation::check_tensor({self}, result, result, output_size);
    npu_preparation::check_memory({self, other}, {result});
    // ... (same dispatch logic as add())
    return result;
}

}  // namespace op_api
```

**YAML 注册**：
```yaml
  - func: add.Tensor(Tensor self, Tensor other, *, Scalar alpha=1) -> Tensor
    acl_op: all_version
    op_api: all_version
  - func: add.Scalar(Tensor self, Scalar other, Scalar alpha=1) -> Tensor
    acl_op: all_version
    op_api: all_version
  - func: add_.Tensor(Tensor(a!) self, Tensor other, *, Scalar alpha=1) -> Tensor(a!)
    acl_op: all_version
    op_api: all_version
  - func: add.out(Tensor self, Tensor other, *, Scalar alpha=1, Tensor(a!) out) -> Tensor(a!)
    acl_op: all_version
    op_api: all_version
```

---

## 模式 2: 带属性的 Unary Op（Gelu 模式）

特点：有字符串/枚举属性，需做参数转换。

```cpp
namespace op_api {
using npu_preparation = at_npu::native::OpPreparation;

// 属性转换辅助函数
static inline int64_t npu_gelu_approximate_mode(const c10::string_view& approximate) {
    if (approximate == "tanh") return 1;
    return 0;  // "none"
}

at::Tensor gelu(const at::Tensor& self, c10::string_view approximate) {
    DO_COMPATIBILITY(aclnnGeluV2, acl_op::gelu(self, approximate));
    at::Tensor result = npu_preparation::apply_tensor_without_format(self);
    int64_t mode = npu_gelu_approximate_mode(approximate);
    EXEC_NPU_CMD(aclnnGeluV2, self, mode, result);
    return result;
}

at::Tensor& gelu_(at::Tensor& self, c10::string_view approximate) {
    DO_COMPATIBILITY(aclnnInplaceGeluV2, acl_op::gelu_(self, approximate));
    int64_t mode = npu_gelu_approximate_mode(approximate);
    EXEC_NPU_CMD(aclnnInplaceGeluV2, self, mode);
    return self;
}

}  // namespace op_api
```

---

## 模式 3: Reduction Op（Cumsum 模式）

特点：有 dim 参数、可选 dtype 参数、输出 dtype 可能与输入不同。

```cpp
namespace op_api {
using npu_preparation = at_npu::native::OpPreparation;

at::Tensor cumsum(const at::Tensor& self, int64_t dim,
                  c10::optional<at::ScalarType> dtype) {
    DO_COMPATIBILITY(aclnnCumsum, acl_op::cumsum(self, dim, dtype));

    at::Tensor result;
    aclDataType dtype_new = ACL_DT_UNDEFINED;

    if (dtype.has_value()) {
        result = npu_preparation::apply_tensor_without_format(
            self.sizes(), self.options().dtype(dtype.value()));
        dtype_new = npu_preparation::convert_to_acl_data_type(dtype.value());
    } else {
        // 整型默认提升为 int64
        result = at::isFloatingType(self.scalar_type())
            ? npu_preparation::apply_tensor_without_format(self)
            : npu_preparation::apply_tensor_without_format(
                  self.sizes(), self.options().dtype(at::kLong));
        dtype_new = npu_preparation::convert_to_acl_data_type(result.scalar_type());
    }

    EXEC_NPU_CMD(aclnnCumsum, self, dim, dtype_new, result);
    at::namedinference::propagate_names(result, self);
    return result;
}

at::Tensor& cumsum_out(const at::Tensor& self, int64_t dim,
                       c10::optional<at::ScalarType> dtype, at::Tensor& result) {
    DO_COMPATIBILITY(aclnnCumsum, acl_op::cumsum_out(self, dim, dtype, result));
    aclDataType dtype_new = npu_preparation::convert_to_acl_data_type(result.scalar_type());
    EXEC_NPU_CMD(aclnnCumsum, self, dim, dtype_new, result);
    return result;
}

}  // namespace op_api
```

---

## 模式 4: 多输出 Op（LayerNorm 模式）

特点：返回 tuple，多个输出 tensor，optional 输入。

```cpp
namespace op_api {
using npu_preparation = at_npu::native::OpPreparation;

std::tuple<at::Tensor, at::Tensor, at::Tensor> native_layer_norm(
    const at::Tensor& input, at::IntArrayRef normalized_shape,
    const c10::optional<at::Tensor>& weight_opt,
    const c10::optional<at::Tensor>& bias_opt,
    double eps) {
    DO_COMPATIBILITY(aclnnLayerNorm,
        acl_op::native_layer_norm(input, normalized_shape, weight_opt, bias_opt, eps));

    // 处理 optional tensor
    const at::Tensor& weight = c10::value_or_else(weight_opt, [] { return at::Tensor(); });
    const at::Tensor& bias = c10::value_or_else(bias_opt, [] { return at::Tensor(); });

    // 推导 mean/rstd 的 shape
    int64_t axis = input.dim() - normalized_shape.size();
    auto mean_shape = input.sizes().slice(0, axis);

    // 分配输出
    auto output = npu_preparation::apply_tensor_without_format(input);
    auto mean_out = npu_preparation::apply_tensor_without_format(
        mean_shape, input.options().dtype(at::kFloat));
    auto rstd_out = npu_preparation::apply_tensor_without_format(
        mean_shape, input.options().dtype(at::kFloat));

    // 执行
    EXEC_NPU_CMD(aclnnLayerNorm, input, normalized_shape,
                 weight, bias, eps, output, mean_out, rstd_out);

    return std::make_tuple(output, mean_out, rstd_out);
}

}  // namespace op_api
```

---

## 模式 5: Custom NPU Op（npu_xxx 模式，路径 A）

特点：NPU 专有算子，需 `exposed` 标记暴露到 Python。

**YAML**：在 `op_plugin_functions.yaml` 的 `custom:` section 下：
```yaml
custom:
  - func: npu_incre_flash_attention(Tensor query, Tensor key, Tensor value, *, ...) -> Tensor
    op_api: all_version
    exposed: all_version
```

> 注意：以上 `custom:` 是 yaml 顶层 section 标记，**整个文件只写一个** `custom:`，下面挂所有 custom 算子。不要每个算子都写一遍 `custom:`。
> 详见 `aclnn_guide.md §2 Section 划分`。

**C++ 实现**（与 official 类似，但函数名带 `npu_` 前缀）：
```cpp
namespace op_api {

at::Tensor npu_incre_flash_attention(
    const at::Tensor& query, const at::Tensor& key, const at::Tensor& value,
    /* 更多参数 */) {
    DO_COMPATIBILITY(aclnnIncreFlashAttentionV4,
        acl_op::npu_incre_flash_attention(query, key, value, /* ... */));

    at::Tensor attention_out = npu_preparation::apply_tensor_without_format(query);
    EXEC_NPU_CMD(aclnnIncreFlashAttentionV4, query, key, value, /* ... */, attention_out);
    return attention_out;
}

}  // namespace op_api
```

**Python 调用**：
```python
import torch_npu
result = torch_npu.npu_incre_flash_attention(query, key, value, ...)
# 或
result = torch.ops.npu.npu_incre_flash_attention(query, key, value, ...)
```

---

## 模式 6: kernel_launch 直接注册（路径 C，cpp_extension 模式）

> **路径 C** 详细做法见 SKILL.md "路径 C" 章节 + `stream_sync.md`(必读,Stream 同步 8 模式)。
> 本节只展示最小骨架,作为路径选型参考。

特点：不走 aclnn，直接启动 AscendC kernel。**必须手动管理 stream**（见 stream_sync.md 方式 2）。

**Host 适配**（`csrc/host/my_add.cpp`）：
```cpp
#include <torch/torch.h>
#include "utils.h"
#include "aclrtlaunch_add_custom.h"  // AscendC 编译器生成

namespace my_ns {

at::Tensor run_add_custom(const at::Tensor& x, const at::Tensor& y) {
    TORCH_CHECK(x.device().type() == at::DeviceType::PrivateUse1,
                "Input must be on NPU");
    at::Tensor z = at::empty_like(x);
    uint32_t blockDim = 8;
    uint32_t totalLength = x.numel();
    EXEC_KERNEL_CMD(add_custom, blockDim, x, y, z, totalLength);
    return z;
}

}  // namespace my_ns

// Schema 定义
TORCH_LIBRARY_FRAGMENT(npu, m) {
    m.def("my_add(Tensor x, Tensor y) -> Tensor");
}

// NPU 实现注册
TORCH_LIBRARY_IMPL(npu, PrivateUse1, m) {
    m.impl("my_add", TORCH_FN(my_ns::run_add_custom));
}
```

**Python 调用**：
```python
import torch
import torch_npu
import my_add_npu  # 加载扩展

x = torch.randn(1024).npu()
y = torch.randn(1024).npu()
z = torch.ops.npu.my_add(x, y)
```

---

## 模式 7: 带 Workspace 的算子

某些 aclnn API 需要额外的 workspace 内存，`EXEC_NPU_CMD` 宏已自动处理：

```cpp
// EXEC_NPU_CMD 内部流程：
// 1. 调用 aclnnXxxGetWorkspaceSize(inputs..., &workspaceSize, &aclExecutor)
// 2. 若 workspaceSize > 0，分配 workspace tensor
// 3. 调用 aclnnXxx(workspace, workspaceSize, aclExecutor, stream)
//
// → 用户无需手动管理 workspace，直接使用 EXEC_NPU_CMD 即可
EXEC_NPU_CMD(aclnnSomeOp, input, output);
```

---

## 模式 8: 版本分支

```cpp
#include "op_plugin/utils/Version.h"

namespace op_api {

at::Tensor my_op(const at::Tensor& self) {
#if VERSION_BETWEEN(V2R1, V2R6)
    // PyTorch 2.1 ~ 2.6 的实现
    DO_COMPATIBILITY(aclnnMyOp, acl_op::my_op(self));
    at::Tensor result = npu_preparation::apply_tensor_without_format(self);
    EXEC_NPU_CMD(aclnnMyOp, self, result);
    return result;
#else
    // PyTorch 2.7+ 使用 V2 版 API
    DO_COMPATIBILITY(aclnnMyOpV2, acl_op::my_op(self));
    at::Tensor result = npu_preparation::apply_tensor_without_format(self);
    EXEC_NPU_CMD(aclnnMyOpV2, self, result);
    return result;
#endif
}

}  // namespace op_api
```

---

## 模式 9: TORCH_LIBRARY + EXEC_NPU_CMD（路径 B）

特点：算子已有 aclnn API,在自有项目内嵌为 `.so` 提供给 Python 调用,不进 op-plugin。

完整模板见 [`../assets/torch_library_aclnn_template.cpp.tpl`](../assets/torch_library_aclnn_template.cpp.tpl)。

**`<op_name>_torch_adpt.h`** 主实现:

```cpp
#ifndef ${UPPER_SNAKE}_TORCH_ADPT_H
#define ${UPPER_SNAKE}_TORCH_ADPT_H

#include "acl/acl.h"                              // ★ 必须在 torch 之前
#include <torch/extension.h>
#include "aclnn_torch_adapter/op_api_common.h"    // EXEC_NPU_CMD

namespace your_project {

inline at::Tensor npu_${op_name_snake}(
    const at::Tensor& self, /* 其他参数 */)
{
    TORCH_CHECK(self.is_privateuseone(), "self must be on NPU");

    // 输出 tensor 分配
    //   ✅ at::empty / at::empty_like
    //   ❌ at::zeros_like 会与 EXEC_NPU_CMD 调度乱序 (见 stream_sync.md 方式 7)
    at::Tensor result = at::empty_like(self);

    // 调用 aclnn (不需要 DO_COMPATIBILITY, 不需要 npu_preparation, 不需要手写 stream 同步)
    EXEC_NPU_CMD(${ACLNN_API}, self, /* 其他参数 */, result);

    return result;
}

}  // namespace your_project
#endif
```

**`torch_binding.cpp` 注册 schema + PrivateUse1**:

```cpp
#include "<op_dir>/${op_name_snake}_torch_adpt.h"

// schema (TORCH_LIBRARY_EXPAND 是项目自定义薄包装宏,见 csrc/utils.h;不需要宏拼接时用 PyTorch 内建 TORCH_LIBRARY)
TORCH_LIBRARY_EXPAND(CONCAT(_C, _<proj>), ops) {
    ops.def("npu_${op_name_snake}(Tensor self, /* ... */) -> Tensor");
}

// PrivateUse1 (NPU) 实现
TORCH_LIBRARY_IMPL_EXPAND(CONCAT(_C, _<proj>), PrivateUse1, ops) {
    ops.impl("npu_${op_name_snake}", &your_project::npu_${op_name_snake});
}
```

**`torch_binding_meta.cpp` 追加 Meta 实现 + 注册**:

```cpp
namespace your_project::meta {

// Meta 函数: 只推导 shape/dtype, 不分配 device 内存, 不调 EXEC_NPU_CMD
inline at::Tensor ${op_name_snake}_meta(
    const at::Tensor& self, /* ... */)
{
    return at::empty_like(self);     // 简单算子;多输出/shape变化按业务逻辑算
}

}  // namespace your_project::meta

// 集中注册 (与其他算子 meta impl 同一块)
TORCH_LIBRARY_IMPL_EXPAND(CONCAT(_C, _<proj>), Meta, ops) {
    ops.impl("npu_${op_name_snake}", &your_project::meta::${op_name_snake}_meta);
}
```

**Python 调用**:

```python
import torch
import torch_npu
import your_project_python_pkg   # 导入触发 .so load_library 加载

result = torch.ops._C_<proj>.npu_${op_name_snake}(x, ...)
```

**与路径 A 的关键区别**：
- ✅ 无 `DO_COMPATIBILITY`（没有 acl_op 回退概念）
- ✅ 用 `at::empty / at::empty_like`，**不用** `npu_preparation::apply_tensor_without_format`
- ✅ schema 注册在 `torch_binding.cpp`，不在 yaml
- ✅ Meta backend 用 C++ 注册（`TORCH_LIBRARY_IMPL(... , Meta, m)`），不是 Python `_meta_registrations.py`
- ⚠️ 输出 tensor 用 `at::empty` 系列，**禁用** `at::zeros_like`（见 stream_sync.md 方式 7）

### 进阶: DataCopyPad 越界余量 (KB-PTA-007)

当 kernel 用 `DataCopyPad` 且 burst 长度可能小于 32 字节 (NPU MTE 对齐粒度) 时,多核场景下 MTE3 可能**越过 tensor 末尾**写出几字节,引发 OOB 错误。

通用修复:输出 tensor 多分配 `OVER_WRITE_MARGIN` 个 element,再 `narrow` 回原 shape:

```cpp
constexpr int64_t OVER_WRITE_MARGIN = 32;
at::Tensor result = at::empty({size + OVER_WRITE_MARGIN}, options)
                        .narrow(0, 0, size);
```

**判定条件**:`kernel 使用 DataCopyPad` 且 `元素总数 × dtype 字节数 不能整除 32`。常出现在小 batch_size 的 int32 输出。

完整问题描述见 [known_issues.md KB-PTA-007](known_issues.md)。

---

## 常用输出 Shape 推导函数

所有函数在 `op_infer` namespace（定义在 `op_plugin/utils/KernelNpuOutputSize.h`）：

| 函数 | 用途 |
|------|------|
| `input_same_output_size(self)` | 输出与输入同 shape |
| `broadcast_ops_npu_output_size(self, other)` | 两输入 broadcast 后的 shape |
| `reduce_ops_npu_output_size(self, dims, keepdim)` | reduce 后的 shape |
| `transpose_npu_output_size(self, dim0, dim1)` | transpose 后的 shape |
| `cat_npu_output_size(tensors, dim)` | cat 后的 shape |
| `mm_npu_output_size(self, mat2)` | 矩阵乘 shape |
| `bmm_npu_output_size(self, mat2)` | batch 矩阵乘 shape |

## 常用类型检查函数

```cpp
// 类型检查
alpha_check_npu(dtype, alpha);                    // alpha 与 dtype 兼容性
TORCH_CHECK(condition, msg + OPS_ERROR(ErrCode::TYPE));

// 设备检查
torch_npu::utils::is_npu(tensor);                // tensor 是否在 NPU 上

// Scalar 判断
npu_preparation::is_scalar_wrapped_to_tensor(t);  // 是否为标量包装的 tensor
```
