# 优化参考模式

> 从 CANN 开源仓（ops-nn/ops-math/ops-transformer）真实算子中提取的代码模式。
> 按 memory.md 优化清单中的编号，在对应章节查找参考实现。

## 目录

- 流水线模式（权重预加载、延迟加载、DMA/Vector 交错）
- 搬运优化模式（小行合并、stride 提取、非对齐尾部）
- 内存复用模式（bf16 共享、虚拟寄存器、多行归约）
- 归约指令组合（折半累加、work buffer、Softmax 二分、V→S 同步）
- API 使用优化模式（TPipe 类外、精确 barrier、HardEvent、Matmul API）
- 多核调度模式（大核小核、4 的幂次、Pipe 重建、bitfield TilingKey）
- 多芯片架构适配（按芯片选策略、非对齐兼容、目录组织）

---

# CANN 开源仓参考模式

> 从 ops-nn/ops-math/ops-transformer 真实算子中提取的代码模式，作为优化清单的补充参考。


## 流水线模式

### 模式 1: 权重预加载 + 数据流水分离
**适用场景**: Norm 类逐行处理算子（weight/gamma 跨行复用）
**来源**: ops-nn/norm/rms_norm
**优化前**: 每行都重新搬入 gamma
**优化后**: gamma 一次加载常驻 UB，数据流水只处理 x/y

```cpp
// 权重用单缓冲（只搬一次），数据用双缓冲（搬运与计算重叠）
TQue<QuePosition::VECIN, 1> inQueueGamma;     // 单缓冲
TQue<QuePosition::VECIN, 2> inQueueX;         // 双缓冲
TQue<QuePosition::VECOUT, 2> outQueueY;       // 双缓冲

void Process() {
    CopyInGamma();
    LocalTensor<T> gammaLocal = inQueueGamma.DeQue<T>();

    for (uint32_t i = 0; i < myRows; ++i) {
        CopyIn(i);
        Compute(i, gammaLocal);  // gamma 不走队列，直接复用
        CopyOut(i);
    }
    inQueueGamma.FreeTensor(gammaLocal);
}
```
**收益**: 减少 (myRows - 1) 次 gamma 搬运，UB 也只需 1 份 gamma buffer

### 模式 2: LayerNormV4 延迟加载权重利用空闲搬运通道
**适用场景**: 计算阶段有空闲 MTE2 通道时，可交错搬入后续数据
**来源**: ops-nn/norm/layer_norm_v4 SingleRead 模式

在第 0 行计算 rstd 时，Vector 单元忙碌而 MTE2 空闲，此时搬入 gamma；第 1 行时搬入 beta：
```cpp
if (!nullptrGamma && rowIdx == 0) {
    SetFlag<HardEvent::V_MTE2>(...);
    WaitFlag<HardEvent::V_MTE2>(...);
    DataCopyPad(xLocal.ReinterpretCast<Tweight>()[offset], gammaGm, ...);  // 利用空闲 MTE2
}
if (!nullptrBeta && rowIdx == 1) {
    DataCopyPad(xLocal.ReinterpretCast<Tweight>()[offset], betaGm, ...);
}
```
**收益**: 权重搬运被隐藏在计算延迟中，零额外开销

### 模式 3: DMA 与 Vector 交错流水（LSTM 风格）
**适用场景**: 多阶段门控计算（LSTM/GRU）或多输入融合算子
**来源**: ops-nn/rnn/dynamic_rnn LstmFP16

当有多个输入需要依次搬入并计算时，将搬入和计算交错执行：
```
CopyIn(f_gate) → CopyIn(cell_state) → CopyIn(i_gate) → Compute(f_sigmoid) →
CopyIn(j_gate) → Compute(cell * f) → Compute(j_tanh) → Compute(i_sigmoid) →
CopyIn(o_gate) → Compute(i * j) → Compute(new_cell) → Compute(o_sigmoid) →
Compute(output) → CopyOut(y, h)
```
**收益**: MTE2 搬运与 V-pipe 计算并行，总时间 < 搬运时间 + 计算时间

