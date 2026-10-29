# 向量算子切分族模式参考

本文是向量族 AscendC 算子的路由规则与输出契约。
它用于约束 `op-design` 产出可被 `op-code-gen` 直接消费的明确切分方案，
避免代码生成阶段猜测核函数字段，或静默退回到通用一维模板。

当需要公式或分支级实现细节时，读取内部参考文件 `vector_tiling_reference.md`。
`MatMul`、`Cube`、`MIX` 规则不属于本文范围。

## 目录

- 适用范围
- 族选择规则
- 设计输出契约
- 逐元素必填字段
- 广播必填字段
- 归约必填字段
- 数据重排必填字段
- 代码生成护栏
- 测试覆盖契约

## 适用范围

仅当 `implementation_family=Vector` 时使用本文规则。

支持的 `tiling_family` 取值：
- `elewise`：签名归一化后，输入和输出形状完全相同，每个元素独立计算。
- `broadcast`：输入形状不同，需要 NumPy 风格广播。
- `reduction`：算子归约一个或多个轴，包括 `reduce`、`norm`、`softmax`、`argmax`/`argmin` 类模式。
- `conversion`：向量侧数据重排。当前路由契约只支持 `small_channel_transpose`。

非向量算子设置为：

```text
tiling_family: not_applicable
tiling_pattern: not_applicable
```

不要把本文的切分规则套用到 `MatMul`、`Cube`、`MIX` 算子。

## 族选择规则

按顺序选择第一个命中的向量族：

1. 如果任一输出元素依赖归约轴，选择 `reduction`。
   包括 `reduce`、`norm`、`softmax`、`variance`/`std`、`argmax`/`argmin`，以及多输出归约。
2. 否则，如果算子在不涉及 `MatMul`/`Cube` 的情况下改变数据顺序或布局，
   选择 `conversion`。本文契约只支持 `small_channel_transpose`。
3. 否则，如果签名归一化后所有输入/输出形状完全相同，选择 `elewise`。
4. 否则，如果输入满足 NumPy 广播兼容规则，选择 `broadcast`。
5. 否则在 `op-design` 阶段停止，并报告该向量切分族暂不支持。

不要把“归约后接逐元素后处理”的算子归为普通 `elewise`。
例如 `RMSNorm`、`LayerNorm`、`Softmax` 都属于 `reduction`，即使它们在归约后还有逐元素阶段。

## 设计输出契约

`operator_definition.md` 和 `design_plan.md` 必须记录：

```text
implementation_family:
kernel_mode:
core_split_strategy:
tiling_family:
tiling_pattern:
```

向量算子的 `design_plan.md` 第 2 节必须包含“向量切分路由结论”：

```text
tiling_family:
tiling_pattern:
形状归一化方式:
多核切分维度:
UB 切分策略:
缓冲区规划:
尾块处理:
数据类型计算路径:
不适用分支及原因:
```

## 逐元素必填字段

使用 `tiling_pattern=linear_1d`。

必填字段：
- `totalElements`
- `inputBytes`
- `alignBytes`
- `tileElements`
- `tileBytes`
- `coreNum`
- `blockFormer`
- `blockNum`
- `blockTail`
- `ubFormer`
- `ubLoopOfFormerBlock`
- `ubTailOfFormerBlock`
- `ubLoopOfTailBlock`
- `ubTailOfTailBlock`
- 当 FP16/BF16 `Add`/`Sub` 或累加链路需要 FP32 中间值时，填写 `fp32TmpCount` 或 `K`
- `数据类型计算路径`：原数据类型直接计算，或 FP16/BF16 -> FP32 计算 -> 转回原数据类型，以避免低精度加减/累加丢失小数值。

设计规则：
- 将所有张量展平为 `totalElements`。
- 只使用 AIV 核：`coreNum = min(platform.GetCoreNumAiv(), computedCoreNum)`。
- 对非极小形状，每个使用的计算核至少保留约 4KB 工作量。
- `blockFormer` 按元素数除以计算核数向上取整后，再对齐到 512 元素。
- `tileElements` / `ubFormer` 根据 UB 预算计算，并对齐到 256B。
- 常规块和尾块必须分别记录：
  `ubLoopOfFormerBlock`、`ubTailOfFormerBlock`、`ubLoopOfTailBlock`、`ubTailOfTailBlock`。
