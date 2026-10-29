# Design Plan Contract

Use this reference in op-design Step 4 when generating `$OP_DIR/design_plan.md`. The output must be concrete for the current operator; do not copy this file as a template.

## 目录

- [Required Sections](#required-sections)
- [1 算子概述](#1-算子概述)
- [2 Tiling 策略设计](#2-tiling-策略设计)
- [3 核函数设计](#3-核函数设计)
- [4 数学公式到 AscendC API 的映射](#4-数学公式到-ascendc-api-的映射)
- [5 Kernel 执行流程](#5-kernel-执行流程)
- [6 ascend-op-dataflow 校验清单](#6-ascend-op-dataflow-校验清单)
- [7 性能效率检查清单](#7-性能效率检查清单)
- [DoD 前闸](#dod-前闸)

## Required Sections

`design_plan.md` must include 7 numbered sections:

1. 算子概述
2. Tiling 策略设计
3. 核函数设计
4. 数学公式到 AscendC API 的映射
5. Kernel 执行流程
6. ascend-op-dataflow 校验清单
7. 性能效率检查清单

## 1 算子概述

Must include:

- 功能描述
- 输入输出与数据类型
- 算子类型判定结果 + 依据
- `implementation_family`、`kernel_mode`、`core_split_strategy`
- Vector 算子：`tiling_family`、`tiling_pattern`；非 Vector 写 `not_applicable`
- MIX 算子：`fusion_subtype`；单 MatMul epilogue 还要写 `cv_handoff_mode` 和选择依据；非 MIX 写 `not_applicable`
- `target_soc_shorts`，例如 `["ascend910b", "ascend910_93"]`

## 2 Tiling 策略设计

For Vector, first read `../../op-dev/shared/tiling_family_patterns.md` and fill the corresponding family-specific fields. For Cube/MIX, do not apply Vector tiling rules.

Required common content:

- 形状归一化方式
- 多核切分维度
- UB 切分策略
- 缓冲区规划
- 尾块处理
- 数据类型计算路径
- 不适用分支及原因
- 分核策略：总任务量、使用核数、每核分配方式、Kernel 侧 blockIdx 反算
- 数据对齐：32B / 256B 对齐要求、padding 策略
- 切分与搬运：切分维度、每块大小、UB buffer 分配明细（总和 <= 192KB）、GM workspace 布局
- TilingKey 规划：每个 key 对应的 dtype / 可选输入组合 / Kernel 分支

Vector family-specific fields:

- `elewise`：`totalElements`、`inputBytes`、`alignBytes`、`tileElements`、`tileBytes`、`coreNum`、`blockFormer`、`blockNum`、`blockTail`、`ubFormer`、常规块/尾块 UB loop 字段、数据类型计算路径、`fp32TmpCount` 或 `K`
- `broadcast`：补维后的形状、`shapeLen`、广播标志位、合轴后的维度列表、步长、广播模式、芯片路由、`maxElemNum`、`ubSplitAxis`、`ubFormer`、`ubOuter`、`ubTail`、`fusedProduct`、`blockFormer`、`blockNum`、`blockTail`、`dimProductBeforeUbInner`、`axesInsideUB`，必要时 `scalarFlag` / `schMode` / `nddmaOuterLoopProduct`
- `reduction`：原始形状、归约轴列表、A/R 标记、合轴后形状、`tiling_pattern`、`rLength`、`rLengthAlign`、`tileA0Len`、`alignedCols`、`ubFactorR`、`tmpBufSize`、GroupReduce / Welford / 二分累加 / WithIndex / MultiOutput 字段；若归约后还要对同一行输入做逐元素输出，还必须填写 `postElementwiseUsesReducedInput`、`rowResidentFastPath`、`rowResidentUbBytes`、`rowResidentLiveBuffers`、`gmReadPerRow`、`fallbackTilingPattern`
- `conversion`：仅 `small_channel_transpose` 可继续；填写 `C`、`N`、`tileN`、`tileNA`、`tileNMax`、`repeats`、`totalTiles`、`blockDim`、`tilesPerCore`、偏移表、`curN` 尾块策略、UB 预算、`repeats <= 255`

Family-specific split notes:

- `Vector`：逻辑切分维、`platform.GetCoreNumAiv()`、大小核与 tail 规则
- `Cube single-core`：为什么固定 `SetBlockDim(1)`；`MatmulApiTiling` 参数
- `Cube multi-core`：`MultiCoreMatmulTiling`、`SetDim(...)`、`SetBlockDim(...)`、`singleCoreM/N`、tail 与 offset 反算
- `MIX`：单列方案，不借用 Vector 或 Cube 的分核说明

Cube MatMul requirements:

- Must explicitly choose `baseM` / `baseN`; candidates are `128/128` or `256/64`
- Dynamic or non-16-aligned M/N/K must use:
  - `singleCoreM = min(512, AlignUp(M,16))`
  - `singleCoreN = AlignUp(N,16)`
  - `baseM = max(16, min(baseMCandidate, singleCoreM))`
  - `baseN = max(16, min(baseNCandidate, singleCoreN))`
  - `usedCoreNum = min(ceil(M/singleCoreM) * ceil(N/singleCoreN), platform.GetCoreNumAic())`
  - kernel keeps `SetTail(mUse,nUse,-1)`
- MatMul API chain must cover `MatmulApiTiling` or `MultiCoreMatmulTiling`、`SetAType/SetBType/SetCType/SetBiasType`、`SetShape`、`SetOrgShape`、`SetDim/SetSingleShape`、`SetFixSplit`、`EnableBias`、`SetBufferSpace`

MIX / C-V fusion fields:

- `fusion_subtype`
- stage DAG, for example `MatMul0 -> VectorEpilogue`
- per-MatMul A/B/C/Bias `TPosition`、format、dtype、transpose、shape、tail、split
- C/V handoff: `GetTensorC` LocalTensor, GM workspace ping-pong, or explicit sync
- TilingData fields: at least `TCubeTiling cubeTilingData`; Attention also needs `SoftMaxTiling`
- Workspace layout: per-core region, ping-pong multiplier, alignment unit, total formula
- MIX blockDim formula

## 3 核函数设计

Must include:

- 数据搬运流程：GM->UB / UB->GM 搬运内容、参数、顺序和依赖
- 核内流水：CopyIn / Compute / CopyOut stage, TQue / TBuf, calculation sequence
- Vector skeleton: `Init / Process / CopyIn / Compute / CopyOut`
- Cube skeleton: `Init / Process / CalcOffset` + `REGIST_MATMUL_OBJ` + `SetTensorA/B(/Bias)` + `IterateAll` + `End`
- MIX skeleton by `fusion_subtype`; do not reuse pure Cube skeleton for Vector epilogue paths
- Cube high-level API plan: `ASCENDC_CUBE_ONLY`, `MatmulType` positions/formats/dtypes/transposes, and wait points for async `IterateAll<false>` / `GetTensorC`
- MIX correctness: host `SetCType` and kernel C `TPosition` must match; GM fallback must wait for MatMul output visibility; each `TCubeTiling` must connect host generation, TilingData, and kernel `REGIST_MATMUL_OBJ`

## 4 数学公式到 AscendC API 的映射

Generate a concrete mapping table for the current operator. Use `ascend-op-dataflow.md` for method guidance only; do not copy its text.

## 5 Kernel 执行流程

Generate concrete pseudocode for the current operator. Use `ascend-op-dataflow.md` for stage structure, queue annotations, set/wait style, and cross-core sync judgment.

## 6 ascend-op-dataflow 校验清单

Provide pass/fail + evidence for:

1. 流程中的张量均已定义
2. 执行流程 API 与映射表一致
3. 输入/输出索引空间不混用
4. 对齐空间与 padding 策略正确
5. 无错误 API 映射（如误把 copy 映射为 Concat）
6. 数据流与执行资源匹配（Vector/Cube/MIX）
7. 芯片规格来源于本地环境检测
8. 非默认语义 API 选择有本地依据（文档/头文件/编译验证）

## 7 性能效率检查清单

Provide pass/fail + evidence + action for:

- L2Cache 切分
- 核间负载均衡
- GM<->UB 搬运粒度 `>=16KB`（小 shape 例外需说明）
- A2 GM 起始地址 512B 对齐
- stride 搬运优先于 for-loop DMA
- TPipe 在 kernel 类外创建并传指针
- Vector Counter 模式
- DoubleBuffer 条件判断
- MIX async iteration / ping-pong / `cv_handoff_mode`
- Vector hot-loop 禁 `GetValue` / `Duplicate` / 逐元素标量分支
- Reduction row-resident fast path and `gmReadPerRow=1` when row fits UB
- AR row-batch / side-input resident evaluation
- UB bank conflict trigger items and padding/stride discipline
- Tiling ABI consistency between host `set_*` and kernel reads
- MIX / C-V fusion field completeness

## DoD 前闸

Before leaving op-design:

- [ ] `design_plan.md` has the 7 required sections
- [ ] operator type and entry template are selected
- [ ] `implementation_family` / `kernel_mode` / `core_split_strategy` are present and consistent
- [ ] Vector has `tiling_family` / `tiling_pattern`; non-Vector uses `not_applicable`
- [ ] MIX has `fusion_subtype`; single MatMul epilogue has `cv_handoff_mode`
- [ ] UB estimate <= 192KB
- [ ] blockDim / SetDim strategy is explicit
- [ ] high-level API `repeatTime <= 255`
- [ ] Compare / ArgMax / ArgMin inputs are 256B aligned or padded
- [ ] FP16 / BF16 reduction / reciprocal / Rsqrt / Exp uses FP32 intermediate
- [ ] MatMul uses `matmul::Matmul` high-level API
