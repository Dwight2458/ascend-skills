# 通用记忆

> PyTorch 算子接入的通用知识。详细代码模式见 `code_patterns.md`，路径选型见 `path_selection.md`。

## 目录

- 文件命名
- 头文件引用顺序
- namespace
- 函数签名
- EXEC_NPU_CMD 类型自动转换
- 输出 tensor 分配
- 错误处理
- CMake

---

## 文件命名

### 路径 A
- 适配文件：`${OP_NAME_CAMEL}KernelNpuOpApi.cpp`（大驼峰 + `KernelNpuOpApi` 后缀）
- 测试文件：`test_${op_name_snake}.py`

### 路径 B
- 适配头：`${op_name_snake}_torch_adpt.h`（小写蛇形）
- 测试文件：`test_${op_name_snake}.py` 或 `test_npu_${op_name_snake}.py`

### 路径 C
- Kernel：`${op_name_snake}_kernel.asc`
- Host 接入：`${op_name_snake}_torch.cpp`
- 注册：`register.cpp`
- 声明：`ops.h`

---

## 头文件引用顺序

### 路径 A

```cpp
#include "op_plugin/AclOpsInterface.h"     // 1. 回退接口
#include "op_plugin/OpApiInterface.h"      // 2. 自身声明
#include "op_plugin/utils/op_api_common.h" // 3. 工具宏
```

### 路径 B / C ★

```cpp
#include "acl/acl.h"                       // ★ 必须在 torch 之前 (KB-PTA-002)
#include <torch/extension.h>
#include "torch_npu/csrc/core/npu/NPUStream.h"
#include "aclnn_torch_adapter/op_api_common.h"   // 路径 B: EXEC_NPU_CMD 来源
// 路径 C 额外: extern "C" 声明 kernel 入口
```

**为什么顺序敏感**：torch 头里的 `using namespace` 之类的宏会**干扰** ACL 头解析，反过来就会报 `aclrtGetDeviceInfo` 未声明。

---

## namespace

### 路径 A
- opapi 实现：`namespace op_api { ... }`
- aclops 回退：`namespace acl_op { ... }`

### 路径 B / C
- C++ 实现：你的项目 namespace，如 `namespace your_project { ... }`
- Python 端通过 `torch.ops.<NS>.xxx()` 访问，`<NS>` 在 `TORCH_LIBRARY_FRAGMENT(<NS>, m)` 中指定（不一定与 C++ namespace 同名）

---

## 函数签名

### 路径 A
必须与 `op_plugin_functions.yaml` 中 `func:` 声明的签名完全一致。

### 路径 B / C
必须与 `TORCH_LIBRARY_FRAGMENT` 中 `ops.def("xxx(...)")` 声明完全一致。

### 参数类型映射 (所有路径通用)

| ATen schema | C++ 类型 |
|---|---|
| `Tensor` | `const at::Tensor&` |
| `Tensor(a!)` | `at::Tensor&` (可被 in-place 修改) |
| `Tensor?` | `const c10::optional<at::Tensor>&` |
| `int` | `int64_t` |
| `int?` | `c10::optional<int64_t>` |
| `float` | `double` |
| `bool` | `bool` |
| `ScalarType?` | `c10::optional<at::ScalarType>` |
| `Scalar` | `const at::Scalar&` |
| `int[]` | `at::IntArrayRef` |
| `str / str?` | `c10::string_view / c10::optional<c10::string_view>` |

---

## EXEC_NPU_CMD 类型自动转换

宏 `EXEC_NPU_CMD(aclnnXxx, ...)` 自动处理大部分类型，但有边界：

| C++ 类型 | aclnn 类型 | 是否自动 |
|---|---|---|
| `at::Tensor` | `aclTensor*` | ✅ |
| `at::Scalar` | `aclScalar*` | ✅ |
| `at::IntArrayRef` | `aclIntArray*` | ✅ |
| `c10::optional<at::Tensor>` | `aclTensor*` 或 nullptr | ✅ |
| `int64_t` / `float` / `bool` | 同名 | ✅ |
| `at::ScalarType` | `aclDataType` | ❌ **手动转**：`npu_preparation::convert_to_acl_data_type(dtype)` |
| `std::string / c10::string_view` | — | ❌ **手动转 int**（写一个 string→enum 映射函数） |

不在表里的类型 → 编译报 `no matching function for call to 'ConvertType(...)'`，参考 KB-PTA-001。

---

## 输出 tensor 分配

### 路径 A (用 OpPreparation,保留 NPU format)

```cpp
// 同 shape 同 dtype
npu_preparation::apply_tensor_without_format(self);
// 同 shape 不同 dtype
npu_preparation::apply_tensor_without_format(self.sizes(), self.options().dtype(at::kFloat));
// 不同 shape
npu_preparation::apply_tensor_without_format(output_size, self.options());
```

### 路径 B / C (普通 at::empty 系列)

```cpp
// 同 shape 同 dtype  (✅ 推荐)
at::empty_like(self);

// 同 shape 不同 dtype
at::empty(self.sizes(), self.options().dtype(at::kFloat));

// 不同 shape
at::empty(output_size, self.options());

// ❌ 禁用 at::zeros_like — 与 EXEC_NPU_CMD/kernel 调度可能乱序 (stream_sync.md 方式 7)
```

如果需要清零，用 `at::empty_like(self).zero_()` 或在 kernel 内做。

---

## 错误处理

```cpp
TORCH_CHECK(condition, "error message" + OPS_ERROR(ErrCode::TYPE));
```

常用 ErrCode：`TYPE`、`VALUE`、`PARAM`、`NOT_SUPPORT`。

**典型校验项**:
- `self.is_privateuseone()` —— 入参在 NPU 上
- `self.scalar_type() == at::kFloat` —— dtype 校验
- `self.numel() > 0` —— 非空 tensor
- `self.dim() >= 2` —— 维度下界

---

## CMake

### 路径 A
无需修改：op-plugin 使用 `FILE(GLOB ...)` 自动收集 `ops/opapi/` 下所有 .cpp。

### 路径 B
自有项目的 `csrc/CMakeLists.txt`，链接 `ascendcl` + `aclnn` 系列即可，**不需要** `ascendc_runtime`（因为不走 `<<<>>>`）。

### 路径 C
双 target (原有 `add_executable` + 新增 `add_library(... SHARED ...)`)、`set(CMAKE_CXX_STANDARD 17)`(torch 要求)、`npu-arch=dav-2201`(A2/A3) 或 `dav-3510`(A5)、链接 `ascendc_runtime`（`<<<>>>` 展开依赖）+ `ascendcl` + `tiling_api` + `register` + `platform` 等。SKILL.md "路径 C" 章节有完整库列表。