- 对 FP16/BF16 `Add`/`Sub` 或累加链路，必须在计算分块大小前规划 FP32 中间缓冲区。
  如果具体 API 别名策略推迟到代码生成阶段决定，则在设计中记录额外 FP32 缓冲区数为 `K`。

## 广播必填字段

切分前先归一化形状。

必填字段：
- 输入形状列表
- 输出形状
- 左侧补 1 后的补齐形状
- `shapeLen`
- 广播标志位
- 合轴后的维度列表
- 输入步长，广播轴使用 `stride=0`
- `broadcast pattern`（广播模式）：`OneDim`、`UB Broadcast`、`Dynamic UB Broadcast` 或 `NDDMA`
- 芯片路由：`DAV_2201` 静态/兜底路径，或 `DAV_3510` 动态/`NDDMA` 路径
- `maxElemNum`
- `ubSplitAxis`
- `ubFormer`
- `ubOuter`
- `ubTail`
- `fusedProduct`
- `blockFormer`
- `blockNum`
- `blockTail`
- `dimProductBeforeUbInner`，用于核函数侧将展平索引展开为多维索引
- `axesInsideUB`
- 当合轴后阶数为 1 且存在标量输入时，填写 `scalarFlag`
- NDDMA 分支必须填写：`schMode=1|2`、`nddmaMode=WithoutLoop|WithLoop`、UB 内轴数量；`WithLoop` 时还必须填写 `nddmaOuterLoopProduct`

设计规则：
- 先执行维度合并（`DimensionCollapse`）：
  对低阶输入左侧补 1；按输入标记广播轴；合并广播标志位完全相同的相邻轴；
  然后从右到左计算步长。广播轴必须使用 `stride=0`。
- 如果合轴后阶数为 1，使用 `tiling_pattern=onedim_scalar_or_vector`。
  标量输入优先使用 `TensorScalar` API，例如 `Adds/Muls/Subs`，只有兜底时才使用 `Duplicate + TensorTensor`。
- 如果 DAV_2201 上合轴后阶数大于 1，默认使用 `tiling_pattern=ub_broadcast_static`；
  除非 `axis=-1/-2` 的 `Copy`/`GatherMask` 兜底路径明确更优，或静态 `Broadcast` 对齐约束要求走兜底路径。
- 如果 DAV_3510 上合轴后阶数大于 1，按以下顺序选择：
  1. 如果用户显式强制 `NDDMA` 或 `UB Broadcast`，遵从该要求并记录原因。
  2. 如果广播发生在 UB 内部，使用 `dynamic_ub_broadcast`。
  3. 如果是 `NLast` 场景且尾轴长度至少为 `dcache / 2`，使用 `dynamic_ub_broadcast`。
  4. 如果数据类型为 INT8/FP16/BF16 且尾轴 32B 对齐，使用 `dynamic_ub_broadcast`。
  5. 其它 GM 到 UB 的广播场景在 NDDMA 适用时使用 `nddma_broadcast`。
- NDDMA 最多处理 5 个内层轴。若 UB 分块内轴数超过 5，记录 `nddmaMode=WithLoop`；否则记录 `nddmaMode=WithoutLoop`。
- UB 切分从最内轴向外扫描，找到 `ubSplitAxis`，再将 `ubOuter` 与外层轴乘积融合用于多核调度。
- `OneDim` 使用 128B 对齐；多维广播使用 256B 对齐。

## 归约必填字段

选择核函数模式前，先将形状和轴列表归一化为 A/R 段。

