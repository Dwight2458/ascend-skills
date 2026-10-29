# 代码模式参考

> 从 CANN 开源仓提取的真实代码模式，按主题组织。

## 目录

- Tiling 策略模式
- Kernel 结构模式
- MIX 模式（Cube + Vector 混合）
- DataCopy 搬运模式
- Buffer 规划模式
- 数据类型处理模式
- Host 侧算子注册模式
- Cube 侧 Tiling 模式
- UT 测试模式
- 三缓冲流水线模式
- SoftmaxFlashV2 调用模式
- BinaryRepeatParams 向量化模式
- GM Workspace 计算与布局模式
- HardEvent 同步模式

---

## Tiling 策略模式

### 模式 1: 逐行归约算子的 Shape 二维化 + 按行分核
**适用场景**: RMSNorm / LayerNorm / AddLayerNorm 等归一化算子
**来源**: ops-nn/norm/rms_norm, layer_norm_v4

```cpp
uint64_t numCol = gammaShape.GetShapeSize();
uint64_t numRow = xShape.GetShapeSize() / numCol;
uint32_t numColAlign = CeilDiv(numCol, dataPerBlock) * dataPerBlock;  // 32B 对齐

uint64_t blockFactor = CeilDiv(numRow, coreNum);
uint64_t useCoreNum = CeilDiv(numRow, blockFactor);
context->SetBlockDim(useCoreNum);
```

### 模式 2: 大小核均衡分法
**适用场景**: 需要严格负载均衡的场景
**来源**: ops-nn/norm/layer_norm_v4 MergeN

```cpp
uint32_t formerNum = totalRows % coreNum;     // 大核数量（多处理 1 行）
uint32_t tailNum = coreNum - formerNum;
uint32_t nRow = CeilDiv(totalRows, coreNum);  // 大核行数
uint32_t tailNRow = totalRows / coreNum;      // 小核行数

// Kernel 侧
uint32_t myRows = (GetBlockIdx() < formerNum) ? nRow : tailNRow;
uint32_t startRow = (GetBlockIdx() < formerNum)
    ? GetBlockIdx() * nRow
    : formerNum * nRow + (GetBlockIdx() - formerNum) * tailNRow;
```

### 模式 3: Norm 类 UB 预算与模式级联
**适用场景**: 需要根据 UB 容量选择不同处理策略
**来源**: ops-nn/norm/rms_norm, layer_norm_v4

```
MergeN（多行同时处理）→ Normal（整行一次处理）→ SplitD（列分块处理）
```

### 模式 4: 预计算标量值在 Tiling 中完成
**适用场景**: 所有需要标量除法/倒数的算子
**来源**: ops-nn/norm/ 全部

```cpp
// Host 侧
tiling->avgFactor = 1.0f / static_cast<float>(numCol);  // 直接赋值，非 set_xxx

// Kernel 侧直接使用，避免除法
Muls(result, result, tilingData->avgFactor, count);
```

### 模式 5: Tiling 保存方式
**适用场景**: msopgen 工程（`GetTilingData<T>()` 返回 nullptr，必须用 SaveToBuffer）

```cpp
static inline int64_t CeilDiv(int64_t a, int64_t b) { return (a + b - 1) / b; }

[OpName]TilingData tiling;  // 栈上创建，不用 GetTilingData<T>()
tiling.set_totalNum(totalIdx);
tiling.set_blockFactor(CeilDiv(totalIdx, coreNum));
tiling.SaveToBuffer(context->GetRawTilingData()->GetData(),
                    context->GetRawTilingData()->GetCapacity());
context->GetRawTilingData()->SetDataSize(tiling.GetDataSize());
```


### 模式 6: TilingKey 设置方式
**适用场景**: 所有算子（msopgen 工程无 TPL headers，用整数 TilingKey）

```cpp
context->SetTilingKey(0);  // 直接用整数，对应 Kernel 侧 TILING_KEY_IS(0)
```

---

## Kernel 结构模式

### 模式 1: Vector 标准入口（TPL 模板 + 7 文件结构）
**适用场景**: 所有 Vector 算子
**来源**: ops-nn/examples/add_example, 实战验证 MyGelu

msopgen 工程的 7 文件结构：

```
OpName/
├─ op_host/
│   ├─ <op_name>_tiling.h         # BEGIN_TILING_DATA_DEF + REGISTER_TILING_DATA_CLASS
│   ├─ <op_name>_tiling.cpp       # .set_xxx() + SaveToBuffer() + SetTilingKey()
│   ├─ <op_name>_def.cpp          # OP_ADD(OpName)
│   └─ <op_name>_infershape.cpp   # IMPL_OP_INFERSHAPE
└─ op_kernel/
    ├─ <op_name>_tiling_key.h     # ASCENDC_TPL_ARGS_DECL + ASCENDC_TPL_SEL
    ├─ <op_name>.h                # Ns<OpName>::OpName<T> 类定义（TilingData 用前向声明）
    └─ <op_name>.cpp              # template<uint32_t...> __global__ __aicore__ 入口
```

> ⚠️ **不要**手写 `op_kernel/<op_name>_tiling_data.h` — opc 从 `BEGIN_TILING_DATA_DEF` 自动生成，手写必冲突（`redefinition of 'OpNameTilingData'`）。

#### 1.1 `op_host/<op_name>_tiling.h` — TilingData 注册

```cpp
#ifndef MY_GELU_TILING_H
#define MY_GELU_TILING_H
#include "register/tilingdata_base.h"

namespace optiling {
BEGIN_TILING_DATA_DEF(MyGeluTilingData)
    TILING_DATA_FIELD_DEF(uint32_t, totalElems);
    TILING_DATA_FIELD_DEF(uint32_t, usedCoreNum);
    TILING_DATA_FIELD_DEF(uint32_t, formerNum);
    TILING_DATA_FIELD_DEF(uint32_t, formerElemsPerCore);
    TILING_DATA_FIELD_DEF(uint32_t, tailElemsPerCore);
    TILING_DATA_FIELD_DEF(uint32_t, tileElems);
    TILING_DATA_FIELD_DEF(uint32_t, dtypeKey);
END_TILING_DATA_DEF;
REGISTER_TILING_DATA_CLASS(MyGelu, MyGeluTilingData)
}
#endif
```

