# 迁移差异规则(三层 · 双向)

> 本文件是**框架无关的通用规则**;每个目标的落地细节见 `target-vllm-ascend.md` / `target-sgl-kernel-npu.md`。
> 规则基于实测算子 `batch_matmul_transpose`(vllm-ascend@`a55f4cfc` / sgl@`2351977`)与 `mla_preprocess`,新踩的差异补回本文件。

## 总览:同一算子两框架对照

| 维度 | vllm-ascend | sgl-kernel-npu | 层 |
|------|-------------|----------------|----|
| C++ namespace | `vllm_ascend` | `sglang { npu_kernel }` | ① |
| 算子目录内 include 根 | `csrc/kernels/`、`csrc/<op>/...` | `csrc/utils/`、`csrc/<op>/...` | ① |
| kernel 启动 | kernel 文件尾 `{op}_impl` 用 `<<<blk,nullptr,stream>>>`;adapter 用 `OpCommand+SetCustomHandler` 调 `_impl` | host.cpp 用 `EXEC_KERNEL_CMD(op, blk, tensors...)` + `aclrtlaunch_{op}.h` | ①② |
| op_host 形态 | 拆成 `op_host/{op}.h`(tiling 头)+ `{op}_torch_adpt.h`(torch 面) | 合成单个 `op_host/{op}.cpp`(tiling+torch 面) | ② |
| host 函数属性 | 普通 `void` | `HOST_API void`(`__attribute__((visibility("default")))`) | ② |
| 传参形态 | adapter 取 `void* = tensor.data_ptr()` 传裸指针 | 宏直接传 `at::Tensor` | ② |
| schema 注册宏 | `TORCH_LIBRARY_EXPAND(CONCAT(_C,_ascend), ops)` 里 `ops.def(...)` | `TORCH_LIBRARY_FRAGMENT(npu, m)` 里 `m.def(...)` | ③ |
| impl 绑定 | 同块 `ops.impl(name, torch::kPrivateUse1, &vllm_ascend::{op})` | `TORCH_LIBRARY_IMPL(npu, PrivateUse1, m)` 里 `m.impl(...)` | ③ |
| 声明头 | `csrc/ops.h`(extern `{op}_impl`) | `include/sgl_kenel_npu_ops.h`(`{op}` 声明) | ③ |
| meta/fake 注册 | **必需**:`torch_binding_meta.cpp` + `TORCH_LIBRARY_IMPL_EXPAND(...,Meta,ops)` | **无** | ③ |
| 构建登记 | **顶层 `CMakeLists.txt`** 的 `VLLM_ASCEND_CUSTOM_OP` + `VLLM_ASCEND_CUSTOM_OP_EXCLUDE_ASCEND950` 两个 set **必改**(详见 [`target-vllm-ascend.md` §④](target-vllm-ascend.md)) | **`csrc/CMakeLists.txt`** 的 `FILE(GLOB OP_SRCS ...)` **显式列 .cpp** | ③ |

---

## 命名模型 · 多核 · 输出模式(先搞清,否则整段错位)

### 一个算子有 4 个可不同的名字(实测 tri_inv)

| 名字 | tri_inv 实例 | 来源 |
|------|--------------|------|
| 目录名 | `tri_inv` | `csrc/<dir>/` |
| schema 注册名(用户 API)| `triangular_inverse` | `m.def("triangular_inverse(Tensor x) -> Tensor")` |
| host impl 函数名 | `tri_inv_col_sweep` | `m.impl("triangular_inverse", TORCH_FN(...::tri_inv_col_sweep))` |
| kernel entry 名(可多个)| `tri_inv_col_sweep_fp16` / `_fp32` | `extern "C" __global__` + `aclrtlaunch_<entry>.h` |

- 四者**可以两两不同**。schema 名是用户 API → 迁移**两边保持一致**;impl 函数名 / kernel entry 名可原样保留。
- `aclrtlaunch` 头名 = **kernel entry 名**,不是 op 名:`aclrtlaunch_<entry>.h`(多 entry 多个头)。
- 迁移第一步先抽出这张映射表(从源 `m.def`/`m.impl`/CMake/kernel `__global__`),后续 namespace/注册/启动都据此走。

#### 名字背离 — 13 算子批量实测(F9)

不要假设 `<dir>/op_host/<dir>.cpp` —— 实测 13 算子 5 个背离:

