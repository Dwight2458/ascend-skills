# 向量算子 Tiling 详细参考

本文记录 `op-design` 和 `op-code-gen` 使用的内部 Vector tiling 细节。
范围仅覆盖 `elewise`、`broadcast`、`reduction`，以及当前支持的 `conversion` 分支。
MatMul/Cube/MIX 设计使用各自的参考文档。

## 目录

- Elewise
- Broadcast
- Reduction
- Conversion: Small-channel Transpose
- 与 `tiling_family_patterns.md` 的关系

## 1. Elewise

用于输入/输出 shape 相同、每个元素独立计算的场景。
所有维度展平为 `totalElements`。

### 1.1 Routing

- `tiling_family=elewise`
- `tiling_pattern=linear_1d`
- Shape normalization：展平为一维。
- 如果任一输入/输出 shape 不同，改路由到 `broadcast`。

### 1.2 Multi-core Split

使用 AIV cores。

```cpp
coreNum = CeilDiv(totalElements * minDtypeBits, 32768); // 4KB/core
coreNum = Min(coreNum, availableAivCoreNum);
coreNum = Max(coreNum, 1);

blockFormer = CeilAlign(CeilDiv(totalElements, coreNum), 512);
blockNum = CeilDiv(totalElements, blockFormer);
blockTail = totalElements - (blockNum - 1) * blockFormer;
```

former/tail loop 字段需要分别记录：

```cpp
ubLoopOfFormerBlock = CeilDiv(blockFormer, ubFormer);
ubTailOfFormerBlock = blockFormer - (ubLoopOfFormerBlock - 1) * ubFormer;
ubLoopOfTailBlock = CeilDiv(blockTail, ubFormer);
ubTailOfTailBlock = blockTail - (ubLoopOfTailBlock - 1) * ubFormer;
```

### 1.3 UB Split

为所有 live input/output/intermediate buffers 做预算。

```cpp
bufferDivisor = bufferNum * elemBytes;
maxElemNum = (ubSize - extraSize) / bufferDivisor;
alignFactor = 256 / elemBytes;
ubFormer = FloorAlign(maxElemNum, alignFactor);
```

对于可能丢失小数值的 FP16/BF16 Add/Sub 或 accumulation chains，需要规划 FP32 computation：

```cpp
bufferDivisor = bufferNum * elemBytes + fp32TmpCount * sizeof(float);
ubFormer = FloorAlign((ubSize - extraSize) / bufferDivisor, 256 / elemBytes);
```

如果 exact API aliasing strategy 要延后到 codegen 再选择，`fp32TmpCount` 可以延后决定；
但 `design_plan.md` 必须写清该假设。

## 2. Broadcast

用于输入 broadcast-compatible 但 shape 不同的场景。

### 2.1 Dimension Collapse

1. 对低 rank 输入 shape 左侧补 `1`。
2. 对每个 axis，标记所有满足“该输入 dim 为 `1` 且输出 dim 大于 `1`”的输入；
   将该标记编码成 broadcast flag bitset。
3. 合并 flag bitset 相同的相邻 axes。
4. 从右到左计算 strides。Broadcast axes 使用 `stride=0`。

collapsed dims 和所有 input strides 必须写入 `design_plan.md`。

### 2.2 Pattern Selection

- Collapsed rank = 1：
  - `tiling_pattern=onedim_scalar_or_vector`
  - Scalar input dim 为 `1` 时，优先使用 TensorScalar APIs（`Adds`、`Muls`、`Subs` 等）。
    只有 fallback 时才使用 `Duplicate + TensorTensor`。
- DAV_2201，collapsed rank > 1：
  - 优先使用 `tiling_pattern=ub_broadcast_static`。
  - Static Broadcast 只支持 rank 1/2 和 compile-time axis 0/1。
  - 对 axis=-1 或 axis=-2 且无法满足 alignment constraints 的场景，规划
    DataCopyPad + Copy + GatherMask fallback。