---

## 搬运优化模式

### 模式 1: 小行合并搬运（增大 DMA 粒度）
**适用场景**: 单行数据量远小于 16KB 的算子
**来源**: ops-nn/vfusion/modulate

当单行太小时，一次搬入多行提高 DMA 效率：
```cpp
bool isDSmall = (colSize * sizeof(T) < MIN_DLENGTH);  // MIN_DLENGTH = 16KB
int64_t handleL = isDSmall ? min(remainRows, ubLength / alignedD) : 1;

// 多行搬运
DataCopyExtParams copyParams{
    static_cast<uint16_t>(handleL),           // blockCount = 多行
    static_cast<uint32_t>(colSize * sizeof(T)),  // blockLen
    0, 0, 0};
DataCopyPad(localBuf, gmBuf[offset], copyParams, padParams);

// 多行一起计算
for (int64_t j = 0; j < handleL; ++j) {
    Mul(result[j * alignedD], input[j * alignedD], weight, colSize);
}
```
**收益**: 单次搬运 ≥ 16KB 时带宽利用率最优

### 模式 2: stride 参数从交错存储中提取数据
**适用场景**: 门控网络（LSTM 的 I/F/J/O 四门交错存储于 workspace）
**来源**: ops-nn/rnn/dynamic_rnn

```cpp
// workspace 布局: [batch, 4*hidden] 中 I/F/J/O 交错
DataCopyExtParams params;
params.blockCount = calcM;                                // 行数（batch 分块）
params.blockLen = calcN * sizeof(float);                  // 每行提取的实际数据
params.srcStride = (4 * hiddenSize - calcN) * sizeof(float);  // 跳过其他 3 个门
params.dstStride = 0;                                     // UB 紧密排列
DataCopyPad(ubLocal, workspace[gateOffset], params, padParams);
```
**收益**: 避免循环逐元素搬运，一次 DMA 完成

### 模式 3: 非对齐尾部的安全搬出
**适用场景**: CopyOut 时数据量不是 32B 的整数倍
**来源**: ops-nn/norm/rms_norm (非 V220 架构)

```cpp
if (count % numPerBlock == 0) {
    DataCopy(gmDst, ubSrc, count);           // 对齐: 直接搬
} else {
    // 先搬整数块
    int32_t num = count / numPerBlock * numPerBlock;
    DataCopy(gmDst, ubSrc, num);
    SetFlag<HardEvent::MTE3_S>(EVENT_ID0);
    WaitFlag<HardEvent::MTE3_S>(EVENT_ID0);
    // 标量重排尾部到 buffer 首部
    for (int32_t i = 0; i < numPerBlock; i++) {
        ubSrc.SetValue(i, ubSrc.GetValue(count - numPerBlock + i));
    }
    SetFlag<HardEvent::S_MTE3>(EVENT_ID0);
    WaitFlag<HardEvent::S_MTE3>(EVENT_ID0);
    DataCopy(gmDst[count - numPerBlock], ubSrc, numPerBlock);  // 搬尾部块
}
```
**要点**: V220 及以上架构可用 DataCopyPad 自动处理对齐，此模式用于老架构兼容

---

## 内存复用模式

### 模式 1: bf16 前后半段 buffer 共享
**适用场景**: bf16 输入需升精度到 fp32 计算
**来源**: ops-nn/vfusion/modulate, ops-nn/norm/layer_norm_v4

bf16 (2B) 放 buffer 后半段，Cast 到 fp32 (4B) 放前半段，空间刚好不重叠：
```cpp
// ubLength 已减半: ubLength = fullLength / 2
// 后半段 [ubLength, 2*ubLength): bf16 原始数据
DataCopyPad(xLocal[ubLength], gmX, ...);
// 前半段 [0, ubLength): fp32 结果（ubLength 个 fp32 = 2*ubLength 个 bf16 的空间）
auto xFp32 = xLocal.ReinterpretCast<float>();
Cast(xFp32, xLocal[ubLength], RoundMode::CAST_NONE, count);
```
**收益**: 节省一个完整 buffer 的 UB 空间

