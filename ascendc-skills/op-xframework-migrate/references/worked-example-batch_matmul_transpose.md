# Worked Example / 对拍金标准:batch_matmul_transpose

> `batch_matmul_transpose` 在 **两个框架都存在**,因此可作为迁移规则的**免 NPU 回归标尺**:把一侧跑迁移规则,与另一侧已存在版逐行 diff,能复现即规则正确。
> 验证基准(钉死):vllm-ascend@`a55f4cfc`,sgl-kernel-npu@`2351977`。仓更新后重跑前先确认这两个 SHA,或换到当前 ref 重新对拍。

## 真实差异(已逐行核对)

`op_kernel/batch_matmul_transpose_kernel.cpp`(golden 实测 805 行,**行数随版本微变**:如 sgl `b62dc61` cann 8.5 fix 比之前 +1 行)**计算主体逐字节相同**,仅 2 处差异:

| 位置 | sgl-kernel-npu | vllm-ascend |
|------|----------------|-------------|
| include(第 21 行) | `#include "../../utils/kernel/math_utils.h"` | `#include "../../kernels/math_utils.h"` |
| 文件尾 | (无) | 多出 `namespace vllm_ascend { extern void batch_matmul_transpose_impl(void* stream, void* gm_a, void* gm_b, void* gm_c, void* gm_tiling_data, const uint32_t block_dim) { batch_matmul_transpose<<<block_dim, nullptr, stream>>>(gm_a, gm_b, gm_c, gm_tiling_data); } }` |

host/torch 面:

| | sgl-kernel-npu | vllm-ascend |
|---|----------------|-------------|
| 文件 | `op_host/batch_matmul_transpose.cpp`(1 个) | `op_host/batch_matmul_transpose.h`(tiling)+ `batch_matmul_transpose_torch_adpt.h`(torch 面) |
| namespace | `sglang { npu_kernel }` | `vllm_ascend`(torch 面)/ `bmm_trans`(tiling) |
| 函数属性 | `HOST_API void batch_matmul_transpose(...)` | `void batch_matmul_transpose(...)` |
| 启动 | `EXEC_KERNEL_CMD(batch_matmul_transpose, block_dim, tensor_a, tensor_b, tensor_c, tiling_tensor);` | `OpCommand cmd; cmd.SetCustomHandler([=]{ batch_matmul_transpose_impl(stream, gm_a, gm_b, gm_c, gm_tiling_data, block_dim); }); cmd.Run();` |
| tiling 计算 | inline 在 .cpp | `bmm_trans::batch_matmul_transpose_tiling(...)` in `op_host/*.h` |

schema(**两侧不一致**,输出 tensor 的可变标注不同,迁移须处理):
```
sgl :  batch_matmul_transpose(Tensor tensor_a, Tensor tensor_b, Tensor(a!) tensor_c, str? format_mode=None, str? quant_mode=None) -> ()
vllm-ascend:  batch_matmul_transpose(Tensor tensor_a, Tensor tensor_b, Tensor       tensor_c, str? format_mode=None, str? quant_mode=None) -> ()
```
差异:输出 `tensor_c` 在 sgl 标 `Tensor(a!)`(可变/原地写),vllm-ascend 标 plain `Tensor`(漏标可变,upstream 潜在隐患)。迁移**忠实保留源的可变语义**,不要照抄成 plain;规则见 migration-rules「schema 可变标注」。

注册落点:

| 框架 | schema | impl | 声明 | meta | build |
|------|--------|------|------|------|-------|
| vllm-ascend | `torch_binding.cpp` `ops.def(...)` | 同文件 `ops.impl("batch_matmul_transpose", torch::kPrivateUse1, &vllm_ascend::batch_matmul_transpose)` | `ops.h` extern `batch_matmul_transpose_impl` | `torch_binding_meta.cpp` `ops.impl("batch_matmul_transpose", &vllm_ascend::meta::batch_matmul_transpose)` | 顶层 `CMakeLists.txt` 的 `VLLM_ASCEND_CUSTOM_OP` / `VLLM_ASCEND_CUSTOM_OP_EXCLUDE_ASCEND950` 必须登记 kernel cpp |
| sgl | `pytorch_extensions.cpp` `TORCH_LIBRARY_FRAGMENT(npu,m)` `m.def(...)` | 同文件 `TORCH_LIBRARY_IMPL(npu, PrivateUse1, m)` `m.impl(...)` | `include/sgl_kenel_npu_ops.h` | — | `csrc/CMakeLists.txt` 显式列 `batch_matmul_transpose/op_host/batch_matmul_transpose.cpp` + `.../tiling/tiling_data.cpp` |

