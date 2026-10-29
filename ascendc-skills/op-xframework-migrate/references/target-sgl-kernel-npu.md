# 目标投影:→ sgl-kernel-npu(方向 vllm-ascend2sgl)

> 把算子搬进 `sgl-kernel-npu/csrc/`。namespace `sglang::npu_kernel`,torch_library `npu`。
> 实测基准:sgl-kernel-npu@`2351977`,样本 `batch_matmul_transpose`、`mla_preprocess`。

## 产出文件结构

```
csrc/<op>/
├── op_kernel/<op>_kernel.cpp        计算主体(原样);删除 vllm_ascend::{op}_impl 启动器尾巴
├── op_host/<op>.cpp                 tiling + torch 面 合成一个 .cpp(HOST_API)
└── op_host/tiling/*                 tiling 数据(按源)

# 共享文件改动(patch):
csrc/pytorch_extensions.cpp     # TORCH_LIBRARY_FRAGMENT(npu) 里 m.def;TORCH_LIBRARY_IMPL(npu,PrivateUse1) 里 m.impl
include/sgl_kenel_npu_ops.h     # 声明 host 函数         (注意文件名是 kenel 拼写)
csrc/CMakeLists.txt             # FILE(GLOB OP_SRCS ...) 显式追加 op_host/*.cpp
```
> sgl **无 meta**,不产出 `torch_binding_meta` 类文件。

## ① `op_host/<op>.cpp`(tiling + torch 面合一)

把 vllm-ascend 的 `op_host/<op>.h`(tiling)+ `<op>_torch_adpt.h`(torch 面)**合成单个 .cpp**,namespace `sglang::npu_kernel`,函数加 `HOST_API`,启动用 `EXEC_KERNEL_CMD`。真实骨架(batch_matmul_transpose):

```cpp
#include "acl/acl.h"
#include "kernel_tiling/kernel_tiling.h"
#include "tiling/platform/platform_ascendc.h"
#include "tiling/tiling_data.h"
#include "defines.h"                       // HOST_API
#include "torch_helper.h"                  // EXEC_KERNEL_CMD
#include "common_tiling.h"
#include "aclrtlaunch_<kernel_entry>.h"    // 每个 kernel entry 一个;dtype 特化则多个

namespace sglang { namespace npu_kernel {
using namespace pp_matmul;

HOST_API void <op>(const at::Tensor &a, /*...*/, c10::optional<c10::string_view> mode) {
    /* ...tiling 计算(从 vllm-ascend op_host/<op>.h 搬来,逻辑不变):shape 校验、GetPpMatmulTiling、
       tiling memcpy 到 device、at::from_blob 得到 tiling_tensor、算出 block_dim... */
    EXEC_KERNEL_CMD(<op>, block_dim, a, b, c, tiling_tensor);   // 直接传 at::Tensor
}
}}  // namespace npu_kernel / sglang
```

- `HOST_API` = `__attribute__((visibility("default")))`,定义在 `csrc/utils/defines.h`。
- `EXEC_KERNEL_CMD(kernel_name, blockdim, ...)` 定义在 `csrc/utils/torch_helper.h`,内部封装 `aclrtlaunch_<op>.h` 的直调,**入参传 at::Tensor**(不是裸指针)。
- 参数校验风格用 `TORCH_CHECK`;mode 字符串→枚举用 `unordered_map` + `value_or(default)`(见样本)。
- **多 dtype kernel**:一个算子常按 dtype 拆多 entry(实测 tri_inv:`tri_inv_col_sweep_fp16`/`_fp32`),host 里 `if (dtype==kHalf) EXEC_KERNEL_CMD(<entry>_fp16,...) else if (kFloat) ...`;每 entry 配一个 `aclrtlaunch_<entry>.h`。schema 注册名 / impl 函数名 / kernel entry 名可三者不同(见 migration-rules「命名模型」)。
- **分配返回型**(schema `-> Tensor`):host `at::Tensor out = at::empty_like(x); ...; return out;`(实测 tri_inv)。

## ② kernel 文件

计算主体原样;**删除** vllm-ascend 尾部的 `namespace vllm_ascend { extern void <op>_impl(...) { <op><<<...>>>(...); } }` 整段(sgl 不用它,启动走 `EXEC_KERNEL_CMD`)。include 路径按 migration-rules §1b 反向映射(如 `kernels/math_utils.h` → `utils/kernel/math_utils.h`)。

## ③ 注册(patch)

### patch A — `csrc/pytorch_extensions.cpp`
两个块各加一行:
```cpp
// 在 TORCH_LIBRARY_FRAGMENT(npu, m) 块内 —— 注册 schema
m.def("<op>(Tensor a, Tensor b, Tensor(a!) c, str? format_mode=None, str? quant_mode=None) -> ()");

// 在 TORCH_LIBRARY_IMPL(npu, PrivateUse1, m) 块内 —— 绑定实现
m.impl("<op>", TORCH_FN(sglang::npu_kernel::<op>));
```
> 多文件向 `npu` namespace 注册用 `_FRAGMENT`。输出用 `Tensor(a!)` 标注 inplace/out。

### patch B — `include/sgl_kenel_npu_ops.h`
加 host 函数声明(注意文件名 `kenel` 是仓库既有拼写,照用):
```cpp
void <op>(const at::Tensor &a, /*...*/, c10::optional<c10::string_view> mode);
```

### patch C — `csrc/CMakeLists.txt`(★ sgl 必做)
sgl 用 `FILE(GLOB OP_SRCS ...)` **显式列每个算子的 host .cpp**(非通配)。追加:
```cmake
${PROJECT_OP_SRC_BASE}/<op>/op_host/<op>.cpp
${PROJECT_OP_SRC_BASE}/<op>/op_host/tiling/<op>_tiling.cpp   # 若有独立 tiling .cpp
```
不加 → 算子不参与编译,符号缺失。

## sgl 常用 include(供改写参考)
`defines.h`(HOST_API)、`torch_helper.h`(EXEC_KERNEL_CMD)、`aclrtlaunch_<op>.h`、`tiling/platform/platform_ascendc.h`、`utils/kernel/*.h`。
**不要**带入 vllm-ascend 的 `torch_npu/csrc/...` OpCommand 相关头。