| 目录 | schema 注册名 | host .cpp 名 | 说明 |
|------|---------------|-----------|------|
| `tri_inv` | `triangular_inverse` | `tri_inv_col_sweep_tiling.cpp` | 目录/schema/host fn 三不同 |
| `alloc_extend` | `alloc_extend` | `alloc_extend_tiling.cpp` | host 文件名带 `_tiling` 后缀 |
| `build_tree_kernel_efficient` | `build_tree_kernel_efficient` | `build_tree_kernel.cpp` | host 比目录短一截 |
| `cache_loc_assign` | `cache_loc_assign` | (与 `cache_loc_update` 共目录) | 同目录两 schema 共享一个 kernel binary,见下文 |
| `lora` 目录 | `bgmv_shrink`/`bgmv_expand`/`sgmv_*` 等 8 个 | 多个 `_tiling.cpp` | 一个目录 N 算子 |

**实操**:Step 0 enumerate 必须从源仓的 CMake `set(...)` / `m.def(...)` / `__global__` 抓真实文件名,不要从目录名脑补。

### 多核 dtype 特化

一个算子常按 dtype 拆多个 kernel entry,host 里 runtime 分发(实测 tri_inv):
```cpp
if (dtype == at::kHalf)       EXEC_KERNEL_CMD(<op>_fp16, blk, ...);
else if (dtype == at::kFloat) EXEC_KERNEL_CMD(<op>_fp32, blk, ...);
```
迁到 vllm-ascend:**每个 entry 一个 `<entry>_impl` 启动器**(kernel 尾)+ adapter 复制同样 dtype 分支(`<<<>>>` 调对应 entry)+ `ops.h` 每个 `<entry>_impl` 都 extern。**别只搬一个 entry**。

### 输出模式:in-place vs 分配返回(决定 schema/adapter/meta)

| 模式 | 实例 | schema | host 签名 | vllm-ascend adapter | vllm-ascend meta |
|------|------|--------|-----------|---------------------|------------------|
| in-place | batch_matmul_transpose | `... Tensor(a!) c) -> ()` | 调用方传入 `c`,写入 | 无返回 | 平凡(几乎不分配)|
| 分配返回 | tri_inv | `(Tensor x) -> Tensor` | `at::empty_like` 分配并 return | `return out;` | **必须按 shape 推导分配**(此处=empty_like)|
| 复合(部分 in-place + alloc 第三个返回值) | apply_token_bitmask(实测 vllm-ascend) | `(Tensor logits, Tensor(a!) bitmask) -> Tensor mask_info` | 写入 bitmask + 分配并返回 mask_info | `return mask_info;` 且原地写 bitmask | **bitmask 不分配(平凡),mask_info 真分配** |

迁移**忠实保留源的输出模式**;分配型算子的 meta 不平凡,要真做 shape 推导;复合模式两件事都要做(adapter 同时 in-place 写 + return,meta 同时校验 in-place tensor + 分配新 tensor)。

---

## 第①层:算子源文件内的规则化改动

**硬约束:`op_kernel/` 的计算主体(`__global__ __aicore__` 函数体、PpMatmul 类、tiling 数学)逐字节保留。** 只动下面三类。

### 1a. namespace 替换

| 方向 | from | to |
|------|------|----|
| sgl2vllm-ascend | `namespace sglang {` + `namespace npu_kernel {`(配对 `}`)| `namespace vllm_ascend {` |
| vllm-ascend2sgl | `namespace vllm_ascend {` | `namespace sglang {` + `namespace npu_kernel {` |

注意 sgl 是**双层** namespace,vllm-ascend 是单层;替换时要处理对应的两个/一个闭合 `}`。`using namespace pp_matmul;` 等内部 using 两边一致,保留。

**LLM 高频漏修自检清单(F13,catlass 实测漏了 4 处)**:替换完 `namespace` 顶层声明后必须 grep 残留的限定名:
```bash
# 把这些非 namespace 块、但带 sglang::npu_kernel:: 的位置全部找出来,逐处确认是否需要改
grep -rn "sglang::npu_kernel::" <op>/ \
  | grep -v 'namespace sglang' | grep -v 'using namespace'
# 高发位置: reinterpret_cast<sglang::npu_kernel::Foo*>(...) / static_cast / enum 比较
#           friend class sglang::npu_kernel::Bar; / 函数模板默认参数
```
反向迁移(vllm-ascend → sgl)同样:`grep -rn "vllm_ascend::" <op>/ | grep -v 'namespace vllm_ascend'` 找深层位置。漏改一处编译可能不报错(模板实例化时才崩),但 runtime cryptic。

### 1b. include 路径映射