依赖:kernel `#include "../../mla_preprocess/op_kernel/kernel/{common,hardware,mma,utils,iterator}.h"` —— 依赖 `mla_preprocess` 的 kernel 共享头。两仓都有 mla_preprocess,故迁移单个 batch_matmul_transpose 时该依赖已满足;若目标缺 mla_preprocess,需连带搬这些共享头。

## 对拍流程(Step 6 用)

```bash
# 以 sgl2vllm-ascend 为例:把 sgl 版跑迁移,产出 vllm-ascend 形态,与 vllm-ascend 真实版对比
# normalize 必须同时做三件事(缺一会假阳性,实测两仓 line-ending 不同:sgl=LF,vllm-ascend=CRLF):
#   1) 去 CRLF(\r)  2) 去行尾空白  3) 容忍文件末尾无换行(EOF newline)
norm(){ sed 's/\r$//; s/[ \t]*$//' "$1"; }
diff <(norm 迁移产出/batch_matmul_transpose/op_kernel/batch_matmul_transpose_kernel.cpp) \
     <(norm vllm-ascend/csrc/batch_matmul_transpose/op_kernel/batch_matmul_transpose_kernel.cpp)
```

> **跨仓/跨平台 line-ending 陷阱(实测必踩)**:sgl-kernel-npu 仓为 LF、vllm-ascend 仓为 CRLF。**不归一化 `\r` 直接 `diff`,会报 `1,805c1,825`(每行都"变了")**,看上去像规则把整个 kernel 重写了——其实只是行尾符不同。Windows checkout、或 `git config core.autocrlf` 两仓不一致时一定命中。`normalize` 必须先 `sed 's/\r$//'`。另:vllm-ascend kernel 文件常**末尾无换行**,追加 `{op}_impl` 启动器块后 diff 末行会出现 `\ No newline at end of file`——这是良性噪声,不算计算主体差异。

判定(**前提:对拍两侧必须是版本匹配的基线**,见下):计算主体 0 差异 + 差异仅落在已知三层(include/namespace/启动/注册)→ ✅ 规则正确;出现计算主体差异 → 先排除版本漂移再下结论(见下),确属规则改了计算 → ❌ 规则越界(违反硬约束)。

### ⚠️ 版本匹配前提:计算主体差异 ≠ 一定是规则越界(跨版本实测)

对拍是「源版跑迁移规则 vs 目标已存在版」逐行 diff。**只有当目标已存在版本身就是从这个源版迁来的(版本匹配)时,"计算主体 0 差异"才是规则正确的判据。** 若源 ref 与目标已存在版分属算子历史的不同时点(版本漂移),计算主体会出现**真实的、合法的**差异,这**不是**规则越界。

实测(本算子):
- sgl `batch_matmul_transpose` 在 commit `b62dc61`(2026-01-14,"fix bmm transpose in cann 8.5")给 kernel 加了一行 `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_AIC_ONLY);`(660→661 行)。
- 把**该 fix 之前**的源版(`2730834`)跑迁移规则,与 vllm-ascend golden(对应 fix 之后的源版)对拍,会多出这一行差异。**这是上游版本漂移,不是迁移规则改了计算。**

**正确做法**:出现计算主体差异时,先用 `git -C "$SOURCE_REPO" log -S "$DIFF_SNIPPET" -- "$KERNEL_FILE"` 把差异定位到上游某个 commit;若该 commit 落在「源 ref」与「目标已存在版对应的源 ref」之间 → 判为**预期版本漂移**,在报告里记 source@SHA / target@SHA 与漂移点,**不**算规则越界。只有差异无法归因到任何上游 commit(即规则自己引入的)才是 ❌ 越界。详见 [`migration-rules.md` §版本锚定](migration-rules.md)。
