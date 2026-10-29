# 目标投影:→ vllm-ascend(方向 sgl2vllm-ascend)

> 把算子搬进 `vllm-ascend/csrc/`。namespace `vllm_ascend`,torch_library `_C_ascend`。
> 实测基准:vllm-ascend@`a55f4cfc`,样本 `batch_matmul_transpose`、`mla_preprocess`。

## 目录

- 产出文件结构
- `<op>_torch_adpt.h`(torch 接入层)
- `op_host/<op>.h` + kernel 启动器
- 注册 patch
- 构建登记
- vllm-ascend 常用 include

## 产出文件结构

```
csrc/<op>/
├── op_kernel/<op>_kernel.cpp        计算主体(原样)+ 尾部追加 vllm_ascend::{op}_impl 启动器
├── op_host/<op>.h                   tiling 逻辑(头形态,如 namespace bmm_trans)
├── op_host/common*.h, tiling/*      tiling 辅助(按源拆分)
└── <op>_torch_adpt.h                torch 接入层(OpCommand)

# 共享文件改动(patch):
csrc/torch_binding.cpp        # include adpt 头 + ops.def(schema) + ops.impl(PrivateUse1)
csrc/ops.h                    # extern 声明 {op}_impl
csrc/torch_binding_meta.cpp   # meta 假实现 + Meta 注册  ★ vllm-ascend 独有,必做
```

## ① `<op>_torch_adpt.h`(torch 接入层)

namespace `vllm_ascend`,thin wrapper:做 tiling → 取裸指针 → `OpCommand` 启动。真实骨架(batch_matmul_transpose):

```cpp
#ifndef {OP_UPPER}_TORCH_ADPT_H
#define {OP_UPPER}_TORCH_ADPT_H
#include "op_host/<op>.h"
namespace vllm_ascend {
void <op>(const at::Tensor &a, /*...*/, c10::optional<c10::string_view> mode) {
    auto [tiling_tensor, block_dim] = bmm_trans::<op>_tiling(a, /*...*/);
    void *gm_a = a.data_ptr(); /* ...其余裸指针... */
    void *gm_tiling = tiling_tensor.data_ptr();
    aclrtStream stream = c10_npu::getCurrentNPUStream().stream();
    at_npu::native::OpCommand cmd; cmd.Name("<op>");
    cmd.SetCustomHandler([=]() -> int { <op>_impl(stream, gm_a, /*...*/, gm_tiling, block_dim); return 0; });
    cmd.Run();
}
}  // namespace vllm_ascend
#endif
```

- optional 入参用 `at::empty({1}, opts)` 兜底(见 `mla_preprocess_torch_adpt.h`)。
- 多输出返回 `std::forward_as_tuple(out0, out1, ...)`。

### 多 dtype entry adapter 完整骨架(N6,实测 tri_inv 双 dtype)

源若多 kernel entry,adapter 必须 if/else if/else **三路显式分发**到对应 `<entry>_impl`。**不要用 `[=]` 默认捕获**,改用显式列出所有捕获变量(避免 `this`/局部变量被意外捕获导致 lambda lifetime bug):

```cpp
void tri_inv(const at::Tensor &x, at::Tensor &out) {
    auto [tiling_tensor, block_dim] = bmm_trans::tri_inv_tiling(x);
    void *gm_x = x.data_ptr();
    void *gm_out = out.data_ptr();
    void *gm_tiling = tiling_tensor.data_ptr();
    aclrtStream stream = c10_npu::getCurrentNPUStream().stream();

    at_npu::native::OpCommand cmd; cmd.Name("tri_inv");
    if (x.scalar_type() == at::kHalf) {
        cmd.SetCustomHandler([stream, gm_x, gm_out, gm_tiling, block_dim]() -> int {
            tri_inv_col_sweep_fp16_impl(stream, gm_x, gm_out, gm_tiling, block_dim);
            return 0;
        });
    } else if (x.scalar_type() == at::kFloat) {
        cmd.SetCustomHandler([stream, gm_x, gm_out, gm_tiling, block_dim]() -> int {
            tri_inv_col_sweep_fp32_impl(stream, gm_x, gm_out, gm_tiling, block_dim);
            return 0;
        });
    } else {
        TORCH_CHECK(false, "tri_inv: unsupported dtype ", x.scalar_type());
    }
    cmd.Run();
}
```