- DAV_3510，collapsed rank > 1：
  - 按以下优先级选择，并记录 selected reason：
    1. 用户显式强制 NDDMA 或 UB Broadcast。
    2. UB-internal broadcast 使用 `tiling_pattern=dynamic_ub_broadcast`。
    3. NLast 且 tail axis 至少为 `dcache / 2` 时，使用 `dynamic_ub_broadcast`。
    4. INT8/FP16/BF16 且 tail axis 32B-aligned 时，使用 `dynamic_ub_broadcast`。
    5. 其它 GM->UB broadcast 场景，在 NDDMA suitable 时使用 `tiling_pattern=nddma_broadcast`。
  - NDDMA 处理 5 个 inner axes。UB tile 内 axes `<=5` 时记录 `nddmaMode=WithoutLoop`，
    `>5` 时记录 `nddmaMode=WithLoop`。

### 2.3 UB Split

从 inner axis 向外扫描：

```cpp
curProduct = 1;
allFit = true;
for (i = shapeLen - 1; i >= 0; --i) {
    curProduct *= dims[i];
    if (curProduct > maxElemNum) {
        ubSplitAxis = i;
        curProduct /= dims[i];
        allFit = false;
        break;
    }
}
if (allFit) {
    ubSplitAxis = 0;
    curProduct /= dims[0];
}
ubFormer = maxElemNum / curProduct;
ubOuter = CeilDiv(dims[ubSplitAxis], ubFormer);
ubTail = dims[ubSplitAxis] - (ubOuter - 1) * ubFormer;
```

Alignment：

- OneDim：128B。
- Multi-dimensional broadcast：256B。

Multi-core scheduling 融合 split axis outer loop 和 outer axes：

```cpp
fusedProduct = ubOuter * Product(dims[0 : ubSplitAxis]);
blockFormer = CeilDiv(fusedProduct, coreNum);
blockNum = CeilDiv(fusedProduct, blockFormer);
blockTail = fusedProduct - (blockNum - 1) * blockFormer;
```

当 `blockNum` 明显小于 `coreNum` 时，按 aligned steps 缩小 `maxElemNum` 并重新计算，
以提高 core utilization；下限要保证每个 tile 仍足够大，DMA 才有实际收益。

### 2.4 Offset Rules

Kernel offset computation 必须使用 collapsed strides。对每个输入：

```cpp
gmOffset = Sum(axesIndices[i] * inputStride[i]);
```

Broadcast axes 满足 `inputStride[i] == 0`，因此会自然复用同一个 source slice。

### 2.5 API and Buffer Guardrails

OneDim：

- Buffer size 为 `ubFormer * maxDtypeBytes * aliveNum`。
- 对 collapsed dim 为 `1` 的输入，记录 `scalarFlag` bitset。
- 如果 `blockNum < coreNum / 2` 且每个 UB tile 仍足够大，则缩小 `ubFormer`
  以提高 core utilization。计入 live buffers 后，每个 active tile 保留约 8KB 下限。

Static UB Broadcast：

- Static `Broadcast<T, dim, axis>` 只支持 rank 1/2 和 axis 0/1。
- 对 2D axis 0，source inner dimension 必须满足 32B alignment。
- 对 2D axis 1，source outer dimension 必须满足 32B alignment。
- Alignment 检查基于 original source shape 乘以 dtype size，
  而不是基于 DataCopyPad-padded UB width。
- Source 和 destination local tensors 不得重叠。
- 使用 explicit tmpBuffer variant 时，必须规划 tmp buffer。

Copy/GatherMask fallback：

- axis=-1 `(M,1)->(M,N)`：使用 DataCopyPad dummy fill 搬入一个元素，
  再用 Copy 扩展到 aligned width，最后用 GatherMask 保留 valid N。
- axis=-2 `(1,N)->(M,N)`：DataCopyPad 搬入一行 source row，
  使用 `srcStride=0` 的 Copy duplicate rows，必要时再用 GatherMask。

Dynamic UB Broadcast：

- 仅 DAV_3510。
- Rank range 为 1..9。
- Axis 由 runtime 条件 `srcShape[i] == 1 && dstShape[i] > 1` 推导。
- 当前 `srcInnerPad` assumption 为 false。
- Source 和 destination local tensors 不得重叠。

NDDMA：