#### 1.2 `op_host/<op_name>_tiling.cpp` — Tiling 函数

```cpp
#include "register/op_def_registry.h"
#include "tiling/platform/platform_ascendc.h"
#include "my_gelu_tiling.h"

namespace optiling {

static ge::graphStatus MyGeluTilingFunc(gert::TilingContext *context) {
    // ...（shape 解析、分核、dtype 识别，省略）...
    uint32_t dtypeKey;
    auto dt = context->GetInputDesc(0)->GetDataType();
    if (dt == ge::DT_FLOAT16) dtypeKey = 0;
    else if (dt == ge::DT_FLOAT) dtypeKey = 1;
    else if (dt == ge::DT_BF16) dtypeKey = 2;
    else return ge::GRAPH_FAILED;

    MyGeluTilingData tiling;
    tiling.set_totalElems(totalElems);
    tiling.set_usedCoreNum(usedCoreNum);
    // ... set_xxx 其他字段
    tiling.set_dtypeKey(dtypeKey);
    tiling.SaveToBuffer(context->GetRawTilingData()->GetData(),
                        context->GetRawTilingData()->GetCapacity());
    context->GetRawTilingData()->SetDataSize(tiling.GetDataSize());

    context->SetBlockDim(usedCoreNum);
    context->SetTilingKey(dtypeKey);  // 对应 tiling_key.h 里声明的 entry
    size_t *ws = context->GetWorkspaceSizes(1);
    ws[0] = 16 * 1024 * 1024;
    return ge::GRAPH_SUCCESS;
}

IMPL_OP_OPTILING(MyGelu).Tiling(MyGeluTilingFunc);
}
```

#### 1.3 `op_kernel/<op_name>_tiling_key.h` — TPL 声明

**单维（dtype 分派）**：
```cpp
#ifndef MY_GELU_TILING_KEY_H
#define MY_GELU_TILING_KEY_H
#include "tiling/template_argument.h"

ASCENDC_TPL_ARGS_DECL(MyGelu,
    ASCENDC_TPL_UINT_DECL(tKey, ASCENDC_TPL_4_BW, ASCENDC_TPL_UI_LIST, 0, 1, 2));

ASCENDC_TPL_SEL(
    ASCENDC_TPL_ARGS_SEL(
        ASCENDC_TPL_UINT_SEL(tKey, ASCENDC_TPL_UI_LIST, 0, 1, 2))
);
#endif
```

**多维（dtype × flag）**：
```cpp
ASCENDC_TPL_ARGS_DECL(MyOp,
    ASCENDC_TPL_UINT_DECL(dtype,    ASCENDC_TPL_4_BW, ASCENDC_TPL_UI_LIST, 0, 1, 2),
    ASCENDC_TPL_UINT_DECL(hasBias,  ASCENDC_TPL_2_BW, ASCENDC_TPL_UI_LIST, 0, 1));

ASCENDC_TPL_SEL(
    ASCENDC_TPL_ARGS_SEL(
        ASCENDC_TPL_UINT_SEL(dtype,   ASCENDC_TPL_UI_LIST, 0, 1, 2),
        ASCENDC_TPL_UINT_SEL(hasBias, ASCENDC_TPL_UI_LIST, 0, 1))
);
// 生成 6 个 entry：(dtype, hasBias) = (0,0)/(1,0)/(2,0)/(0,1)/(1,1)/(2,1)
// Host 端 SetTilingKey 编码：dtype_val | (hasBias_val << 4)（4 是 dtype 的 bit 宽）
```

#### 1.4 `op_kernel/<op_name>.h` — Kernel 类（前向声明）

```cpp
#ifndef MY_GELU_H
#define MY_GELU_H
#include "kernel_operator.h"

// TilingData 由 opc 从 op_host/<op>_tiling.h 的 BEGIN_TILING_DATA_DEF 自动生成，
// 仅在 *.cpp 经 GET_TILING_DATA_WITH_STRUCT 展开后可见。此处用前向声明。
struct MyGeluTilingData;

using namespace AscendC;

namespace NsMyGelu {
template <typename T>
class MyGelu {
public:
    __aicore__ inline MyGelu() {}
    __aicore__ inline void Init(GM_ADDR x, GM_ADDR y, GM_ADDR workspace,
                                 const MyGeluTilingData &t) { /* 读字段 */ }
    __aicore__ inline void Process() { /* CopyIn / Compute / CopyOut */ }
};
}
#endif
```

#### 1.5 `op_kernel/<op_name>.cpp` — Kernel 入口

**单维**：
```cpp
#include "my_gelu.h"
#include "my_gelu_tiling_key.h"

template <uint32_t tKey>
__global__ __aicore__ void my_gelu(
    GM_ADDR x, GM_ADDR y, GM_ADDR workspace, GM_ADDR tiling)
{
    GET_TILING_DATA_WITH_STRUCT(MyGeluTilingData, tilingData, tiling);
    if constexpr (tKey == 0) {
        NsMyGelu::MyGelu<half> op;
        op.Init(x, y, workspace, tilingData); op.Process();
    } else if constexpr (tKey == 1) {
        NsMyGelu::MyGelu<float> op;
        op.Init(x, y, workspace, tilingData); op.Process();
    } else if constexpr (tKey == 2) {
        NsMyGelu::MyGelu<bfloat16_t> op;
        op.Init(x, y, workspace, tilingData); op.Process();
    }
}
```

**多维**：模板参数按 `ASCENDC_TPL_ARGS_DECL` 声明顺序给定
```cpp
template <uint32_t dtype, uint32_t hasBias>
__global__ __aicore__ void my_op(GM_ADDR x, GM_ADDR bias, GM_ADDR y,
                                  GM_ADDR workspace, GM_ADDR tiling) {
    GET_TILING_DATA_WITH_STRUCT(MyOpTilingData, tilingData, tiling);
    if constexpr (dtype == 0 && hasBias == 1) { /* fp16 + bias */ }
    else if constexpr (dtype == 0 && hasBias == 0) { /* fp16 only */ }
    // ...
}
```