报告**必列**:每个 entry → 对应 `<entry>_impl` 是否都 extern 进 `ops.h` 且都在 patch B 里。

## ② `op_host/<op>.h` + kernel 启动器

- `op_host/<op>.h`:把 sgl `op_host/<op>.cpp` 里的 **tiling 计算**(shape 校验、`GetPpMatmulTiling`、tiling memcpy/from_blob)抽成头形态函数,如 `namespace bmm_trans { auto <op>_tiling(...) -> {tiling_tensor, block_dim}; }`。include 改 vllm-ascend 形态(`kernel_tiling/kernel_tiling.h`、`tiling/platform/platform_ascendc.h`、`tiling/tiling_data.h`、`common*.h`)。
- kernel 文件尾**追加**(见 migration-rules §1c):
  ```cpp
  namespace vllm_ascend {
  extern void <op>_impl(void* stream, void* gm_a, /*...*/, const uint32_t block_dim) {
      <op><<<block_dim, nullptr, stream>>>(gm_a, /*...*/);
  }
  }
  ```

> **多 dtype entry**:源若多 kernel(如 tri_inv 的 `_fp16/_fp32`)→ **每个 entry 一个 `<entry>_impl`**,adapter 复制 dtype 分支分别调,`ops.h` 每个 `<entry>_impl` 都 extern。
> **分配返回型**(schema `-> Tensor`,host `at::empty_like`)→ adapter 末尾 `return out;`,且 ③ 的 meta 必须真按 shape 分配(非平凡)。

## ③ 注册(patch)

### `#ifdef VLLM_ENABLE_ATB_AND_DIRECT_KERNELS` 包裹约定(F3,N4 修正)

vllm-ascend 仓内 batch_matmul_transpose / mla_preprocess 等"direct kernel"算子的注册**全部裹在** `#ifdef VLLM_ENABLE_ATB_AND_DIRECT_KERNELS ... #endif` 内。所以本次迁移**所有新算子的 4 处插入**(include adapter 头、ops.def、ops.impl、meta::<op> 定义 + 注册)**都要在 ifdef 块内**,与既有算子注册段共处。

**N4 重要修正**:`VLLM_ENABLE_ATB_AND_DIRECT_KERNELS` 不是用户手动 flag —— 顶层 `CMakeLists.txt:130` 在 `SOC_VERSION != 310p/950` 时自动 add_definitions 加上,用户不需要导出。但生成 patch 时要**显式把插入位置选在该 ifdef 块内**(不能贴到块外,否则 ascend950 编译时 schema 走全注册但 impl 函数体里 include 的 NPU 头会缺失)。

`grep -n "VLLM_ENABLE_ATB_AND_DIRECT_KERNELS" csrc/` 找到既有 ifdef 块边界,新算子的 4 处插入贴到那 4 个块的尾部即可。

### patch A — `csrc/torch_binding.cpp`
顶部加 `#include "<op>/<op>_torch_adpt.h"`(也要裹 ifdef);在 `TORCH_LIBRARY_EXPAND(CONCAT(_C, _ascend), ops)` 块内:
```cpp
#ifdef VLLM_ENABLE_ATB_AND_DIRECT_KERNELS
// ===== Begin op <op> =====
ops.def("<op>(Tensor a, Tensor b, Tensor c, str? format_mode=None, str? quant_mode=None) -> ()");
ops.impl("<op>", torch::kPrivateUse1, &vllm_ascend::<op>);
// ===== End op <op> =====
#endif
```
> `TORCH_LIBRARY_EXPAND`/`CONCAT` 是项目自定义薄包装宏(`csrc/utils.h`),作用是拼出 library 名 `_C_ascend`。