- 仅 DAV_3510，且仅用于 GM->UB broadcast。
- 配置 `MultiCopyLoopInfo<5>` 和 `MultiCopyParams<T,5>`；在 broadcast axes 上设置
  `loopSrcStride[i]=0`。
- UB tile 内 axes `<= 5` 时使用 `schMode=1` / `WithoutLoop`。
- UB tile 内 axes `> 5` 时使用 `schMode=2` / `WithLoop`；outer axes 由 kernel loops 处理，
  innermost five axes 由 NDDMA 处理。
- 如果某个 broadcast input 满足 `inputStrides[ubSplitAxis] == outputStrides[ubSplitAxis]`，
  该 tile 可以退化为 ordinary DataCopyPad。
- 在 WithLoop 中，如果 CopyBrc node count 为 3 或 4，
  可以融合 broadcast/non-broadcast mode 相同的相邻 axes，以减少 NDDMA calls。

## 3. Reduction

用于任意 axis reduction 或 reduction-centered operator，包括 norm、softmax、variance/std 和 index reductions。

### 3.1 Shape Collapse

将每个维度标记为：

- `A`：kept axis
- `R`：reduced axis

然后：

1. 删除不改变语义的 contiguous size-1 dimensions。
2. 将 mark 相同的相邻 axes 按维度乘积合并。

Examples：

- `[2,100,4]`, axes `[1,2]` -> `A,R,R` -> `[2,400]` -> `AR`
- `[N,C,H,W]`, axes `[0,2,3]` -> `R,A,R,R` -> `R,A,R` -> multi-axis

### 3.2 AR vs ARA

- `AR`：reduction axis 是 innermost，shape `(A1, R)`，`A0=1`。
  对 contiguous rows 使用 Level 2 Reduce APIs。
- `ARA`：reduction axis 右侧还有 kept axis，shape `(A1, R, A0)`。
  将 `[R, alignedCols]` tile 拷入 UB，并使用 `Pattern::Reduce::RA`。
- `MultiAxis`：collapsed shape 是 `ARAR` 这类 alternating A/R sequence。
  展开为 loops，并根据每个 R segment 右侧是否存在 A segment，按 AR 或 ARA 处理。

### 3.3 FullLoad vs Split

AR：

- `tiling_pattern=ar_full_load`：一整行 `R` 能放入 UB。
- `tiling_pattern=ar_col_split`：将 R split 成 chunks，分别 reduce each chunk，再 merge chunk results。

ARA：

- `tiling_pattern=ara_full_load`：`[R, tileA0Len]` 能放入 UB。
- `tiling_pattern=ara_row_split`：split R rows，reduce each chunk vector，再 merge chunk vectors。

### 3.4 AR Row-Resident Post-Elementwise Fast Path

适用于 reduction axis 是最后一维，且归约结果还要用于同一行逐元素输出的算子：

- RMSNorm：`y = x / sqrt(mean(x^2) + eps) * weight_or_scale`
- LayerNorm：`y = (x - mean) / sqrt(var + eps) * gamma + beta`
- Softmax：`y = exp(x - max(x)) / sum(exp(x - max(x)))`
- 其它 `reduce(row) + elementwise(row)` 融合算子

适用条件：

```text
collapsed pattern = AR
output shape = input shape
postElementwiseUsesReducedInput = yes
rowResidentUbBytes <= ubSize
rLength / rLengthAlign 满足所用 Reduce API 限制
```

row-resident UB 预算必须至少包含：

```text
xLocal:        rLengthAlign * sizeof(T)
side inputs:   sum(sideInputAlign * sizeof(T_side))
yLocal:        rLengthAlign * sizeof(T)
fp32 buffers:  fp32TmpCount * rLengthAlign * sizeof(float)
reduce tmp:    Reduce API tmp/work buffer
extra scalar:  必要时的 scalar tmp
```

生成的数据流：

```text
CopyInRow:
  GM -> UB: x
  GM -> UB: weight / bias / side inputs

ComputeReduce:
  使用 UB 中的 x 或 xFp32 计算 reduce scalar
  例如 sumsq / mean / max / sumexp / variance

ComputeOutputReuseUb:
  复用 UB 中的 xLocal 或 xFp32
  复用 UB 中的 side inputs
  计算 y

CopyOutRow:
  UB -> GM: y
```