实测样本(`batch_matmul_transpose_kernel.cpp` 第 21 行):

| sgl 路径 | vllm-ascend 路径 |
|----------|-----------|
| `../../utils/kernel/math_utils.h` | `../../kernels/math_utils.h` |
| `../../mla_preprocess/op_kernel/kernel/*.h`(共享) | 同名同相对位置(两边都在 `<op>/op_kernel/kernel/`) |

> 映射表是**长尾**,不要假设只有一条。做法:迁移时 `grep '#include "'` 列出全部相对 include,逐个在目标仓定位同名头(`git -C "$TARGET_REPO" ls-files | grep "<basename>"`),建立本次映射;新增映射补回本表。

### 1c. kernel 启动尾巴(增删)

- **vllm-ascend 侧** kernel 文件**末尾多一段** host 启动器(sgl 没有):
  ```cpp
  namespace vllm_ascend {
  extern void {op}_impl(void* stream, void* gm_a, /*...*/, const uint32_t block_dim) {
      {op}<<<block_dim, nullptr, stream>>>(gm_a, /*...*/);
  }
  }
  ```
- **sgl 侧**无此段,启动靠 host.cpp 的 `EXEC_KERNEL_CMD` + 构建生成的 `aclrtlaunch_{op}.h`。

| 方向 | 对 kernel 文件尾的动作 |
|------|------------------------|
| sgl2vllm-ascend | **追加** `{op}_impl` 启动器块(裸指针签名,`<<<>>>` 启动) |
| vllm-ascend2sgl | **删除** `{op}_impl` 启动器块(改由 host.cpp 的 `EXEC_KERNEL_CMD` 启动);**连同其前的空行分隔符一并删**(块前通常有 2 个空行,只删 `namespace` 起的部分会残留尾部空行,对拍出现假差异) |

> **反向对拍已实测**:vllm golden 跑反向规则(删 `_impl` 尾块 + include 改回 sgl 路径)能精确复现 sgl golden(计算主体 0 差异)。版本漂移判据(上条 §1)是**双向对称**的:反向迁同样会因源版漂移出现合法的计算主体差异(实测把 vllm golden 反向迁 vs sgl pre-cann8.5,同样在 line 661 多出 `KERNEL_TASK_TYPE_DEFAULT`),处理方式一致——先归因到上游 commit 再判越界。

#### Monolithic `#include "*.cpp"` 反模式(F8 警告)

源仓里如果看到 driver kernel.cpp 内 `#include "<op>_impl.cpp"`(把实现整段 include 进编译单元),这是 sgl 仓的旧风格,**迁到 vllm-ascend 时不要原样保留**:
- `vllm-ascend` build 多为 glob,impl.cpp 会被独立编译 → 同符号双定义 linker error
- 正确做法:把 impl.cpp **改名为 impl.h** 并去掉显式 include 后缀,driver 改 `#include "<op>_impl.h"`,impl 函数加 `static inline` 或放进匿名 namespace

#### 多 dtype/多 shape 用宏分发(F12,实测 mega_chunk_gdn 7 变体)

dtype × shape 组合多时,源里常用宏分发,典型骨架:
```cpp
// driver kernel cpp(对外 entry,多个 __global__)
#include "mega_chunk_gdn_impl.h"

#define DEFINE_KERNEL(SUFFIX, DTYPE, SHAPE) \
  extern "C" __global__ __aicore__ void mega_chunk_gdn_##SUFFIX(...) { \
    mega_chunk_gdn_impl<DTYPE, SHAPE>(...); \
  }

DEFINE_KERNEL(fp16_small,  half,  64)
DEFINE_KERNEL(fp16_large,  half,  256)
DEFINE_KERNEL(bf16_small,  bfloat16, 64)
// ... 7 变体
```
迁移规则:driver cpp 保留(只换 namespace),impl.h 保留(逐字节),**追加的 `{op}_impl` 启动器要按每个变体 entry 一个**(参见 multi-dtype entry 规则)。报告里列出全部变体名 + 对应 `aclrtlaunch_<entry>.h`。

---

## 第②层:适配/绑定层(按目标重写,非替换)

torch 面与 op_host 的「拆 / 合」是本层核心,且与启动方式绑定:

```
vllm-ascend 形态(3 块)                          sgl 形态(1 块)
─────────────────────────                 ─────────────────────────
op_host/{op}.h        ← tiling 逻辑(头)    op_host/{op}.cpp  ← tiling + torch 面
{op}_torch_adpt.h     ← torch 面 + OpCmd      (HOST_API, namespace sglang::npu_kernel)
op_kernel/..._impl    ← <<<>>> 启动器          EXEC_KERNEL_CMD(op, blk, tensors...)
```