### patch B — `csrc/ops.h`
加 kernel 启动器的 extern 声明:
```cpp
namespace vllm_ascend {
  extern void <op>_impl(void* stream, void* gm_a, /*...*/, const uint32_t block_dim);
}
```

### patch C — `csrc/torch_binding_meta.cpp`(★ vllm-ascend 独有)
vllm-ascend 每个算子都要 meta(fake)实现供 `torch.compile`/shape 推导。实测 `torch_binding_meta.cpp:1557` 注册了 `meta::batch_matmul_transpose`。

1. 在 `namespace vllm_ascend { namespace meta { ... } }` 内写假实现——**只按 schema 推导输出 shape/dtype,不做计算、不分配 device 内存、不调 kernel**:
   ```cpp
   void <op>(const at::Tensor &a, /*...*/) {
       // 校验 + 按输出 schema 用 at::empty(shape, opts) 填好输出 tensor;无返回则原地写 out 参数
   }
   ```
2. 在 Meta 注册块登记:
   ```cpp
   TORCH_LIBRARY_IMPL_EXPAND(CONCAT(_C, _ascend), Meta, ops) {
       ops.impl("<op>", &vllm_ascend::meta::<op>);
   }
   ```
- 输出 shape 从源算子的 InferShape/tiling 逻辑推导。多输出按各自 shape 填。
- 不写 meta → `torch.compile(..., backend="npugraph")` trace 阶段报 `Meta backend not registered`。

## ④ 构建(F2/F14/N2/N3,实战修正:多数算子都要改顶层 CMakeLists.txt)

### 构建框架随版本演进,但 kernel-direct 算子的登记方式是稳定的(实测核对)