强约束：

```text
fast path 中主输入 x 每行 GM 读取次数必须为 1。
不允许：
  ComputeReduce() 读 x 一次
  ComputeOutput() 再读同一行 x 一次
```

FP16/BF16：

```text
如果 reduce 和 output 都需要 FP32 x，
则 xLocal cast 到 xFp32 后，xFp32 必须复用到 output 阶段。
不允许 output 阶段重新从 GM 读 x 再 cast。
```

fallback：

```text
当 rowResidentUbBytes > ubSize、
R 超出 Reduce API 限制、
或 side inputs / 多输出导致 live buffers 无法放入 UB 时，
使用 ar_col_split / two_pass_col_split fallback。
fallback 必须在 design_plan.md 中记录原因。
```

### 3.4.1 AR Row-Batch Merge and Side-Input Resident

row-resident 解决的是“同一行 x 只读一次”。当 `rLength` 较小、每行搬运量远低于 DMA 高效区间时，还要评估 row-batch merge，解决“每行 DMA 太碎”的问题。

触发条件：

```text
collapsed pattern = AR
load pattern = FullLoad
rowBytes = rLength * sizeof(T) < minDmaBytes        // 默认 minDmaBytes=16KB
rowsPerCore > 1
UB 能容纳 rowBatchRows 行 live buffers
DataCopyPad.blockCount(rowBatchRows) 不超过当前 API 限制
每个 Vector API 的 repeatTime / mask 可通过分批满足
```

推荐 host tiling 字段：

```text
rowBatchMerge: yes/no
rowBatchRows
rowBatchTailRows
rowBatchUbBytes
sideInputResident: yes/no
sideInputResidentBytes
sideInputResidentList
minDmaBytes
```

选择 `rowBatchRows`：

```text
rowStrideBytes = rLengthAlign * sizeof(T)
perRowLiveBytes =
  inputBytes(rowStride) + outputBytes(rowStride)
  + fp32TmpCount * rLengthAlign * sizeof(float)
  + per-row reduce tmp / scalar tmp

residentBytes = sum(side input aligned bytes)
availableBytes = ubSize - fixedReservedBytes - residentBytes
candidateRows = floor(availableBytes / perRowLiveBytes)
rowBatchRows = min(candidateRows, rowsPerCore, DataCopyPadBlockCountLimit)
```

当 `availableBytes < perRowLiveBytes`，说明 full-load / row-resident 本身不成立，应回退到 split 路径。
当 `rowBatchRows < 2`，记录 `rowBatchMerge=no` 及原因；不要用 `rowBatchRows=1` 伪装成多行合并，也不要为了合并行数牺牲必需的 FP32 中间计算或 reduce tmp。

多行 CopyIn / CopyOut 模板：

```cpp
DataCopyExtParams copyInParams;
copyInParams.blockCount = rowsThisBatch;
copyInParams.blockLen = rLength * sizeof(T);
copyInParams.srcStride = gmPitchBytes - rLength * sizeof(T);  // 行在 GM 中连续时为 0；GM 侧按 byte
copyInParams.dstStride = (rLengthAlign - rLength) * sizeof(T) / 32;
DataCopyPad(xLocal, xGm[rowStart * gmRowStrideElems], copyInParams, padParams);

DataCopyExtParams copyOutParams;
copyOutParams.blockCount = rowsThisBatch;
copyOutParams.blockLen = rLength * sizeof(T);
copyOutParams.srcStride = (rLengthAlign - rLength) * sizeof(T) / 32;
copyOutParams.dstStride = gmPitchBytes - rLength * sizeof(T);
DataCopyPad(yGm[rowStart * gmRowStrideElems], yLocal, copyOutParams);
```

如果 GM 行之间存在额外 pitch，`srcStride/dstStride` 必须按当前 API 文档的 GM byte 单位计算，不能套用 UB dataBlock 单位。
如果输出是每行一个 reduce scalar，而不是与输入同 shape 的逐元素输出，CopyOut 不能套用上面的整行输出模板，应按 reduce result 的连续标量布局单独规划 `blockLen`、stride 和 tail。