**启动调用的等价变换**(同一算子真实对照):

```cpp
// vllm-ascend: {op}_torch_adpt.h
auto [tiling_tensor, block_dim] = bmm_trans::{op}_tiling(/*tensors,opts*/);
void *gm_a = tensor_a.data_ptr(); /* ... 取裸指针 ... */
at_npu::native::OpCommand cmd; cmd.Name("{op}");
cmd.SetCustomHandler([=]() -> int { {op}_impl(stream, gm_a, /*...*/, block_dim); return 0; });
cmd.Run();

// sgl: op_host/{op}.cpp
/* ...同样的 tiling 计算 inline... 得到 tiling_tensor, block_dim ... */
EXEC_KERNEL_CMD({op}, block_dim, tensor_a, tensor_b, tensor_c, tiling_tensor);  // 直接传 Tensor
```

tiling **计算逻辑两边一致**(都算 `PpMatmulTilingData` / 调 `GetPpMatmulTiling`),只是 vllm-ascend 放在 `op_host/{op}.h` 的 `bmm_trans::{op}_tiling()`,sgl inline 在 .cpp。迁移时**搬运 tiling 计算、改变其落点与封装**,不改算法。

**风险点(报告必列)**:`{op}_impl` 的裸指针**顺序**与 `EXEC_KERNEL_CMD` 的 Tensor 顺序必须一致,workspace/tiling 指针不能漏;optional 入参在 vllm-ascend adapter 里要用 `at::empty({1})` 兜底(见 `mla_preprocess` 实例)。

---

## 第③层:集中注册 + 构建(生成 patch)

详细写法见各 target 文档。**patch 数量规则**:

- patch 数由**目标框架**决定,**与方向、算子个数无关**。每次迁移 ≈ **3 个共享文件 patch**。
- **→ vllm-ascend**:`ops.h`(声明)+ `torch_binding.cpp`(def+impl)+ `torch_binding_meta.cpp`(meta);**+ 顶层 `CMakeLists.txt`(必改 `VLLM_ASCEND_CUSTOM_OP` set,详见 target-vllm-ascend.md §④)**。
- **→ sgl**:`include/sgl_kenel_npu_ops.h`(声明)+ `pytorch_extensions.cpp`(def+impl)+ `csrc/CMakeLists.txt`(build 登记);无 meta。
- **批量**:N 个算子搬到同一目标 → 仍是这 3-4 个 patch 文件,每个里追加 N 段。

#### 批量段落规范(F10,N 算子共享 patch 的可读性)

N 算子追加到同一 patch 文件时段落混乱难 review。约定:
1. **算子按 schema 字典序**排列(不按迁移者顺序、不按目录顺序)
2. 每段顶尾用注释边界:
   ```cpp
   // ===== Begin op <schema_name> =====
   ops.def("<schema_name>(... ) -> ...");
   ops.impl("<schema_name>", torch::kPrivateUse1, &vllm_ascend::<schema_name>);
   // ===== End op <schema_name> =====
   ```
3. 同一文件多处需要插入(如 `ops.h` 的 extern 声明 + `torch_binding.cpp` 的 def 块 + impl 块)→ **每处都用同名边界注释**,便于全文档定位某算子全部痕迹

这样 review 一眼 `grep "Begin op <name>"` 看到该算子在 3 个 patch 文件里的全部插入位置。

### schema 可变标注(易错,实测两侧不同)

ATen schema 用 `!` 标记被写入的 tensor:`Tensor!`(匿名可变)或 `Tensor(a!)`(具名 alias)。**两仓都混用两种风格**,没有简单 from→to 规则。实测 `batch_matmul_transpose` 输出 `tensor_c`:sgl 标 `Tensor(a!)`,vllm-ascend 标 plain `Tensor`(漏标)。

规则:
1. 从**源 schema 标注** + **host 签名**(非 const `at::Tensor&` = 被写)判定哪些 tensor 是输出/原地写。
2. 在目标 schema 里**忠实保留这份可变语义**(选目标常用风格,语义优先);**不要**因为目标某个兄弟算子写成 plain 就跟着漏标。
3. 若发现源/目标对同一语义标注不一致(如上 vllm-ascend 漏标),按"正确可变语义"写,并在报告里标注该 upstream 不一致点。

---

## 依赖(共享头)处理