### 模式 2: 多阶段计算的 buffer 复用（虚拟寄存器法）
**适用场景**: 多步计算中各步的临时 buffer 生命周期不重叠
**来源**: ops-nn/rnn/dynamic_rnn

分配一大块 TBuf 后手动切分为固定数量的"虚拟寄存器"，不同阶段复用：
```cpp
pipe.InitBuffer(calcBuf, 4 * size * sizeof(float));
ubReg0 = calcBuf.Get<float>(4 * size);
ubReg1 = ubReg0[size];
ubReg2 = ubReg1[size];
ubReg3 = ubReg2[size];

// 阶段 1: f 门用 ubReg0
Sigmoid(ubReg0, fData, count);
// 阶段 2: f 门结果已消费完，i 门复用 ubReg0
Sigmoid(ubReg0, iData, count);  // 覆盖 ubReg0
```
**收益**: N 个计算阶段只需 4 个 buffer 槽（而非 N 个），UB 占用大幅降低

### 模式 3: 多行并行归约的中间 buffer 规划
**适用场景**: MergeN 模式同时处理多行
**来源**: ops-nn/norm/rms_norm MergeN

```cpp
// 多行 x^2 一起 ReduceSum，中间结果用 tmpBuf 存放
pipe.InitBuffer(tmpBuf, rowFactor * 64 * sizeof(float));  // 每行 64 个中间值

// 同时归约 calcRowNum 行
ReduceSumMultiN(rstdLocal, sqx, tmpLocal, calcRowNum, numCol, numColAlign);
// rstdLocal: [calcRowNum] 个标量结果
// sqx: [calcRowNum, numColAlign] 的 fp32 数据
```
**收益**: 多行一起归约，减少 ReduceSum 指令调用次数

---

## 归约指令组合

### 模式 1: 折半累加 + WholeReduceSum
**适用场景**: 大量元素（> 64）的精确求和
**来源**: ops-nn/norm/rms_norm reduce_common.h

```cpp
// 先折半到 64 个元素
int32_t bodyCount = findPowerTwo(count);  // 最大 2 的幂 ≤ count
int32_t tailCount = count - bodyCount;
if (tailCount > 0) {
    Add(src, src, src[bodyCount], tailCount);  // 尾部叠加
    PipeBarrier<PIPE_V>();
}
while (bodyCount > 64) {
    bodyCount /= 2;
    Add(src, src, src[bodyCount], bodyCount);  // 反复折半
    PipeBarrier<PIPE_V>();
}
// 最后 64 个 float 用硬件指令一步完成
WholeReduceSum<float, false>(src, src, 64, 1, 1, 1, DEFAULT_REPEAT_STRIDE);
```
**收益**: 比直接 WholeReduceSum 精度更好（减少浮点累加误差），且对任意长度 count 都适用

### 模式 2: 累加到 work buffer + WholeReduceSum
**适用场景**: 超大 count（需要多次 repeat）的求和
**来源**: ops-nn/norm/rms_norm_base.h

```cpp
// work buffer 只有 64 个 float
Duplicate(work_local, 0.0f, 64);  // 清零

// 用 BinaryRepeatParams 多次 repeat，每次累加 64 个 float
BinaryRepeatParams params;
params.src0RepStride = 256 / 32;   // 源数据每 repeat 跳 256B
params.src1RepStride = 0;          // work_local 原地累加
params.dstRepStride = 0;
uint32_t repeatTimes = count / 64;
Add(work_local, src_local, work_local, 64, repeatTimes, params);

// 最终归约
WholeReduceSum<float, false>(dst, work_local, 64, 1, 1, 1, DEFAULT_REPEAT_STRIDE);
```

### 模式 3: Softmax 二分累加法
**适用场景**: Softmax 归约求和（需要高精度且 count 很大）
**来源**: ops-nn/activation/softmax_v2