side-input resident：

```text
适用：weight/gamma/beta/scale/bias 等沿 row 复用，长度与 R 或输出行宽一致，且每个 core 处理多行。
方法：Process 开始时用 TQue CopyInSideInput 一次，`EnQue/DeQue` 同步完成后保留 LocalTensor，在每个 rowBatch 中复用。
约束：resident buffer 要计入 rowBatchUbBytes；如果 side input 按 batch/row 变化，不得常驻跨行复用。
收益指标：side input 每 core GM 读取次数从 rowsPerCore 降为 1。
```

row-batch compute：

```text
CopyInSideInputsOnce(optional)
for rowBatch:
  CopyInRows(rowBatchRows)
  for each row in UB:
    ComputeReduce(row)
    ComputeOutputOrStoreReduce(row, resident side inputs)
  CopyOutRows(rowBatchRows, output layout)
```

如果 reduce API 支持多行 pattern / MergeN 形式，并且 tmp 空间、shape、repeat 限制都可证明，应优先考虑批量 reduce；否则允许在 UB 中逐行 reduce，但仍保留合并 CopyIn/CopyOut 和 side-input resident。

### 3.5 Length Discipline

真实有效数据使用 effective lengths：

- `DataCopyPad blockLen`
- Level 2 Reduce API `count`
- tail chunk size

UB layout 使用 aligned lengths：

- row offsets
- buffer allocation
- `Pattern::Reduce::RA` `srcShape[1]`

对 ARA：

```cpp
alignedCols = CeilAlign(tileA0Len * sizeof(T), 32) / sizeof(T);
srcShape = {R_or_RChunk, alignedCols};
```

### 3.6 tmp Buffer

对 `rLengthAlign` elements 执行 Reduce API：

```cpp
perRepeat = 256 / sizeof(T);
perBlock = 32 / sizeof(T);
repeats = CeilDiv(rLengthAlign, perRepeat);
tmpBufSize = CeilAlign(repeats, perBlock) * sizeof(T);
tmpBufSize = Max(tmpBufSize, 4096);
```

对 ARA，按 `R * alignedCols` 或 `R_chunk_size * alignedCols` 计算 `repeats`。

### 3.7 ARA Tile Width

使用 `a0TileBase = 256 / sizeof(T)`；对 FP32 为 64 elements。

选择 `tileA0Len = a0Inner * a0TileBase`，其中 `a0Inner` 取以下约束的最小值：

- UB capacity limit
- A0 dimension limit
- multi-core load-balance limit

这三项 constraints 都要记录到 `design_plan.md`。

### 3.8 Algorithm Flags

- `welford=yes`：split variance/std，其中 mean 和 variance 应在同一 stream 中更新。
  记录 `(mean, M2, count)` state 和 merge formula。
- `groupReduce=yes`：R 太大，单 core 放不下；同时 A 太小，无法提供足够 core parallelism。
  规划 phase-1 partials 写入 workspace，`SyncAll` 后执行 phase-2 merge。
- `dichotomyAdd=yes`：precision-sensitive Sum。规划 tree-style in-place pairwise accumulation，
  再执行 final whole reduce。
- `withIndex=yes`：ArgMax/ArgMin-like output。AR full-load 可使用
  `ReduceMax(calIndex=true)`。ARA with index 不能使用 `Pattern::Reduce::RA`；
  需要规划 Compare + Select buffers 和 index storage。equal values 时保留 first-index semantics。

### 3.9 Multi-output Reductions

对 K 个 outputs 或 K 个 accumulators，需要包含 UB equation：

```text
input double buffer
+ optional cast buffer
+ K accumulator buffers
+ temporary buffers
+ output buffers
<= UB_SIZE
```

cross-core merge 的 workspace 也必须按 K 乘以 aligned output footprint。

### 3.10 Global Reduction

用于 all-axis reductions，例如 full-tensor `reduce_sum` 或 `reduce_max`。

规划两个 stages：