**要点**:
- Host 端 SetTilingKey 对应 `ASCENDC_TPL_SEL` 声明的 entry 值。单维直接用声明值；多维按声明顺序左移 bit 宽度拼位
- `GET_TILING_DATA_WITH_STRUCT` 展开成栈上 TilingData + `InitTilingData<T>` 初始化（opc 生成）
- `if constexpr` 编译期裁剪死分支，每个 entry 只保留匹配的 kernel 代码
- Kernel 类模板在 `.h` 中定义，入口函数模板在 `.cpp` 中定义，两者通过前向声明 + 实例化顺序协作

### 模式 2a: Cube 标准入口（AIC_ONLY）
**适用场景**: 纯 Matmul 算子（无 Vector 后处理）
**来源**: 单 Matmul 场景

`op_kernel/<op_name>_tiling_key.h` 按模式 1.3 方式声明 entry。入口：

```cpp
#include "my_matmul.h"
#include "my_matmul_tiling_key.h"

template <uint32_t tKey>
__global__ __aicore__ void my_matmul(..., GM_ADDR workspace, GM_ADDR tiling) {
    KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_AIC_ONLY);
    GET_TILING_DATA_WITH_STRUCT(MyMatmulTilingData, tilingData, tiling);
    TPipe pipe;
    __gm__ uint8_t *userWorkspace = GetUserWorkspace(workspace);

    if constexpr (tKey == 0) {
        using aType = matmul::MatmulType<TPosition::GM, CubeFormat::ND, half, false>;
        using bType = matmul::MatmulType<TPosition::GM, CubeFormat::ND, half, false>;
        using cType = matmul::MatmulType<TPosition::GM, CubeFormat::ND, float>;
        matmul::Matmul<aType, bType, cType,
                       matmul::MatmulType<TPosition::GM, CubeFormat::ND, half>, CFG_MDL> mm;
        REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.mmTiling);
        NsMyMatmul::MyMatmul<half> op(mm);
        op.Init(..., &tilingData, &pipe);
        op.Process();
    }
    // ... 其他 tKey 分支
}
```

**要点**:
- `KERNEL_TYPE_AIC_ONLY` 声明纯 Cube 模式，仅 AIC 执行
- 无 AIC/AIV 分支，无 CrossCore 同步
- `REGIST_MATMUL_OBJ` 的 TCubeTiling 传**指针**（`&tilingData.mmTiling`）

### 模式 2b: MIX 标准入口
**适用场景**: Matmul + Vector 后处理的混合算子
**来源**: ops-transformer/ffn/ffn, ops-nn/matmul/fused_linear_online_max_sum

```cpp
#include "my_ffn.h"
#include "my_ffn_tiling_key.h"

template <uint32_t tKey>
__global__ __aicore__ void my_ffn(..., GM_ADDR workspace, GM_ADDR tiling) {
    KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIC_1_2);
    GET_TILING_DATA_WITH_STRUCT(MyFfnTilingData, tilingData, tiling);
    TPipe pipe;
    __gm__ uint8_t *userWorkspace = GetUserWorkspace(workspace);

    if constexpr (tKey == 0) {
        using mt = mmType<half, CubeFormat::ND>;
        typename mt::MT mm1; typename mt::MT mm2;
        REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(),
                          mm1, &tilingData.mm1Tiling,
                          mm2, &tilingData.mm2Tiling);
        NsMyFfn::MyFfn<half, mt> op(mm1, mm2);
        op.Init(..., &tilingData, &pipe);
        op.Process();
    }
}
```

**要点**:
- `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIC_1_2)` 声明 MIX 模式（1 AIC : 2 AIV）
- 需要 `ASCEND_IS_AIC` / `ASCEND_IS_AIV` 分支 + `SyncAll` 同步
- 可用 `KERNEL_TASK_TYPE(key, type)` 为特定 key 覆盖默认模式
- 单 Matmul: `REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.mmTiling)`
- 双 Matmul: `REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm1, &tilingData.mm1Tiling, mm2, &tilingData.mm2Tiling)`

### 模式 3: 权重一次加载常驻 UB
**适用场景**: 逐行处理中 weight/gamma 需要跨行复用
**来源**: ops-nn/norm/rms_norm

```cpp
void Process() {
    CopyInGamma();
    LocalTensor<T> gammaLocal = inQueueGamma.DeQue<T>();
    for (uint32_t i = 0; i < myRows; ++i) {
        CopyIn(i);
        Compute(i, gammaLocal);
        CopyOut(i);
    }
    inQueueGamma.FreeTensor(gammaLocal);
}
```

### 模式 4: 可选输入通过 tiling_key 分支处理
**适用场景**: 有 scale/shift/weight/bias 等可选输入的算子
**来源**: ops-nn/vfusion/modulate, ops-nn/norm/layer_norm_v4

对应 `tiling_key.h` 声明（配合模式 1.3）：
```cpp
ASCENDC_TPL_ARGS_DECL([OpName],
    ASCENDC_TPL_UINT_DECL(optionKey, ASCENDC_TPL_2_BW, ASCENDC_TPL_UI_LIST, 0, 1, 2));
ASCENDC_TPL_SEL(
    ASCENDC_TPL_ARGS_SEL(ASCENDC_TPL_UINT_SEL(optionKey, ASCENDC_TPL_UI_LIST, 0, 1, 2))
);
```

Host Tiling 侧：
```cpp
if (hasScale && hasShift)  context->SetTilingKey(0);
else if (!hasScale)        context->SetTilingKey(1);
else                       context->SetTilingKey(2);
```

Kernel 入口按模式 1.5，用 `template <uint32_t optionKey>` + `if constexpr` 分派各组合。

---

## MIX 模式（Cube + Vector 混合）

> 进入本节前先看 `mix_fusion_patterns.md`，按 `fusion_subtype` 选择路线。单 MatMul epilogue、双 MatMul activation、Attention 三缓冲不是同一种模板。

### 模式 0: 单 MatMul epilogue（VECIN + GetTensorC）
**适用场景**: Matmul 完成后做 tile-local 激活 / scale / cast / clamp 等一次 Vector 后处理，MatMul C tile 能放入 UB。
**来源**: `MatmulLeakyReluCustom`