```cpp
// 找到最近 2 的幂作为折叠点
int64_t foldPoint = FindNearestPower2(vlCount);

// 主折叠: [0..foldPoint-1] + [foldPoint..2*foldPoint-1]
DataCopy(aReg, src[0]);
DataCopy(bReg, src[foldPoint]);
Add(cReg, aReg, bReg, mask);
ReduceSum(dReg, cReg, mask);
DataCopy(tmpDst, dReg);

// 递归折半直到只剩 1 个值...
```
**收益**: 数值稳定性优于顺序累加，适用于 Softmax 的 exp 求和

### 模式 4: 标量与向量管道同步（ReduceSum 后读标量值）
**适用场景**: ReduceSum 结果需要作为标量参与后续计算
**来源**: ops-nn/norm/rms_norm

```cpp
// 向量归约完成后，需要把结果从向量寄存器传递到标量寄存器
WholeReduceSum<float, false>(result, src, 64, 1, 1, 1, DEFAULT_REPEAT_STRIDE);

// V→S 管道同步: 等待向量管道完成，结果可被标量管道读取
SetFlag<HardEvent::V_S>(eventVS);
WaitFlag<HardEvent::V_S>(eventVS);
float value = result.GetValue(0);  // 标量读取

// 用标量值做后续向量运算前，需要 S→V 同步
float rstd = 1.0f / sqrt(value * avgFactor + epsilon);  // 标量计算
SetFlag<HardEvent::S_V>(eventSV);
WaitFlag<HardEvent::S_V>(eventSV);
Muls(output, input, rstd, count);  // 标量乘回向量
```
**要点**: `V_S` 和 `S_V` 是必须的管道同步屏障，缺少会导致读到脏数据

---

## API 使用优化模式

### 模式 1: TPipe 类外创建（标量常量折叠）
**适用场景**: 所有 TPipe 风格的算子
**来源**: ops-nn/vfusion/modulate

```cpp
// ✅ 类外创建 TPipe，以指针/引用传入
extern "C" __global__ __aicore__ void op_name(...) {
    TPipe pipe;                        // 在 entry function 中创建
    GET_TILING_DATA(td, tiling);
    OpKernel op;
    op.Init(..., &td, &pipe);         // 传指针
    op.Process();
}
class OpKernel {
    TPipe* pipe;                       // 成员是指针
    void Init(..., TPipe* pipePtr) { pipe = pipePtr; pipe->InitBuffer(...); }
};
```
**收益**: 编译器可将 TPipe 相关的标量地址计算折叠为常量，标量执行时间减少约 17%

### 模式 2: 精确 pipe_barrier 替代 PIPE_ALL
**适用场景**: 使用 TBuf 时需要手动同步
**来源**: ops-nn/norm/rms_norm, layer_norm_v4

```cpp
// ✅ 使用精确的管道 barrier
Cast(xFp32, xLocal, RoundMode::CAST_NONE, count);
PipeBarrier<PIPE_V>();         // 只等 Vector 管道完成
Mul(sqx, xFp32, xFp32, count);

// ❌ PIPE_ALL 会阻塞所有管道，串行化执行
pipe_barrier(PIPE_ALL);
```
**要点**:
- 使用 TQue 的 EnQue/DeQue 时，框架自动插入同步，无需手动 barrier
- 只有使用 TBuf 或同一 LocalTensor 的先写后读场景才需要 `PipeBarrier<PIPE_V>()`

### 模式 3: HardEvent 显式同步（跨管道数据传递）
**适用场景**: MTE2→V（搬入后计算）、V→S（归约后读标量）等跨管道场景
**来源**: ops-nn/norm/layer_norm_v4

```cpp
// MTE2 → V 显式同步（TBuf 场景，TQue 不需要）
DataCopyPad(xLocal, gmX, copyParams, padParams);
SetFlag<HardEvent::MTE2_V>(eventId);
WaitFlag<HardEvent::MTE2_V>(eventId);
Cast(xFp32, xLocal, RoundMode::CAST_NONE, count);  // 确保数据已搬入

// V → MTE2 反向同步（利用计算间隙搬入新数据）
SetFlag<HardEvent::V_MTE2>(eventId);
WaitFlag<HardEvent::V_MTE2>(eventId);
DataCopyPad(nextLocal, gmNext, ...);  // 在 V 计算时搬入下一批数据
```