算子常 `#include` 其它算子/公共目录的头。实测:`batch_matmul_transpose_kernel.cpp` 依赖 `../../mla_preprocess/op_kernel/kernel/{common,hardware,mma,utils,iterator}.h`。

规则:
1. 列出算子全部相对 include,分类:私有 / 共享 / 框架基础设施。
2. 每个**共享头**在目标 ref 上检查是否已存在(`git -C "$TARGET_REPO" ls-files | grep "<basename>"`)。
3. 缺失的共享头 → 放进 `_shared/` 一并交付;**批量迁移时跨算子去重**(同一共享头只交一份)。
4. 框架基础设施头(vllm-ascend 的 `kernels/types.h`/`AscendType`;sgl 的 `defines.h`/`torch_helper.h`)目标仓自带,不搬,但要确认源算子对它们的用法在目标侧有等价物,否则报告标记 blocker。

### F1 跨算子共享头 = `_shared/` + `include_directories` patch(实测 lora 4 算子共用 lora_common_kernel.h)

批量迁 `lora/` 目录的 8 个算子时,4 个 bgmv_*/sgmv_* 都 `#include "../lora_common_kernel.h"`。处理:

1. 把 lora_common_kernel.h 放进 `<迁移输出>/_shared/lora_common_kernel.h`(去重后**只一份**)
2. 算子源里相对 include 改成对 `_shared/` 的路径(如 `<vllm-ascend>/csrc/_shared/lora_common_kernel.h`)
3. 顶层或 csrc 的 CMakeLists.txt 加 `include_directories(${PROJECT_SOURCE_DIR}/csrc/_shared)` —— **这是新增的 patch 类型**,跨算子迁移时高频出现
4. 报告里列出共享头依赖图(哪些算子用了它,哪个算子 own 它)

### F6 sgl-only host helper(torch_helper.h / common_tiling.h / host_utils.h)做最小 YAGNI shim

sgl-kernel-npu 仓的 host helper(`csrc/utils/torch_helper.h` 提供 `EXEC_KERNEL_CMD`、`common_tiling.h` 提供 PpMatmul 辅助等)是 sgl 独有的。**反向迁移 sgl → vllm-ascend 时不要把整个 helper 都搬过去(YAGNI)**:
- 列出迁的算子**实际用到的符号**(`grep -E "EXEC_KERNEL_CMD|GetPpMatmulTiling|..." <op>/`),做一份最小 shim 放进 `_shared/sgl_compat.h`
- shim 里只声明 / 内联实现**用到的那几个**,不抄整个 helper
- 报告里列出 shim 里出现的所有符号 + 来源 sgl 路径,便于 review

---

## 同目录多 schema 算子(F4,实测 cache_loc 目录)

源仓里可能一个目录注册了**多个 schema 但共享同一份 kernel binary**(实测 `cache_loc_assign` + `cache_loc_update` 同目录,kernel.cpp 内带两个 `__global__`)。处理:

1. **主算子**(选目录里第一个 schema,通常也是被其它 schema include 的那个):正常迁,放 kernel/tiling/op_host/adapter 全套
2. **副算子**:**只**写自己的 `torch_adpt.h`,顶部 `#include "../<主算子目录>/op_host/<主算子>.h"`,复用主算子的 tiling 函数 + kernel entry
3. 副算子的 schema/注册照写,但**不重复**给副算子写 op_kernel/op_host;尤其 `TORCH_LIBRARY_IMPL` 不要在副算子那里再写一次同名块(同 binary 内多次 IMPL 同名会 PyTorch 报 `RegistrationError`)
4. CMakeLists.txt(→sgl)只列**主算子**的 host .cpp,副算子的 host fn 写在主算子 .cpp 内 → 副算子 schema 自动随主算子 binary 一起编进来

### F5 纯 host 算子(无 op_kernel,只 op_host,如 transfer_kv_dim_exchange)

源仓极少数算子**完全没有 NPU kernel**,只是封装 host 侧的 aclnn API 或 cpu-side data juggling(实测 `transfer_kv_dim_exchange`)。这类算子:

- **跳过 §1c kernel 启动尾巴规则**(根本没 kernel)
- **跳过 §1b kernel include 路径映射**(没 op_kernel/)
- **跳过多 dtype dispatch**(host 直接 if/else 调底层 API)
- **跳过 vllm-ascend 的 `OpCommand + SetCustomHandler`**(没 kernel 启动);adapter 直接调用 host fn 即可:
  ```cpp
  // <op>_torch_adpt.h
  void <op>(const at::Tensor &x, /*...*/) {
      <op>_host_impl(x, /*...*/);   // 调底层 host API,不走 OpCommand
  }
  ```