```cpp
// Host tiling: C 输出位置必须是 VECIN，供 kernel GetTensorC 后接 Vector
cubeTiling.SetCType(TPosition::VECIN, CubeFormat::ND, matmul_tiling::DataType::DT_FLOAT);

// Kernel MatmulType 必须与 host SetCType 一致
Matmul<MatmulType<TPosition::GM, CubeFormat::ND, half>,
       MatmulType<TPosition::GM, CubeFormat::ND, half>,
       MatmulType<TPosition::VECIN, CubeFormat::ND, float>,
       MatmulType<TPosition::GM, CubeFormat::ND, float>> mm;

pipe.InitBuffer(outQueue, 1, tiling.baseM * tiling.baseN * sizeof(float));
REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.cubeTilingData);

while (mm.template Iterate<true>()) {
    LocalTensor<float> cLocal = outQueue.AllocTensor<float>();
    mm.template GetTensorC<true>(cLocal, false, true);
    LeakyRelu(cLocal, cLocal, alpha, tiling.baseM * tiling.baseN);
    outQueue.EnQue(cLocal);
    outQueue.DeQue<float>();
    DataCopy(cGm[offset], cLocal, copyParams);
    outQueue.FreeTensor(cLocal);
}
mm.End();
```

**要点**:
- Host `SetCType(TPosition::VECIN, ...)` 与 kernel `MatmulType<TPosition::VECIN,...>` 必须同时成立。
- `GetTensorC` 的同步模板参数必须和 `Iterate` 选择一致；异步 `<false>` 路线必须显式等待。
- C tile 超过 UB，或 tail / 宽 N / 多 tile 全量测试证明 `GetTensorC` local 布局不稳定时，不要用本模式，切到 GM fallback。

### 模式 0b: 单 MatMul epilogue（GM fallback）
**适用场景**: `mix_single_matmul_epilogue` 的 `VECIN + GetTensorC` 快路径在全量测试中不稳定，或 epilogue 临时 buffer 超过 UB。正确性优先，接受一次 GM 往返。
**来源**: MatmulSinh 实测回退模式

```cpp
__aicore__ inline void WaitMatmulOutputVisible()
{
    int32_t eventId = static_cast<int32_t>(GetTPipePtr()->FetchEventID(HardEvent::MTE3_V));
    SetFlag<HardEvent::MTE3_V>(eventId);
    WaitFlag<HardEvent::MTE3_V>(eventId);
}

// Host tiling: C 输出位置切到 GM；若 bias 由 Vector epilogue 显式处理，MatMul tiling 不启用 bias。
cubeTiling.SetCType(TPosition::GM, CubeFormat::ND, matmul_tiling::DataType::DT_FLOAT);
cubeTiling.EnableBias(false);

// Kernel MatmulType 必须与 host SetCType 一致。
Matmul<MatmulType<TPosition::GM, CubeFormat::ND, A>,
       MatmulType<TPosition::GM, CubeFormat::ND, B>,
       MatmulType<TPosition::GM, CubeFormat::ND, C>,
       MatmulType<TPosition::GM, CubeFormat::ND, Bias>> mm;

mm.SetTensorA(aGm[offsetA]);
mm.SetTensorB(bGm[offsetB]);
mm.SetTail(mUse, nUse, kUse);
mm.IterateAll(cGm[offsetC]);
WaitMatmulOutputVisible();  // 若用 IterateAll<false>，先 mm.WaitIterateAll()
mm.End();

for (uint32_t curM = 0; curM < mUse; curM += VEC_TILE_M) {
    uint32_t curCopyM = Min(VEC_TILE_M, mUse - curM);
    for (uint32_t curN = 0; curN < nUse; curN += VEC_TILE_N) {
        uint32_t curCopyN = Min(VEC_TILE_N, nUse - curN);
        uint32_t rowStride = AlignUp(curCopyN, elemsPerBlock);
        DataCopyPad(cLocal, cGm[offsetC + curM * N + curN], rowCopyInParams, padParams);
        // 可选：DataCopyPad biasLocal，然后 Add / activation / cast / Exp 等 Vector API
        VectorEpilogue(outLocal, cLocal, biasLocal, curCopyM, curCopyN, rowStride);
        DataCopyPad(cGm[offsetC + curM * N + curN], outLocal, rowCopyOutParams);
    }
}
```

**要点**:
- Host `SetCType(TPosition::GM, ...)` 与 kernel `MatmulType<TPosition::GM,...>` 必须同时成立。
- Bias 只能在 MatMul 或 Vector epilogue 中处理一次；若回退路径显式 `Add(bias)`，host tiling 必须 `EnableBias(false)`。
- Vector epilogue 独立扫描当前 core 的 `mUse * nUse` C block；`curN` 内层循环负责宽 N 分块，`rowStride` 按 UB 对齐，CopyIn/CopyOut 均用 `DataCopyPad`。
- 触发本模式时在 `development_record.md` / `optimization_report.md` 记录失败 case 类型，避免性能阶段重复套回不稳定快路径。

### 模式 1: SyncAll 单阶段同步
**适用场景**: Matmul 完成后做一次 Vector 后处理
**来源**: ops-transformer/ffn/ffn（简化场景）

```cpp
void Process() {
    // 阶段 1: Matmul（AIC 执行）
    mm_.SetTensorA(xGm_); mm_.SetTensorB(weightGm_);
    mm_.template IterateAll<true>(outputGm_, false);
    mm_.End();

    SyncAll();  // AIC→AIV 同步

    // 阶段 2: Vector 后处理（AIV 执行）
    if ASCEND_IS_AIV { VectorPostProcess(); }
    SyncAll();
}
```

### 模式 2: CrossCore 流水线同步（pipeline depth=2）
**适用场景**: Matmul 与 Vector 交替执行，流水线并行
**来源**: ops-nn/matmul/fused_linear_online_max_sum