### 模式 4: Matmul 高级 API 使用（MatMul 类算子）
**适用场景**: LSTM、FFN、FlashAttention 等含矩阵乘的算子
**来源**: ops-nn/rnn/dynamic_rnn, ops-transformer/ffn/ffn

```cpp
// 声明 Matmul 对象
matmul::Matmul<
    matmul::MatmulType<TPosition::GM, CubeFormat::ND, half>,     // A: GM
    matmul::MatmulType<TPosition::GM, CubeFormat::ND, half>,     // B: GM
    matmul::MatmulType<TPosition::GM, CubeFormat::ND, float>,    // C: GM (fp32 输出)
    matmul::MatmulType<TPosition::GM, CubeFormat::ND, half>,     // Bias
    RNN_MM_CFG> inputMM;

// Tiling 侧使用 MultiCoreMatmulTiling
matmul_tiling::MultiCoreMatmulTiling mmTiling;
mmTiling.SetAType(GM, ND, DT_FLOAT16);
mmTiling.SetBType(GM, ND, DT_FLOAT16);
mmTiling.SetCType(GM, ND, DT_FLOAT);
mmTiling.SetDim(aivCoreNum);
mmTiling.SetOrgShape(M, N, K);
mmTiling.GetTiling(tilingData.mmParam);

// Kernel 侧执行
inputMM.SetTensorA(gmA);
inputMM.SetTensorB(gmB);
inputMM.IterateAll(gmC, false);  // false=覆盖, true=累加
```

---

## 多核调度模式

### 模式 1: 大核/小核均衡分配
**适用场景**: 行数不整除核数的逐行处理算子
**来源**: ops-nn/norm/layer_norm_v4 MergeN, ops-nn/vfusion/modulate

```cpp
// Tiling 侧
uint32_t formerNum = totalRows % coreNum;      // 大核数量
uint32_t tailNum = coreNum - formerNum;         // 小核数量
tilingData.set_frontLength(CeilDiv(totalRows, coreNum));  // 大核行数
tilingData.set_tailLength(totalRows / coreNum);            // 小核行数
context->SetBlockDim(formerNum + tailNum);

// Kernel 侧
uint32_t myRows = (GetBlockIdx() < formerNum) ? frontLength : tailLength;
```

### 模式 2: 排序/归并算子的 4 的幂次核数
**适用场景**: 需要多核归并排序的算子（MoE Routing）
**来源**: ops-transformer/moe/moe_init_routing

```cpp
int64_t needCoreNum = CeilDiv(totalLength, sortLoopMaxElement);
needCoreNum = std::pow(4, CeilLog4(needCoreNum));  // 核数是 4^x
needCoreNum = std::min(needCoreNum, aivNum);
```
**要点**: 4 路归并排序要求核数是 4 的幂次，多余的核空闲

### 模式 3: 多阶段 Pipe Destroy + 重建
**适用场景**: 一个 Kernel 中包含多个独立计算阶段（排序 → 路由 → 搬运）
**来源**: ops-transformer/moe/moe_init_routing

```cpp
// 阶段 1: 排序
{
    TPipe sortPipe;
    MoeSortOp<half> sortOp(&sortPipe, &td);
    sortOp.Process();
    sortPipe.Destroy();  // 释放所有 UB buffer
}
SyncAll();  // 全核同步

// 阶段 2: 索引映射（复用释放的 UB 空间）
{
    TPipe routePipe;
    MoeRouteOp routeOp(&routePipe, &td);
    routeOp.Process();
    routePipe.Destroy();
}
SyncAll();

// 阶段 3: 数据搬运
{
    TPipe gatherPipe;
    MoeGatherOp gatherOp(&gatherPipe, &td);
    gatherOp.Process();
}
```
**收益**: 每个阶段可独立使用全部 UB 空间，不受其他阶段的 buffer 约束