必填字段：
- 原始形状
- 归约轴列表
- A/R 标记
- 合轴后形状
- `reduce pattern`（归约模式）：`AR`、`ARA` 或 `MultiAxis`
- `tiling_pattern`：`ar_full_load`、`ar_col_split`、`ara_full_load`、`ara_row_split`、`multi_axis` 或 `global_reduce`
- `load pattern`（载入模式）：`FullLoad`、`ColSplit`、`RowSplit`；多轴/全局包装场景使用 `not_applicable`
- `rLength`
- `rLengthAlign`
- `tileA0Len`
- ARA 和类 ARA 的索引跟踪场景填写 `alignedCols`
- `ubFactorR`
- `tmpBufSize`
- `groupReduce`：`yes`/`no`
- `welford`：`yes`/`no`
- `dichotomyAdd`：`yes`/`no`
- `withIndex`：`yes`/`no`
- `globalReduce`：`yes`/`no`
- `multiOutput`：适用时填写输出数量和累加器数据类型
- `postElementwiseUsesReducedInput`：`yes`/`no`，归约后逐元素输出是否还需要同一行原始输入，例如 RMSNorm / LayerNorm / Softmax。
- `rowResidentFastPath`：`yes`/`no`，当 AR full-load 且整行 live buffers 能放入 UB 时必须为 `yes`。
- `rowResidentUbBytes`：row-resident fast path 的完整 UB 预算，包含 x、side inputs、output、FP32 中间缓冲、reduce tmp。
- `rowResidentLiveBuffers`：列出 fast path 中同时存活的 UB buffer，例如 `xLocal`、`weightLocal`、`xFp32`、`square`、`reduceTmp`、`yLocal`。
- `gmReadPerRow`：每行主输入从 GM 读取次数；fast path 必须为 `x=1`，fallback 才允许 `x=2`。
- `fallbackTilingPattern`：fast path 不适用时的回退路径，例如 `ar_col_split` / `two_pass_col_split`。

性能优化字段（AR full-load / row-resident 路径必须评估；其它 reduction 可写 `not_applicable`。不满足时写 `no` 并说明原因，不应阻塞基础正确性代码生成）：
- `rowBatchMerge`：`yes`/`no`，AR full-load 或 row-resident 场景中，当单行搬运明显小于 16KB 且 UB 足够时，是否一次合并处理多行。
- `rowBatchRows`：每次合并处理的行数；`rowBatchMerge=yes` 时必须 `>=2`，且同时满足 UB 预算、`DataCopyPad.blockCount` 限制和 `repeatTime <= 255`；`rowBatchMerge=no` 时写 `not_applicable` 或给出候选值不足 2 的原因。
- `rowBatchUbBytes`：row-batch 路径的完整 UB 预算，包含 `rowBatchRows * rLengthAlign` 的输入、输出或 reduce 输出、FP32 中间缓冲、reduce tmp 和 side input 常驻区。
- `sideInputResident`：`yes`/`no`，`weight`/`gamma`/`beta`/`scale` 等跨行复用的小输入是否每个 core 只搬入一次并常驻 UB。
- `sideInputResidentList`：常驻输入列表、对齐长度、dtype、GM 读取策略；若 side input 按行变化或 UB 不足，记录为 `not_applicable`。
- `minDmaBytes`：设计期采用的单次 GM↔UB 搬运下限；默认参考 16KB。低于下限仍不合并时必须写明原因，例如 shape 太小、行数不足、API blockCount 限制或常驻 buffer 占满 UB。

分支专用必填字段：
- `ar_full_load`：`A1`、`R`、`rowsPerCore`、`usedCoreNum`、`tailCoreRows`、`rLength`、`rLengthAlign`、`tmpBufSize`。
- `ar_col_split`：`A1`、`R`、`chunkCols`、`numChunks`、`lastChunkSize`、`mergeOp`、`initValue`、`tmpBufSize`。
- `ara_full_load`：`A1`、`R`、`A0`、`a0TileBase`、`a0Inner`、`tileA0Len`、`alignedCols`、`a0Outer`、`totalTiles`、`tilesPerCore`、`tailCoreTiles`。
- `ara_row_split`：`A1`、`R`、`A0`、`R_chunks`、`R_chunk_size`、`R_last_chunk_size`、`a0TileBase`、`a0Inner`、`tileA0Len`、`alignedCols`、`globalResultBuf`、`chunkResultBuf`、`mergeOp`。
- `multi_axis`：`collapsedPattern`、`perSegmentRouting`、`loopNestOrder`，以及每个 R 段的 AR/ARA 子路由。
- `global_reduce`：`slicePerCore`、`partialWorkspace`、`slotStride`、`mergeMethod`、`initValue`，以及是否使用原子操作或 `SyncAll` 合并。
- `groupReduce=yes`：`groupR`、`workspaceSize`、`slotStride`、`phase1PartialLayout`、`phase2MergeStrategy`。
- `withIndex=yes`：索引数据类型/存储方式；若为 ARA 则填写 `a0Aligned`；还要填写比较对齐、首个索引保留策略，以及包含 `Select` 预留字节的完整 UB 方程。