```cpp
void CVProcess() {
    uint32_t pp = 0;
    for (uint64_t count = 0; count < loopCount; count++) {
        if ASCEND_IS_AIC {
            if (count >= ppCount) CrossCoreWaitFlag(SYNC_AIV_AIC_FLAG_LIST[pp]);
            MMCompute(...);
            CrossCoreSetFlag<SYNC_MODE2, PIPE_FIX>(SYNC_AIC_AIV_FLAG);
        }
        if ASCEND_IS_AIV {
            CrossCoreWaitFlag(SYNC_AIC_AIV_FLAG);
            VectorProcess(...);
            if ((count + ppCount < loopCount) && (loopCount > ppCount))
                CrossCoreSetFlag<SYNC_MODE2, PIPE_MTE3>(SYNC_AIV_AIC_FLAG_LIST[pp]);
        }
        pp = 1 - pp;
    }
}
```

### 模式 3: 双 Matmul + 中间激活（FFN 模式）
**适用场景**: FFN（MM1 + 激活 + MM2）
**来源**: ops-transformer/ffn/ffn

```cpp
// 注册两个 Matmul
REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm1, mm1Tiling, mm2, mm2Tiling);

// MM1 → workspace
mm1.SetTensorA(xGm); mm1.SetTensorB(w1Gm);
mm1.template IterateAll<true>(workspaceGm, false);
mm1.End();

SyncAll();  // Cube→Vector

// 激活（Vector）
ActivateInUB(workspaceGm, activatedGm);

SyncAll();  // Vector→Cube

// MM2 → output
mm2.SetTensorA(activatedGm); mm2.SetTensorB(w2Gm);
mm2.template IterateAll<true>(outputGm, false);
mm2.End();
```

### 模式 4: AIC/AIV 条件执行
**适用场景**: MIX 模式中分离 Cube 和 Vector 任务
**来源**: ops-nn/matmul/fused_linear_online_max_sum

```cpp
// AIV 独占初始化
if ASCEND_IS_AIV {
    pipe_->InitBuffer(calcBuf_, bufSize_);
    InitOutputAndWorkspace();
}

// AIC 不执行 Vector 操作
if ASCEND_IS_AIC {
    return;  // ASCEND_IS_AIV 检查后跳过 Vector 代码
}
```

---

## DataCopy 搬运模式

### 模式 1: DataCopyPad 标准参数配置
**适用场景**: 所有 GM↔UB 搬运
**来源**: ops-nn/examples/add_example

```cpp
DataCopyParams copyParams;
copyParams.blockCount = 1;
copyParams.blockLen = currentNum * sizeof(T);
copyParams.srcStride = 0;
copyParams.dstStride = 0;

// GM → UB（需要 padParams）
DataCopyPad(xLocal, xGm[offset], copyParams, {false, 0, 0, 0});

// UB → GM（不需要 padParams）
DataCopyPad(yGm[offset], yLocal, copyParams);
```

### 模式 2: 多行 stride 搬运
**适用场景**: 按行处理但需要一次搬多行
**来源**: ops-nn/rnn/dynamic_rnn

```cpp
DataCopyExtParams copyParams{
    static_cast<uint16_t>(handleL),
    static_cast<uint32_t>(colSize * sizeof(half)),
    static_cast<uint32_t>((stride - colSize) * sizeof(half)),
    0, 0};
DataCopyPadExtParams<half> padParams{true, 0, 0, half(0)};
DataCopyPad(localTensor, gmTensor[offset], copyParams, padParams);
```

### 模式 3: CopyOut 时使用实际宽度
**适用场景**: 所有 CopyOut 操作
**来源**: known_issues.md 精度陷阱

```cpp
// ✅ 正确: blockLen 使用实际元素数
copyParams.blockLen = actualCols * sizeof(half);

// ❌ 错误: 使用对齐后的宽度会覆盖相邻行数据
copyParams.blockLen = alignedCols * sizeof(half);
```

---

## Buffer 规划模式

### 模式 1: TQue + TBuf 标准组合
**适用场景**: 大多数向量计算算子
**来源**: ops-nn/norm/rms_norm

```cpp
TQue<QuePosition::VECIN, BUFFER_NUM> inQueueX;       // 输入：双缓冲
TQue<QuePosition::VECIN, 1> inQueueGamma;            // 权重：单缓冲
TQue<QuePosition::VECOUT, BUFFER_NUM> outQueueY;     // 输出：双缓冲
TBuf<TPosition::VECCALC> fpBuf;                       // fp32 中间计算
TBuf<TPosition::VECCALC> reduceBuf;                   // ReduceSum work buffer
```

> **关键**: TBuf 不提供 MTE2→V 同步，绝对不能用于 GM↔UB 的 DMA 操作

### 模式 2: bf16 的前后半段 buffer 复用
**适用场景**: bf16 输入需要转 fp32 计算
**来源**: ops-nn/vfusion/modulate

```cpp
uint32_t ubLength = std::is_same<T, bfloat16_t>::value ? fullLength / 2 : fullLength;
DataCopyPad(xLocal[ubLength], gmX[offset], copyParams, padParams);  // bf16 放后半段
Cast(xFp32, xLocal[ubLength], RoundMode::CAST_NONE, count);        // bf16→fp32 到前半段
```

---

## 数据类型处理模式

### 模式 1: fp16/bf16 → fp32 中间计算 → 转回
**适用场景**: 所有精度敏感的计算
**来源**: ops-nn/norm/rms_norm, layer_norm_v4

```cpp
if constexpr (std::is_same<T, half>::value || std::is_same<T, bfloat16_t>::value) {
    Cast(xFp32, xLocal, RoundMode::CAST_NONE, count);
    PipeBarrier<PIPE_V>();
    Mul(xFp32, xFp32, xFp32, count);
}

// 转回
if constexpr (std::is_same<T, half>::value) {
    Cast(yLocal, resultFp32, RoundMode::CAST_NONE, count);     // fp16: 无舍入
} else if constexpr (std::is_same<T, bfloat16_t>::value) {
    Cast(yLocal, resultFp32, RoundMode::CAST_RINT, count);     // bf16: 四舍五入
}
```

### 模式 2: ReduceSum 折半归约保精度
**适用场景**: 行内求和（均值/方差计算）
**来源**: ops-nn/norm/rms_norm