### 模式 4: FlashAttention 的 bitfield TilingKey
**适用场景**: 复杂算子需要编码多个维度到 TilingKey
**来源**: ops-transformer/attention/flash_attention_score

```cpp
class TilingKey {
    uint32_t splitS1    : 1;   // 是否切 Q seq
    uint32_t splitS2    : 1;   // 是否切 K/V seq
    uint32_t splitD     : 1;   // 是否切 head dim
    uint32_t dtype      : 2;   // 数据类型
    uint32_t layoutType : 2;   // BSH/BNSD/SBH/TND
    uint32_t sparseType : 2;   // causal/band/prefix
    uint32_t reserved   : 23;
};
```
**收益**: 单个 32 位整数编码所有组合，Kernel 侧一次 TILING_KEY_IS 匹配

---

## 多芯片架构适配模式

### 模式 1: 按芯片架构选择 Tiling 策略
**适用场景**: 算子需同时支持 arch32（910B/910_93）和 arch35（950/910_95）
**来源**: ops-math/math/reduce_sum, ops-math/math/div

不同芯片的核数和 UB 大小不同，Tiling 策略需适配：
```cpp
// Host Tiling 侧: platform_ascendc 自动返回目标芯片的参数
auto platform = platform_ascendc::PlatformAscendC(context->GetPlatformInfo());
uint32_t coreNum = platform.GetCoreNumAiv();   // arch32: 如 20 核; arch35: 如 40 核
uint64_t ubSize;
platform.GetCoreMemSize(platform_ascendc::CoreMemType::UB, ubSize);
// arch32 (910B): ~192KB; arch35 (950): 更大

// 不同核数导致不同的切分策略
uint64_t blockFactor = CeilDiv(totalRows, coreNum);
// arch35 核数多 → 每核分到的行数更少 → 可能影响 MergeN 模式的选择
if (blockFactor * numColAlign * dtypeSize < MIN_TILE_SIZE) {
    // 单核数据太小，减少核数提高每核效率
    coreNum = CeilDiv(totalRows * numColAlign * dtypeSize, MIN_TILE_SIZE);
}
```
**要点**:
- 同一份 kernel 代码编译到不同芯片，通过 tiling 参数自动适配
- arch32 → arch35 主要差异：核数、UB 大小、部分指令能力
- CMakeLists 中 `SUPPORT_TILING_DIR` 控制 host 侧用哪套 tiling 逻辑

### 模式 2: 非对齐搬运的架构兼容
**适用场景**: CopyOut 数据量不是 32B 整数倍时的架构差异处理
**来源**: ops-nn/norm/rms_norm

```cpp
// arch35 (V220+): 直接用 DataCopyPad，硬件自动处理非对齐
DataCopyPad(gmDst, ubSrc, copyParams);  // 安全，不会越界写

// arch32 (旧架构): 需要手动处理尾部
if (count % numPerBlock == 0) {
    DataCopy(gmDst, ubSrc, count);
} else {
    int32_t aligned = count / numPerBlock * numPerBlock;
    DataCopy(gmDst, ubSrc, aligned);
    SetFlag<HardEvent::MTE3_S>(EVENT_ID0);
    WaitFlag<HardEvent::MTE3_S>(EVENT_ID0);
    // 标量重排尾部元素
    for (int32_t i = 0; i < numPerBlock; i++) {
        ubSrc.SetValue(i, ubSrc.GetValue(count - numPerBlock + i));
    }
    SetFlag<HardEvent::S_MTE3>(EVENT_ID0);
    WaitFlag<HardEvent::S_MTE3>(EVENT_ID0);
    DataCopy(gmDst[count - numPerBlock], ubSrc, numPerBlock);
}
```
**要点**: 优先使用 DataCopyPad，仅在需要兼容旧架构时才用手动处理

### 模式 3: 多架构算子的目录与构建组织
**适用场景**: 了解开源仓的多架构代码组织方式
**来源**: ops-math, ops-nn 通用模式