`DataCopyPad blockLen` 和 `Reduce` API 的 `count` 使用有效长度；UB 偏移和缓冲区分配使用对齐长度。

设计规则：
- 将每个维度标记为 A（保留）或 R（归约），删除语义不变的连续大小为 1 的维度，并合并相邻同类 A/R 维度。
- 单轴路由：
  - `AR`：归约轴是最内轴（`A1, R`，`A0=1`）。使用二级 `Reduce` API。
  - `ARA`：归约轴右侧还有保留轴（`A1, R, A0`）。普通仅值归约使用 `Pattern::Reduce::RA`。
- 载入路由：
  - `ar_full_load`：一整行 R 能放入 UB。
  - `ar_col_split`：R 放不下，沿 R 切分片并合并分片结果。
  - `ara_full_load`：`[R, tileA0Len]` 能放入 UB。
  - `ara_row_split`：沿 R 行切分并合并分片向量。
- AR row-resident fast path：
  对 `RMSNorm`、`LayerNorm`、`Softmax`、`variance/std + normalize` 等“归约后继续对同一行输入逐元素输出”的算子，
  如果 `rLengthAlign`、side inputs、输出和 FP32 临时缓冲能同时放入 UB，必须选择 `rowResidentFastPath=yes`。
  该路径要求主输入 `x` 每行只从 GM 读取一次；归约得到 scalar 后，继续复用 UB 中的 `xLocal` 或 `xFp32` 计算输出。
  不允许在 full-load 条件满足时先读 `x` 算 reduce、再第二遍从 GM 读同一行 `x` 算输出。
  只有 UB 不足、R 超出 reduce 限制、或语义上无法保留输入时，才允许使用 `fallbackTilingPattern` 指向 two-pass / split fallback。
  `design_plan.md` 还必须说明 full-load fast path 与 fallback 是否独立成 entry / class；默认要求独立。fast-path TilingData 只包含 kernel 真用字段，分发、诊断、fallback 专用字段不要进入 fast-path hot tiling。
- AR 小行多行合并：
  对 `RMSNorm`、`LayerNorm`、`Softmax`、`reduce + normalize` 等逐行算子，如果 `rLength * dtypeBytes < minDmaBytes` 且同一 core 有多行可处理，设计应优先评估是否设置 `rowBatchMerge=yes`。
  该路径用 `DataCopyPad.blockCount=rowBatchRows` 合并 CopyIn/CopyOut，UB 行偏移仍使用 `rLengthAlign`。
  如果 side input 在所有行间复用且能放入 UB，应设置 `sideInputResident=yes`，避免每行重复搬入 `weight/gamma/beta/scale`。
  不选择 row-batch 时必须记录原因，不能静默退回逐行小 DMA。
- 多轴路由：
  保留合轴后的 A/R 交替模式，并记录 `tiling_pattern=multi_axis`。
  每个 R 段根据右侧是否存在 A 段，分别按 AR 或 ARA 决策。
- 长度使用纪律：
  - `rLength`：`DataCopyPad blockLen` 和 `Reduce` API 的 `count` 使用的有效元素数。
  - `rLengthAlign`：UB 行偏移和缓冲区大小使用的对齐后行宽。
  - `tileA0Len`：有效保留轴宽度。
  - `alignedCols`：ARA 缓冲区/API 形状使用的 32B 对齐保留轴宽度。