- meta 注册仍要写(走 schema 路由就要 meta)
- 报告里标 "纯 host 算子(no NPU kernel)",避免 review 时困惑"为何没 kernel"

---

## 版本锚定

- 源算子按 **source-ref** 读(signature/结构会随版本漂移,不读 main)。
- 目标共享文件按 **target-ref** 读,patch 针对 target-ref 生成 → `git apply`/PR 不冲突。
- 报告钉死 `source@SHA / target@SHA`。
- "净新"判定在 target-ref 上做(某算子在 `vllm-ascend@v0.15` 没有、`@main` 有 → 结论不同)。**实测翻转很频繁**:vllm-ascend `torch_binding.cpp` 注册 schema 数 30(2026-04-02)→ 64(05-28)→ 65(06-13),~2 月 +34 个;如 `inplace_partial_rotary_mul`/`moe_gating_top_k_hash` 在 4 月 ref 净新、6 月 main 已存在。净新校验**必须钉 SHA**,不能用"现在 main 有没有"代替,报告写清在哪个 SHA 判的。
- **patch 锚点随时间失效**:共享注册文件漂移快——实测 vllm-ascend `torch_binding.cpp` 2 周 `+63/-198`(`batch_matmul_transpose` 注册行 2377→2228)、`torch_binding_meta.cpp` `+109/-16`。patch 只对生成时的 target-ref 干净;PR review 后 main 漂移会冲突。→ merge 前用 `git apply --check --3way` 对**当前 target HEAD** 复检,冲突就基于新 HEAD 重新生成。详见 [SKILL Step 5](../SKILL.md)。

### 跨版本易踩点(实测补充)

1. **对拍基线也要版本匹配(否则误判规则越界)**:Step 6.1 金标准对拍 = 「源版跑迁移 vs 目标已存在版」。计算主体出现差异时**不要立刻判规则越界**——先用 `git -C "$SOURCE_REPO" log -S "$DIFF_SNIPPET" -- "$KERNEL_FILE"` 把差异归因到上游 commit;若它落在「源 ref」与「目标已存在版对应源 ref」之间,即**合法版本漂移**(实测:sgl `batch_matmul_transpose` 的 cann 8.5 fix `b62dc61` 给 kernel +1 行)。只有无法归因到任何上游 commit 的差异才是规则越界。详见 [worked-example §版本匹配前提](worked-example-batch_matmul_transpose.md)。

   **0. 先确认对拍样本没跨仓 fork(实测 `mla_preprocess`)**:同名算子两仓可能早已各自演进成不同算子——实测 `mla_preprocess` 两仓 schema 入参不同(sgl `gamma0/beta0` vs vllm `descale0/gamma1/beta1`)、kernel entry 签名不同、mix 变体 2 vs 4、主 kernel diff 185 行。**这种已 fork 的算子既不能当对拍标尺(假阳性淹没),也不在迁移范围(out-of-scope)**。当前唯一干净的字节级对拍标尺是 `batch_matmul_transpose`。判规则越界前,排除顺序:跨仓发散 → line-ending(去 `\r`)→ 版本漂移 → 才是越界。

2. **构建框架随版本演进,但 kernel-direct 登记稳定(实测核对,勿误判)**:vllm-ascend 在 `34235b8`(#8146,2026-05-11)重写了 csrc 构建(引入 `csrc/cmake/` + 分组子目录)。**实测核对:重写的是 aclnn-operator 框架;本 skill 迁的 kernel-direct 算子(OpCommand+`_impl`)的登记 #8146 前后完全一致**——顶层 `VLLM_ASCEND_CUSTOM_OP`/`EXCLUDE_ASCEND950` set + tiling_data.cpp set + `include_directories(op_host)` 这 4 个 touch point pre(172967b)/post(a55f4cfc)都一样,**不需要 per-op `op_host/CMakeLists.txt`**(那是 aclnn 算子专属)。所以 §④ 顶层 set 规则对 #8146 前后都适用;preflight(见 target-vllm-ascend.md §④)只用于定位"拿哪个版本的既有 kernel-direct 算子当模板核对行号",不改登记动作。

3. **跨仓 line-ending 差异**:对拍 normalize 必须去 `\r`(sgl=LF / vllm-ascend=CRLF,不去会假报"整文件都变了")。见 [worked-example §对拍流程](worked-example-batch_matmul_transpose.md)。