```
算子目录结构:
op_kernel/
  ├── op_name_apt.cpp          # 入口文件（所有架构共用）
  └── arch35/
      ├── op_name_regbase.h    # kernel 实现（TPipe 风格，regbase 命名）
      └── op_name_struct.h     # tiling 数据结构定义
op_host/
  ├── arch32/
  │   └── op_name_tiling_arch32.cpp  # arch32 芯片的 tiling 逻辑
  ├── arch35/
  │   └── op_name_tiling_arch35.cpp  # arch35 芯片的 tiling 逻辑
  ├── op_name_def.cpp                # 算子注册（OpDef）
  └── op_name_infershape.cpp         # InferShape/InferDataType

CMakeLists 配置（我们只关注 910 系列）:
  set(SUPPORT_COMPUTE_UNIT "ascend910_93" "ascend910b" "ascend950")
  set(SUPPORT_TILING_DIR   "arch32"       "arch32"     "arch35")
  # COMPUTE_UNIT 和 TILING_DIR 按位置一一对应
  # 910B/910_93 → arch32, 950/910_95 → arch35
  # kernel 代码统一放在 arch35/，所有芯片编译同一份
  # 仅 host 侧 tiling 按架构区分
```
**要点**:
- 复杂算子（FlashAttention、MC2 等）可能同时有 arch32/ 和 arch35/ 两套 kernel
- 简单算子只有 arch35/ kernel，所有芯片共用
- `_regbase` 后缀是新版代码命名惯例（不影响功能）

---

## 性能陷阱 + 实测数据 + 调试方法

> 前面的模式讲"怎么写快"；本节讲"哪些写法会把性能拖死"、"优化收益的实测证据"、"性能异常时怎么定位"。

### 性能陷阱（扫到这些写法就改）

| 陷阱 | 影响 | 修复 |
|------|------|------|
| Kernel 侧残留调试打印（`AscendC::PRINTF` 大量使用）| Scalar pipeline 占用 99%+，干扰 profiling | 移除或注释掉；少量保留影响可忽略 |
| `pipe_barrier(PIPE_ALL)` | 阻塞所有流水线、串行化执行 | 替换为精确 barrier：`PIPE_MTE2` / `PIPE_MTE3` / `PIPE_V` |
| Kernel 侧标量计算（循环中算 stride / 常量）| NPU 标量单元极慢 | 常量 / stride 预计算移到 Host 侧 Tiling |
| 单 buffer（`InitBuffer(q, 1, size)`）| CopyIn 和 Compute 串行 | 改 double buffer（`InitBuffer(q, 2, size)`）；搬运时间与计算时间相当时收益最大 |

### TBuf vs TQue（混淆会导致 NaN / 精度异常）

| 对象 | 是否提供 MTE2→V 同步 | 适用场景 |
|------|---------------------|---------|
| `TBuf` | ❌ 无 | 仅 V-pipe 内部中间缓冲（float32 中间结果等）|
| `TQue` | ✅ 完整流水线同步 | GM↔UB 的**所有** DMA 操作必须使用 TQue |

**典型错误**：用 TBuf 替代 TQue 做 DMA 缓冲 → ReduceSum 输出 NaN（数据未同步到向量单元）。

### 优化实测数据

#### TQueBind 消除冗余 UB→UB 拷贝

- **适用**：纯数据搬运算子（无计算阶段），用分离的 `TQue<VECIN>` + `TQue<VECOUT>` 时存在冗余 UB→UB DataCopy
- **方法**：改用 `TQueBind<VECIN, VECOUT>`，CopyIn 和 CopyOut 共享同一 UB buffer
- **收益**：搬运密集型算子提升显著；消除的冗余拷贝越多加速越明显
- **原理**：分离队列模式下 `DeQue(VECIN) → AllocTensor(VECOUT) → DataCopy` 对纯搬运算子是不必要的中间步骤，TQueBind 直接跳过

#### 多行合并搬运