vllm-ascend 在 `34235b8`(#8146 "Update custom op build framework",2026-05-11)重写了 csrc 构建,引入 `csrc/cmake/`(`custom_build.cmake`/`gen_ops_info.cmake`)+ 分组子目录(`csrc/{attention,common,moe,gmm,mc2,...}/`)。**但实测核对:这次重写改的是 aclnn-operator 框架(`op_host/CMakeLists.txt` 里 `add_ops_compile_options(OP_NAME ...)` + `target_sources(op_host_aclnn/optiling/opsproto ...)` 那种 msopgen 风算子);本 skill 迁的 kernel-direct 算子(`OpCommand` + `<<<>>>` `_impl`,如 `batch_matmul_transpose`)的登记在 #8146 前后完全一致**——

| kernel-direct 算子的 4 个 build touch point | pre-#8146(172967b) | post-#8146(a55f4cfc) |
|---|---|---|
| 顶层 `VLLM_ASCEND_CUSTOM_OP` set 加 `op_kernel/<op>_kernel.cpp` | ✅ | ✅ |
| 顶层 `VLLM_ASCEND_CUSTOM_OP_EXCLUDE_ASCEND950` set 加同一 cpp | ✅ | ✅ |
| `op_host/tiling/tiling_data.cpp` 进单独 set | ✅(行 44) | ✅(行 93) |
| `include_directories(... csrc/<op>/op_host)` | ✅(行 55) | ✅(行 102) |

> 即 **kernel-direct 算子不需要 per-op `op_host/CMakeLists.txt`(pre/post 都不需要)**;那种 per-op CMakeLists 只属于 aclnn 算子,与本 skill 无关。下面 §④ 的顶层 set 规则对 #8146 前后都适用。

**Step 0.5 preflight(仅用于定位"读哪个版本的 CMakeLists 当模板",不改登记动作)**:
```bash
TARGET_REPO="<target-repo-dir>"
TARGET_SHA="<target-sha>"
git -C "$TARGET_REPO" cat-file -e "$TARGET_SHA":csrc/cmake/custom_build.cmake 2>/dev/null \
  && echo "post-#8146:csrc/cmake/* 已存在,本节顶层 set 规则直接适用" \
  || echo "pre-#8146:无 csrc/cmake/,但 kernel-direct 登记一样——照本节改顶层 VLLM_ASCEND_CUSTOM_OP;以同版本既有 kernel-direct 算子(batch_matmul_transpose/mla_preprocess)为模板核对那 4 个 touch point 的具体行"
```
报告仍须钉死 target@SHA 并注明构建框架代际(影响 patch 锚点行号,见 §版本锚定)。

### 顶层 `CMakeLists.txt` 必改两个 set 列表(F2,N1 合并)

之前文档说"vllm-ascend 多为 glob,通常不改 build" —— 这是错的。实测每个新 kernel cpp 都要追加进顶层 `CMakeLists.txt` 的两个 set 变量:

```cmake
# 顶层 CMakeLists.txt(不是 csrc/CMakeLists.txt)
set(VLLM_ASCEND_CUSTOM_OP
    ...
    csrc/<op>/op_kernel/<op>_kernel.cpp     # ★ 每个新 kernel cpp 都加这里
)

set(VLLM_ASCEND_CUSTOM_OP_EXCLUDE_ASCEND950
    ...
    csrc/<op>/op_kernel/<op>_kernel.cpp     # ★ 同样 cpp 也加到 exclude_ascend950(950 SOC 不编)
)
```

- 不在 `csrc/CMakeLists.txt`,在仓库顶层
- 两个 set **都要加**(忘记 EXCLUDE_ASCEND950 → ascend950 平台 build 会去编不支持的 kernel 报 SOC mismatch)
- Adapter 头(`<op>_torch_adpt.h`)和 op_host 文件由 glob 包含,**不需要**进 set,只 kernel cpp 进
- build patch 因此必有 `CMakeLists.txt.patch`(顶层),不是"通常不需"

### `BUILD_<MODULE>_MODULE` flag 双 target_compile_definitions(F14)

若算子有 conditional `#ifdef BUILD_LORA_MODULE` 包裹,**host + device 都要 set definition**:
```cmake
target_compile_definitions(vllm_ascend_C       PRIVATE BUILD_LORA_MODULE)
target_compile_definitions(vllm_ascend_kernels PRIVATE BUILD_LORA_MODULE)
```
只设一个 → 一侧 schema 注册了,另一侧 kernel 没编进 binary,运行 `RuntimeError: undefined symbol`。

### Incremental rebuild(N2,N3)—— 不要用 `bash build_aclnn.sh`

实战教训:
- `bash build_aclnn.sh` 是给 **CANN aclnn .run 安装器**用的,不是 torch extension。kernel-direct 算子(走 `OpCommand + SetCustomHandler`)用这个会构建错 target 导致 .so 缺符号
- `pip install -e .` 默认 `COMPILE_CUSTOM_KERNELS=1`,触发 **30min 全量 aclnn rebuild**,迭代调试时不可接受

**正确做法**(incremental rebuild):
```bash
cmake --build build/temp.<platform>/ --target vllm_ascend_C -j 16     # 只 rebuild host 部分
cmake --build build/temp.<platform>/ --target vllm_ascend_kernels -j 16  # 只 rebuild kernel 部分
# 手动 cp 产出 .so 到 site-packages(避免再次跑 pip install 触发 aclnn)
cp build/temp.<platform>/vllm_ascend_C.cpython-<py>.so "<python-site-packages>/vllm_ascend/"
```

报告里给用户的 build 指令必须用 `cmake --build --target`,**不要**给 `bash build_aclnn.sh`。

## vllm-ascend 常用 include(供改写参考)
`torch_npu/csrc/...`、`kernels/types.h`(`AscendType`)、`acl/acl.h`、`kernel_tiling/kernel_tiling.h`、`tiling/platform/platform_ascendc.h`。
**不要**带入 sgl 的 `torch_helper.h` / `defines.h` / `aclrtlaunch_*.h`。