```cpp
float ReduceSumHalfInterval(const LocalTensor<float>& src, int32_t count) {
    if (likely(count > 64)) {
        int32_t bodyCount = findPowerTwo(count);
        int32_t tailCount = count - bodyCount;
        if (tailCount > 0) { Add(src, src, src[bodyCount], tailCount); PipeBarrier<PIPE_V>(); }
        while (bodyCount > 64) {
            bodyCount /= 2;
            Add(src, src, src[bodyCount], bodyCount);
            PipeBarrier<PIPE_V>();
        }
    }
    WholeReduceSum<float, false>(src, src, 64, 1, 1, 1, DEFAULT_REPEAT_STRIDE);
    SetFlag<HardEvent::V_S>(eventVS);
    WaitFlag<HardEvent::V_S>(eventVS);
    return src.GetValue(0);
}
```

### 模式 3: 除法 / 倒数选择 — Div 优于 Reciprocal
**适用场景**: Sigmoid / Softmax / LayerNorm 等需要 `1/x` 的算子
**来源**: 实战验证（Sigmoid 从 8/31 → 31/31 的优化）

**精度差异（量级）**

| API | 实现 | 相对精度 | CANN 社区标准达标 |
|-----|------|---------|-----------------|
| `Reciprocal(dst, src, n)` | 硬件近似 | ~12-bit（约 `2^-12`） | ❌ fp16/fp32 都**卡阈值边缘**（fp16 `2^-10` / fp32 `2^-13`），复杂算子必崩 |
| `Div(dst, num, denom, n)` | fp32 硬件除法 | ~23-bit（IEEE fp32 精度） | ✅ 稳定达标 |

**❌ 不推荐**
```cpp
// Sigmoid(x) = 1 / (1 + exp(-x))
Muls(tmp, xFp32, -1.0f, cnt);
Exp(tmp, tmp, cnt);
Adds(tmp, tmp, 1.0f, cnt);
Reciprocal(y, tmp, cnt);           // ← ~12-bit，MARE ~2e-3，8/31 pass
```

**✅ 推荐：重写公式 + Div**
```cpp
// Sigmoid(x) = exp(x) / (exp(x) + 1)  —— 代数等价，无 Reciprocal
Exp(tmp, xFp32, cnt);              // tmp = exp(x)
Adds(tmp2, tmp, 1.0f, cnt);        // tmp2 = exp(x) + 1
Div(y, tmp, tmp2, cnt);            // ← 硬件除法，MARE ~5e-4，31/31 pass
```

代价：多一个 VECCALC buffer（`tmp2`）。

**⚠️ 特别注意：`Rsqrt(dst, src, 1)` 对 count=1 标量精度暴崩**

用于 LayerNorm / RMSNorm 的 `1/sqrt(var+eps)` 时，**千万不要**直接用 `Rsqrt` 写成：
```cpp
Rsqrt(reduceBuf, reduceBuf, 1);              // ❌ 实测 MARE 从 3e-3 劣化到 10+，几乎全 case FAIL
```

标量场景（count=1）Rsqrt 走低精度硬件近似路径；改用 Sqrt + 标量倒数：
```cpp
Sqrt(reduceBuf, reduceBuf, 1);
float rsqrtVal = 1.0f / reduceBuf.GetValue(0);   // ✅ fp32 硬件除法稳定
```

Vector 场景（count ≫ 1）才可安全使用 `Rsqrt`。

### 模式 4: 激活函数优先用数值稳定等价式
**适用场景**: `GELU approximate=tanh` / Sigmoid / Swish / Softplus 等含 `tanh` / `exp` / `log` 的激活函数
**来源**: 实战验证（GELU PyTorch tanh 近似：直用 `Tanh` 在负尾部饱和，严格 MARE 失败）

原则：不要机械翻译用户公式。先查 CANN 内置算子或成熟实现的数值形式；涉及尾部饱和、近零输出、相对误差阈值时，优先改写成稳定等价式。

**GELU PyTorch tanh 稳定等价式**

```text
0.5 * x * (1 + tanh(z))
== x * sigmoid(2z)
== x / (exp(-abs(2z)) + 1) * exp(min(2z, 0))

z = sqrt(2/pi) * (x + 0.044715 * x^3)
```

**推荐 Ascend C 写法（fp32 中间计算）**
```cpp
constexpr float GELU_A = 0.044715f;
constexpr float GELU_B = 1.5957691216057308f;  // 2 * sqrt(2 / pi)

Mul(poly, xFp32, xFp32, cnt);          // x^2
Mul(poly, poly, xFp32, cnt);           // x^3
Muls(poly, poly, GELU_A, cnt);
Add(inner, xFp32, poly, cnt);
Muls(inner, inner, GELU_B, cnt);        // inner = 2z

Mins(expMin, inner, 0.0f, cnt);
Exp(expMin, expMin, cnt);               // exp(min(2z, 0))

Abs(denom, inner, cnt);
Muls(denom, denom, -1.0f, cnt);
Exp(denom, denom, cnt);
Adds(denom, denom, 1.0f, cnt);          // exp(-abs(2z)) + 1

Div(tmp, xFp32, denom, cnt);            // 比 Reciprocal 稳
Mul(yFp32, tmp, expMin, cnt);
```

要点：
- FP16/BF16 输入先升 FP32，输出前再 Cast 回目标 dtype。
- `Div(x, denom)` 优先于 `Reciprocal(denom)` 后乘，避免倒数近似精度不够。
- 若输出接近 0，MARE 会放大 `1e-7` 级绝对差；调试时同步检查 golden dtype 和近零分母，见 `precision_debug.md`。

---

## Host 侧算子注册模式

### 模式 1: OpDef 标准注册（算子工程方式）
**适用场景**: 算子工程（msOpGen 创建）
**来源**: 官方编程指南 — 算子原型定义