- **适用**：大段连续直通拷贝（src 和 dst 地址偏移相同的连续行）
- **方法**：`blockCount > 1` 的 `DataCopyPad` 批量搬运，替代逐行循环
- **收益**：减少 DMA 发起次数；单次搬运数据量远小于 16KB 时收益最大
- **原理**：减少标量循环控制开销和 DMA 启动开销。Tiling 侧根据 UB 剩余空间动态计算 `maxMergeRows`

#### Reduction Row-Resident Fast Path

- **适用**：RMSNorm / LayerNorm / Softmax / normalize-after-reduce；归约轴是最后一维，输出 shape 与输入 shape 相同，且单行 live buffers 能放入 UB。
- **症状**：代码出现 `rstd = ComputeRowRstd(row)` 后又在 `ProcessOutput(row, rstd)` 中重新 `CopyXIn`；FP16/BF16 路径还可能先 cast 一次 x 到 FP32，输出阶段重新读 x 再 cast。
- **方法**：改为 `CopyInRow(x, side_inputs) -> ComputeReduce -> ComputeOutputReuseUb -> CopyOutRow`。reduce 后复用 UB 中的 `xLocal` / `xFp32` 和 `weightLocal` / `biasLocal`，不要二次读取同一行 x。
- **UB 预算**：必须计入 `xLocal`、side input local tensors、`yLocal`、`xFp32` / `weightFp32` / `square` / `exp` 等 FP32 tmp、reduce work buffer 和必要 scalar tmp。预算超过 UB 时保留 two-pass / tiled fallback。
- **验收**：row-resident fast path 中每行主输入 x 的 GM 读取次数为 1；FP16/BF16 的 `xFp32` 在 reduce 和 output 阶段复用；精度全量 case 不退化；典型 full-load shape 的 `msprof op Task Duration(us)` 下降。

#### Reduction Full-Load Fast Path 瘦身

- **适用**：已经实现 row-resident，但 profiling 仍显示中等 shape 下 `aiv_scalar_time` 偏高、MTE 指令数和 GM_to_UB 数据量与更快实现相同。
- **症状**：full-load 与 fallback 共用一个通用 class / `template<bool ROW_RESIDENT>`；fast-path TilingData 含 `dtypeKey`、`rowResidentFastPath`、`gmReadPerRow`、`fallbackTilingPattern`、`rowResidentUbBytes` 等热路径不需要的字段；Compute 被拆成多个成员函数并频繁访问 class member。
- **方法**：拆出独立 lean fast class / entry，fallback 单独成类或单独 entry；fast-path TilingData 只保留 kernel 真用字段；`hidden`、`rowAlign`、`rowsPerCore`、`eps`、`avgFactor` 等 hot 参数尽量局部化，能由 kernel 计算的不要从 tiling 传入。
- **证据**：优化前后对比 `PipeUtilization.csv` 的 `aiv_scalar_time`、`aiv_mte2_time`，以及 `Memory.csv` 的 MTE 指令数和 `GM_to_UB_datas(KB)`。若搬运量相同但耗时下降，说明主要收益来自控制/标量/调度开销下降。
- **验收**：全量精度不退；fast path entry 命中；中等 full-load shape 的 median `Task Duration(us)` 下降；大 hidden shape 不因拆分 fallback 而退化。

### 调试方法

**`AscendC::PRINTF`（标量打印）**
```cpp
AscendC::PRINTF("blockIdx=%u, value=%f\n", GetBlockIdx(), scalar_val);
```
- 无需编译宏保护
- 仅支持标量值
- 少量使用对 profiling 影响可忽略，大量使用会干扰 Scalar pipeline 利用率数据

**`AscendC::DumpTensor`（Tensor 数据 dump）**
```cpp
AscendC::DumpTensor(localTensor, 0, 32);  // offset=0, count=32
```
- 仅支持 UB 上的 LocalTensor
- 用于验证优化前后中间结果一致性

**msDebug（交互式调试）**
- 需要 MindStudio / msDebug 客户端连接设备
- 可在 kernel 代码中设置断点，查看寄存器和内存状态
- 适用于优化后性能异常（死循环 / hang）的排查