- 算法标志：
  - 方差/标准差中均值和方差相关时，设置 `welford=yes`。
  - R 过大导致单核处理不完，且 A 太小无法提供足够核级并行度时，设置 `groupReduce=yes`。
  - 对精度敏感的大规模求和归约，设置 `dichotomyAdd=yes`。
  - `ArgMax`/`ArgMin` 类输出设置 `withIndex=yes`；AR 可使用 `ReduceMax(calIndex=true)`，但带索引的 ARA 必须规划 `Compare + Select` 缓冲区，不能使用 `Pattern::Reduce::RA`。
- 多输出归约必须包含 K 个累加器的 UB 方程，工作空间大小也必须乘以 K。

## 数据重排必填字段

当前只支持 `tiling_pattern=small_channel_transpose`。

必填字段：
- `C`
- `N`
- `tileN`
- `tileNA`
- `tileNMax`
- `repeats`
- `totalTiles`
- `blockDim`
- `tilesPerCore`
- 使用 `Gather` 时填写 `offsetTableSize`
- `curN` 尾块策略
- UB 预算
- `repeats <= 255`：通过/失败

其它数据重排形态设置 `tiling_pattern=unsupported_general_conversion`，并在代码生成前停止，除非用户提供单独设计方案。

设计规则：
- 仅用于小通道转置类布局，统一建模为 `[C, N] -> [N, C]`。
- 当 `C <= 16` 且非通道轴可以展平成一条连续长轴 `N` 时，优先使用该路径。
- 如果移动的轴在目标布局中不相邻，或该数据重排是任意通用转置，不使用该路径。
- `tileN` 对齐到 32 元素，并记录 `tileNA`。
- 记录 `repeats = tileNA / 16`，并强制 `repeats <= 255`（即 `tileNA <= 4080`）。
- 默认使用 UB 预算 `ubBytes = tileNA * (16 * C + 32)`；如融合额外缓冲区，必须在设计中逐项说明。
- 如果使用 `Gather`，记录偏移表按 `tileNA` 构建，而不是按尾块有效 `tileN` 构建。

## 代码生成护栏

`op-code-gen` 必须拒绝缺少上述按族定义必填字段的向量设计。
对于通过校验的设计：

- 核函数代码只能消费主机侧 `TilingData` 中已声明的切分字段。
- 核函数分支必须匹配 `tiling_pattern`；不要把广播、归约或数据重排方案折叠回通用逐元素核函数。
- `conversion` 只接受 `small_channel_transpose`；其它数据重排模式在代码生成前停止。
- 对归约，生成的 `DataCopy`/`Reduce` 调用必须遵守有效长度和对齐长度的使用纪律。
- 对 `tiling_family=reduction` 且 `postElementwiseUsesReducedInput=yes` 的设计：
  如果 `rowResidentFastPath=yes`，kernel 必须生成 row-resident full-load 结构：
  `CopyInRow(x, side_inputs) -> ComputeReduce -> ComputeOutputReuseUb -> CopyOutRow`。
  禁止生成 reduce 阶段和 output 阶段分别从 GM 读取同一行主输入的 two-pass 结构。
- FP16/BF16 row-resident fast path 中，`x -> FP32` 的 cast 结果应在 reduce 和 output 阶段复用；
  不允许 reduce 阶段 cast 一次、output 阶段重新读 x 再 cast 一次。
- 对广播，生成的偏移逻辑必须遵守合轴后的维度列表和 `stride=0` 广播轴。
- 对逐元素，当设计记录常规块/尾块分离字段时，生成的循环/尾块处理必须区分常规块和尾块。

## 测试覆盖契约

`test-cases.md` 必须包含向量切分分支覆盖：
- 逐元素：对齐、非对齐、尾块，以及每条数据类型计算路径。
- 广播：`OneDim`、多维广播、非尾轴 `stride=0`，以及适用时的非对齐尾块。
- 归约：`AR`、`ARA`、`FullLoad`、`Split`、整轴归约，以及适用时的带索引路径。
- 数据重排：小通道转置覆盖 `C <= 16`、`N` 尾块，以及接近 255 的 `repeats`。

如果某个分支对当前算子不可能出现，必须记录为 N/A 并说明原因。