```cpp
namespace ops {
class [OpName] : public OpDef {
public:
    [OpName](const char* name) : OpDef(name) {
        this->Input("x")
            .ParamType(REQUIRED)
            .DataType({ge::DT_FLOAT16, ge::DT_FLOAT, ge::DT_INT32})
            .Format({ge::FORMAT_ND, ge::FORMAT_ND, ge::FORMAT_ND});
        this->Input("y")
            .ParamType(REQUIRED)
            .DataType({ge::DT_FLOAT16, ge::DT_FLOAT, ge::DT_INT32})
            .Format({ge::FORMAT_ND, ge::FORMAT_ND, ge::FORMAT_ND});
        this->Output("z")
            .ParamType(REQUIRED)
            .DataType({ge::DT_FLOAT16, ge::DT_FLOAT, ge::DT_INT32})
            .Format({ge::FORMAT_ND, ge::FORMAT_ND, ge::FORMAT_ND});

        this->SetInferShape(ge::InferShape);
        this->SetInferDataType(ge::InferDataType);
        this->AICore()
            .SetTiling(optiling::TilingFunc);
        // 按 design_plan.md §1 的 target_soc_shorts 展开，每个短名一条
        this->AICore().AddConfig("ascend910_93");
    }
};
OP_ADD([OpName]);
}
```