1. 每个 core 将自己负责的 contiguous slice reduce 为一个 partial result。
2. 对支持的 operations，用 atomic update merge partials；否则使用
   `SyncAll()` 后由指定 merge core 读取 workspace。

Workspace slots 应按 cache-line 对齐。记录 slot stride、merge method、initial value，
以及该 operation 对所选 merge order 是否具备足够 associativity。

### 3.11 With-index Constraints

Index tracking 是 AR/ARA routing 之上的变体；不要因为存在 index output 而改变 tiling family。

Common constraints：

- AR full-load 可使用 `ReduceMax(..., calIndex=true)`，并且在可用时用 index-enabled API query
  计算 tmp buffer 大小。
- AR split 使用 per-chunk argmax/argmin result，并在 merge 时加上 chunk start offset。
- ARA with index 不得使用 `Pattern::Reduce::RA`；需要规划 row iteration with `Compare + Select`。
- 在 DAV_2201 上，`Select` 在相关 modes 下不支持 int32 dst；indices 在 UB 中以 float 存储，
  仅在 output 前 cast 到 int32。
- float32 index storage 可精确表示不超过 `2^24` 的 integer indices。
- 对 max-index，使用 LE-reversed compare 以便 equal values 保留 first index。对 min-index，使用 GE-reversed compare。
- Compare count 必须 256B aligned。对 float 来说，这意味着 A0 对齐到 64 elements，而不只是 32B。
- 不要依赖过大的 `DataCopyPad rightPadding`；保持 `<= 32B`。
- 为需要 framework temporary space 的 Select modes 预留额外 UB。

ARA with-index UB equation：

```text
UB_USED =
  inputQueueDepth * R_or_RChunk * a0Aligned * valueBytes
+ outputQueueDepth * a0Aligned * indexBytes
+ a0Aligned * valueBytes                  // max value buffer
+ a0Aligned * sizeof(float)               // index buffer, float storage on DAV_2201
+ max(a0Aligned / 8, 32)                  // compare mask
+ selectReservedBytes                     // 0 or the DAV_2201 Select reserved space, commonly 8KB
```

`a0Aligned` follows Compare alignment，而不是 ordinary 32B reduction alignment。
对 float 来说，即 `CeilAlign(A0, 64)`，因为 Compare 要求 256B。

### 3.12 Welford, Group Reduce, and Dichotomy Details

Welford single-stream update：

```text
count += 1
delta1 = x - mean_old
mean_new = mean_old + delta1 / count
delta3 = x - mean_new
M2_new = M2_old + delta1 * delta3
var = M2 / (count - correction)
```

Welford merge：

```text
count = count_a + count_b
delta = mean_b - mean_a
mean = mean_a + delta * count_b / count
M2 = M2_a + M2_b + delta^2 * count_a * count_b / count
```

如果存在 many split chunks，定期 merge intermediate groups，常见做法是每 8 chunks merge 一次，
以降低 accumulated floating-point error。

Group Reduce：

- Phase 1：每个 core 将分配到的 R segment reduce 到 workspace。
- `SyncAll()`。
- Phase 2：merge 同一个 A output 的所有 partials。
- K 个 outputs 的 workspace formula：
  `coreNum * CeilAlign(A_aligned * accBytes * K, cacheLineSize)`。
- 对 Welford group reduce，workspace 存储 `(mean, M2, count)`。

Dichotomy Sum：

- 仅用于 Sum-like reductions。
- 将 tail elements 折叠到 nearest power-of-two prefix，然后反复 add halves，
  直到 final whole-reduce width。
- 它通过更早累加 similar magnitudes 提升精度，并使用 in-place UB operations，
  避免额外 large buffers。

### 3.13 Common Tiling Field Hints

codegen 常用的 basic reduction tiling fields：

- `factorACntPerCore`, `factorATotalCnt`, `ubFactorA`
- `factorRCntPerCore`, `factorRTotalCnt`, `ubFactorR`
- `groupR`, `outSize`, `basicBlock`, `resultBlock`, `coreNum`
- `shape[]`, `stride[]`, `useNddma`

ArgMax-like fields：