**要点**:
- DataType 和 Format 列表长度**必须一致**，保持一一对应
- 算子类型用大驼峰（AddCustom），文件名和核函数用下划线（add_custom）
- 转换规则：首字母小写，大写前插下划线（AbcDef → abc_def）
- 可用 `DataTypeList`/`FormatList` 简化某个输入支持与所有组合搭配的情况
- **AddConfig 按 `design_plan.md` §1 的 `target_soc_shorts` 展开**：列表有几个短名就写几条；短名白名单见 [SoC 分类短名](../../op-ascend-env/SKILL.md#soc-short-whitelist)

### 模式 2: Tiling 注册（SaveToBuffer 模式）
**适用场景**: 所有算子（msopgen 工程统一用此模式）

```cpp
namespace optiling {
static inline int64_t CeilDiv(int64_t a, int64_t b) { return (a + b - 1) / b; }

static ge::graphStatus [OpName]TilingFunc(gert::TilingContext* context) {
    [OpName]TilingData tiling;
    tiling.set_totalNum(totalIdx);
    tiling.set_blockFactor(CeilDiv(totalIdx, coreNum));

    context->SetBlockDim(usedCoreNum);
    context->SetTilingKey(0);
    tiling.SaveToBuffer(context->GetRawTilingData()->GetData(),
                        context->GetRawTilingData()->GetCapacity());
    context->GetRawTilingData()->SetDataSize(tiling.GetDataSize());
    return ge::GRAPH_SUCCESS;
}

IMPL_OP_OPTILING([OpName]).Tiling([OpName]TilingFunc);
}
```

---

## Cube 侧 Tiling 模式

### 模式 1: MultiCoreMatmulTiling 标准用法
**适用场景**: 大多数 Matmul 算子
**来源**: ops-nn/matmul/mat_mul_v3

```cpp
matmul_tiling::MultiCoreMatmulTiling mmTiling;
mmTiling.SetAType(matmul_tiling::TPosition::GM, matmul_tiling::CubeFormat::ND, dataType);
mmTiling.SetBType(matmul_tiling::TPosition::GM, matmul_tiling::CubeFormat::ND, dataType);
mmTiling.SetCType(matmul_tiling::TPosition::GM, matmul_tiling::CubeFormat::ND,
                  matmul_tiling::DataType::DT_FLOAT);
mmTiling.SetBias(true);
mmTiling.SetDim(coreNum);
mmTiling.SetOrgShape(M, N, K);
mmTiling.SetShape(M, N, K);
mmTiling.SetBufferSpace(-1, -1, -1);
mmTiling.GetTiling(tiling->mmTiling);

// workspace
size_t sysWs = ascendcPlatform.GetLibApiWorkSpaceSize();
size_t mmWs = static_cast<size_t>(mmTiling.GetWorkspaceSize());
size_t* ws = context->GetWorkspaceSizes(1);
ws[0] = sysWs + mmWs;
```

### 模式 2: MatmulApiTiling（单核场景）
**适用场景**: 不需要多核并行的 Matmul（如 GroupedMatmul 手动分核）
**来源**: ops-transformer/gmm/grouped_matmul

```cpp
matmul_tiling::MatmulApiTiling mmTiling;
mmTiling.SetAType(...);
mmTiling.SetBType(...);
mmTiling.SetShape(M, N, K);
mmTiling.SetBufferSpace(-1, -1, -1);
mmTiling.GetTiling(tiling->mmTiling);
// 注意: MatmulApiTiling 不设置 SetDim，由 Kernel 手动分核
```

### 模式 3: TilingData 中嵌入 TCubeTiling
**适用场景**: 所有 Cube / MIX 算子
**来源**: ops-transformer/ffn/ffn

```cpp
BEGIN_TILING_DATA_DEF([OpName]TilingData)
    TILING_DATA_FIELD_DEF(uint32_t, M);
    TILING_DATA_FIELD_DEF(uint32_t, N);
    TILING_DATA_FIELD_DEF(uint32_t, K);
    TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, mmTiling);      // 单 Matmul
    // 双 Matmul:
    // TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, mm1TilingData);
    // TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, mm2TilingData);
END_TILING_DATA_DEF;

REGISTER_TILING_DATA_CLASS([OpName], [OpName]TilingData)
```

---

## UT 测试模式

### 模式 1: Tiling UT（TilingContextFaker）
**适用场景**: Host 侧 Tiling 逻辑单元测试
**来源**: ops-nn/examples/add_example/tests/ut/op_host

```cpp
#include "gtest/gtest.h"
#include "tiling_test_utils.h"

TEST_F([OpName]TilingTest, BasicCase) {
    gert::Shape x_shape = {4, 128};
    gert::Shape y_shape = {4, 128};

    auto holder = gert::TilingContextFaker()
        .SetOpType("[OpName]").NodeIoNum(1, 1)
        .InputShapes({&x_shape}).OutputShapes({&y_shape})
        .PlatformInfo(...)
        .NodeInputTd(0, ge::DT_FLOAT16, ge::FORMAT_ND, ge::FORMAT_ND)
        .TilingData(param.get()).Workspace(ws_size).Build();

    EXPECT_EQ(tiling_func(tiling_context), ge::GRAPH_SUCCESS);
}
```

### 模式 2: Kernel UT（ICPU_RUN_KF）
**适用场景**: Device 侧 Kernel 逻辑单元测试
**来源**: ops-nn/examples/add_example/tests/ut/op_kernel

```cpp
#include "gtest/gtest.h"
#include "kernel_ut_utils.h"

TEST_F([OpName]KernelTest, BasicCase) {
    // 准备数据
    uint8_t* x = AllocGM(dataSize);
    uint8_t* y = AllocGM(dataSize);
    uint8_t* tiling = AllocTiling(sizeof([OpName]TilingData));

    // 设置 tiling
    [OpName]TilingData* td = reinterpret_cast<[OpName]TilingData*>(tiling);
    td->totalNum = 1024;
    td->blockFactor = 256;
    td->ubFactor = 64;

    // 运行 kernel
    ICPU_SET_TILING_KEY(0);
    SetKernelMode(KernelMode::AIV_MODE);  // Vector 算子
    // SetKernelMode(KernelMode::MIX_MODE);  // MIX 算子
    ICPU_RUN_KF([op_name], numBlocks, x, y, workspace, tiling);

    // 验证结果
    // ...
}
```

---

## SoftmaxFlashV2 调用模式

**适用场景**: 任何需要 SoftMax 的算子，支持 Online SoftMax（分块累积 max/sum）。

```cpp
// 1. 调用前必须设置 ShapeInfo
uint32_t shape[] = {rows, alignedCols};
uint32_t orgShape[] = {rows, realCols};
srcTensor.SetShapeInfo(ShapeInfo(2, shape, 2, orgShape, DataFormat::ND));

// sumUb/maxUb/expUb 的 shape
uint32_t msShape[] = {rows, fp32BaseSize};  // fp32BaseSize = 8 (32B 对齐)
sumUb.SetShapeInfo(ShapeInfo(2, msShape, DataFormat::ND));
maxUb.SetShapeInfo(ShapeInfo(2, msShape, DataFormat::ND));
expUb.SetShapeInfo(ShapeInfo(2, msShape, DataFormat::ND));

// 2. Kernel 侧动态生成 tiling
SoftMaxTiling tiling = AscendC::SoftMaxFlashV2TilingFuncImpl(
    rows, alignedCols, sizeof(float), sizeof(float),
    tmpBuf.GetSize() / sizeof(float),
    !isFirstBlock,     // false: 初始化 max/sum; true: 增量更新
    isBasicBlock);     // srcM%8==0 && srcK%64==0

// 3. 调用（模板参数：DataType, InitMax, UseExp, UseExpFusion, IsLastIter, Config）
// 第一个块: InitMax=false
SoftmaxFlashV2<float, false, true, true/false, false, SM_CFG>(
    src, sum, max, src, exp, sum, max, tmpBuf.ReinterpretCast<uint8_t>(), tiling);
// 后续块: InitMax=true（增量更新已有 max/sum）
SoftmaxFlashV2<float, true, true, true/false, false, SM_CFG>(
    src, sum, max, src, exp, sum, max, tmpBuf.ReinterpretCast<uint8_t>(), tiling);
```

**所需 UB buffer**:
- softmaxSumBuf[2]: rows × 32B × 2（双缓冲，跨 multiCoreIdx 交替）
- softmaxMaxBuf: rows × 32B
- softmaxExpBuf[2]: rows × 32B × 2（双缓冲，跨 taskId 交替）
- commonTBuf: 通用临时 buffer（SoftMax workspace）

---

## BinaryRepeatParams 向量化模式

**适用场景**: 逐行 Mul 或 Div，一个操作数是逐行标量（如 softmax 的 exp/sum），另一个是矩阵。

```cpp
BinaryRepeatParams rp;
// 标量操作数（expUb/sumUb）: 每行 fp32BaseSize=8 个 float，紧密排列
rp.src0BlkStride = 0;
rp.src0RepStride = 1;  // 每行跳 1 个 block (8 floats = 32B)
// 矩阵操作数: 每行 dAlign16 个 float
rp.src1RepStride = dAlign16 / blockSize;  // blockSize = 8
rp.dstRepStride = dAlign16 / blockSize;

// 按 repeatMaxSize=64 分块调用（避免单次 repeat 超限制）
int32_t loops = dAlign16 / repeatMaxSize;
int32_t remain = dAlign16 % repeatMaxSize;
for (int i = 0; i < loops; i++)
    Mul(dst[i*repeatMaxSize], scalar[rowOffset], src[i*repeatMaxSize],
        repeatMaxSize, numRows, rp);
if (remain)
    Mul(dst[loops*repeatMaxSize], scalar[rowOffset], src[loops*repeatMaxSize],
        remain, numRows, rp);

// Div 同理，但 src0/src1 角色互换：
// rp.src0BlkStride = 1; rp.src0RepStride = dAlign16/blockSize;  // 矩阵
// rp.src1BlkStride = 0; rp.src1RepStride = 1;                    // 标量
```

---

## HardEvent 同步模式

**适用场景**: 多阶段流水线中精确控制管道间数据依赖。

```cpp
// 动态分配 event ID（用完需释放）
event_t eMte2V = static_cast<event_t>(GetTPipePtr()->AllocEventID<HardEvent::MTE2_V>());
// 使用
SetFlag<HardEvent::MTE2_V>(eMte2V);
WaitFlag<HardEvent::MTE2_V>(eMte2V);
// 释放
GetTPipePtr()->ReleaseEventID<HardEvent::MTE2_V>(eMte2V);

// 静态获取 event ID（不需要释放）
event_t eMte3V = static_cast<event_t>(GetTPipePtr()->FetchEventID(HardEvent::MTE3_V));
SetFlag<HardEvent::MTE3_V>(eMte3V);
WaitFlag<HardEvent::MTE3_V>(eMte3V);
```

**常用 HardEvent 类型**:
- `MTE2_V`: GM→UB 搬运完成后通知 Vector 可以计算
- `V_MTE2`: Vector 计算完成后通知可以搬入新数据
- `V_MTE3`: Vector 计算完成后通知可以搬出结果
- `MTE3_MTE2`: 搬出完成后通知可以搬入（阶段间数据依赖）
- `MTE3_V`: 搬出完成后通知 Vector 可以复用 buffer
- `V_S` / `S_V`: Vector 和 Scalar 管道同步（归约后读标量值）