- `aSize`, `rSize`, `nextASize`
- `cutASize`, `cutRSize`, `cutNextASize`
- `realCoreNum`, `blkFactor`, `blkTailFactor`
- `tilingKey`, `aRaMode`, `workSpaceSize`

Norm-like fields：

- `num_row`, `num_col`, `num_col_align`
- `block_factor`, `row_factor`, `ub_factor`
- `reduce_mask`, `epsilon`, `avg_factor`

Softmax-like fields：

- `a`, `r`, `rAligned`
- `ubFactor`, `aBlockFactor`, `tilesPerCore`, `rLoopCount`

NCHW keep-C reductions：

- 对 N/H/W 做 reductions 且 keeping C 时，可行时优先按 channel 连续 copy：
  loop over `(n,c)`，并 copy contiguous `H*W` slices。
- DAV_3510 可对 strided multi-dimensional gathers 使用 NDDMA。
- DAV_2201 应优先使用 DataCopyPad stride parameters 或 outer loops，避免 very small per-element DMA。

## 4. Conversion: Small-channel Transpose

当前只支持该 conversion branch。

### 4.1 Routing

用于可建模为以下形式的 operation：

```text
input  [C, N]
output [N, C]
```

Requirements：

- `C <= 16` 是默认 small-channel threshold。
- Non-channel axes 可以展平成 contiguous `N`。
- Moved channel axes 在 target layout 中仍保持 adjacent。

如果 operation 是 general transpose 或 mixed layout transform，设置
`tiling_pattern=unsupported_general_conversion`，并在 codegen 前停止。

### 4.2 Tile Sizing

```cpp
tileNA = CeilAlign(tileN, 32);
repeats = tileNA / 16;
repeats <= 255;
tileNA <= 4080;
```

Default UB budget：

```text
ubBytes = tileNA * (16 * C + 32)
```

该预算覆盖 standard fused small-channel path 中的 input/output double buffers、
half/vnchw intermediate buffers 和 offset table。如果 operator 融合 extra compute，
必须显式加入这些 buffers。

### 4.3 Multi-core Split

```cpp
tileNMax = FloorAlign((ubSize - reservedBytes) / (16 * C + 32), 32);
tileNMax = Min(tileNMax, 255 * 16);

targetBlockDim = Min(coreNum, CeilDiv(N, 32));
targetBlockDim = Max(targetBlockDim, 1);

tileN = CeilAlign(CeilDiv(N, targetBlockDim), 32);
if (tileN > tileNMax) {
    minTiles = CeilDiv(N, tileNMax);
    alignedTiles = CeilDiv(minTiles, targetBlockDim) * targetBlockDim;
    tileN = CeilAlign(CeilDiv(N, alignedTiles), 32);
}

totalTiles = CeilDiv(N, tileN);
blockDim = Min(coreNum, totalTiles);
tilesPerCore = CeilDiv(totalTiles, blockDim);
```

### 4.4 Offset Table

使用 Gather 时，按 `tileNA` 构建 offsets：

```cpp
for (uint32_t p = 0; p < tileNA; ++p) {
    for (uint32_t c = 0; c < C; ++c) {
        offset[p * C + c] = (p * 16 + c) * sizeof(half);
    }
}
```

tail tile 仍使用 `curN` 控制 valid CopyOut，但 UB tables 和 aligned buffers 按 `tileNA` 确定大小。

### 4.5 Exclusions and Checks

不要默认使用：

- General transpose high-level APIs；当目标是 fused small-channel path 时，API fixed overhead 会占主导。
- Scalar `GetValue/SetValue` extraction 做 per-pixel rearrangement。
- 每个 output element 或 pixel 一次 tiny DMA。

Design checklist：

- 问题建模为 `[C, N] -> [N, C]`。
- `C` 较小，且 target-layout channel axes 仍保持 adjacent。
- `tileN` 32-element aligned，且 `tileNA / 16 <= 255`。
- UB budget 使用 `tileNA * (16 * C + 32)`，或显式计入 every additional fused buffer。
- `totalTiles` 足以占用 selected cores，且 `blockDim` 受 `totalTiles` 上限约束。
- Tail code 区分 `curN` 和 `tileNA`。
- `C` 变化时重新生成 offset table。
