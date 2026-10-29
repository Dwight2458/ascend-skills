// 双 MatMul + Vector 后处理 实现骨架
// 三缓冲流水线：BMM1(i) | Vec1(i-1) + BMM2(i-1) | Vec2(i-2)
//
// 注：TILING_DATA_TYPE 类型由 opc 从 op_host/tiling.h 的 BEGIN_TILING_DATA_DEF 自动生成；
// PRECOMPILE 阶段 auto-gen 头还不可见，因此本文件对 TILING_DATA_TYPE 只做**前向声明**
// （见下方 `struct TILING_DATA_TYPE;`）。方法体内不能访问字段；字段读取放在 kernel_entry.cpp
// 经 `GET_TILING_DATA_WITH_STRUCT` 展开后做（把需要的字段以参数或局部变量传入）。
#ifndef OP_IMPL_H
#define OP_IMPL_H

#include "common.h"
using matmul::MatmulType;

// 前向声明 —— 类型由 opc 从 op_host 的 BEGIN_TILING_DATA_DEF 自动生成，
// 在 kernel_entry.cpp 经 GET_TILING_DATA_WITH_STRUCT 展开后才完整可见
struct TILING_DATA_TYPE;

// ============================================================
// 三缓冲状态结构：每个 pipeline stage 的运行时信息
// ============================================================
struct StageInfo {
    int64_t loopCount;       // 当前内层循环计数
    int64_t loopLimit;       // 内层循环上限
    int64_t taskId;
    int8_t  taskIdMod2;      // ping-pong 索引
    int32_t dim1RealSize;    // 第一维实际大小（含 tail）
    int32_t dim2RealSize;    // 第二维实际大小（含 tail）
    int32_t dim2AlignedSize; // 第二维对齐后大小
    int32_t vec1ChunkSize;   // Vec1 内部分块大小
    int32_t vec2ChunkSize;   // Vec2 内部分块大小
    int32_t vec1SplitN;      // Vec1 内部循环次数
    // 根据算子需要添加更多字段（偏移、索引等）
};

constexpr int64_t GM_DOUBLE_BUFFER = 2;

namespace NsOP_NAME {

class OpImpl {
public:
    __aicore__ inline OpImpl() {};
    // ⚠️ 前向声明限制：Init **body 内不得**访问 `tiling->xxx` 字段（incomplete type 编译失败）。
    // 实际工程里两种做法选一：
    //   方案 A（推荐）：把 tiling 指针只保存到成员，需要用的字段在 kernel_entry.cpp 里从
    //     tilingData 拆出来通过额外参数传进 Init（见下方 "建议替代签名"）。
    //   方案 B：照官方 FA，额外手写一份 `op_kernel/arch32/<op>_tiling.h` 里面是 plain C++
    //     class 提供完整类型，让 impl.h 包含之后可以直接访问字段。
    __aicore__ inline void Init(__gm__ uint8_t* in0, __gm__ uint8_t* in1, __gm__ uint8_t* in2,
                                __gm__ uint8_t* out0, __gm__ uint8_t* out1, __gm__ uint8_t* out2,
                                __gm__ uint8_t* workspace,
                                const TILING_DATA_TYPE* __restrict tiling, TPipe* tPipe);
    //   // 建议替代签名（方案 A）—— 把关键字段拆解显式传入，避开 incomplete type：
    //   __aicore__ inline void Init(__gm__ uint8_t* in0, ..., __gm__ uint8_t* workspace,
    //                               int64_t batchSize, int64_t seqLen, int64_t headDim, ...,
    //                               TCubeTiling mm1Tiling, TCubeTiling mm2Tiling,
    //                               TPipe* tPipe);
    __aicore__ inline void Process();

    // ============================================================
    // MatMul 类型定义 — 根据算子修改数据类型和转置标志
    // ============================================================
    // MM1: A(ND,half) × B(ND,half,transposed) → C(ND,float)
    using a1T = MatmulType<TPosition::GM, CubeFormat::ND, half>;
    using b1T = MatmulType<TPosition::GM, CubeFormat::ND, half, true>;
    using c1T = MatmulType<TPosition::GM, CubeFormat::ND, float>;
    using bias1T = MatmulType<TPosition::GM, CubeFormat::ND, float>;
    matmul::Matmul<a1T, b1T, c1T, bias1T, MM_CFG> mm1_;

    // MM2: A(ND,half) × B(ND,half) → C(ND,float)
    using a2T = MatmulType<TPosition::GM, CubeFormat::ND, half>;
    using b2T = MatmulType<TPosition::GM, CubeFormat::ND, half>;
    using c2T = MatmulType<TPosition::GM, CubeFormat::ND, float>;
    using bias2T = MatmulType<TPosition::GM, CubeFormat::ND, float>;
    matmul::Matmul<a2T, b2T, c2T, bias2T, MM_CFG> mm2_;

protected:
    // ============================================================
    // 初始化：GM 指针 + Workspace 布局 + UB Buffer 分配
    // ============================================================
    __aicore__ inline void InitGM(/* GM 指针设置 */);
    __aicore__ inline void InitWorkspace(__gm__ uint8_t* workspace);
    __aicore__ inline void InitBuffer();

    // ============================================================
    // 三缓冲流水线核心方法
    // ============================================================
    __aicore__ inline void WaitMM1Result(StageInfo& info) {
        mm1_.WaitIterateAll();
        mm1_.End();
    }
    __aicore__ inline void WaitMM2Result() {
        mm2_.WaitIterateAll();
        mm2_.End();
    }
    __aicore__ inline void IterateMM1(StageInfo& info);  // SetOrgShape + SetTensorA/B + SetTail + IterateAll
    __aicore__ inline void IterateMM2(StageInfo& info);  // 同上

    // ============================================================
    // Vector 处理阶段 — 算子核心业务逻辑在此实现
    // ============================================================
    __aicore__ inline void ProcessVec1(StageInfo& info);  // MM1 结果后处理（如 Scale + SoftMax + Cast）
    __aicore__ inline void ProcessVec2(StageInfo& info);  // MM2 结果后处理（如 累加 + Div + CopyOut）

    // ============================================================
    // UB Buffers — 根据算子 Vec 阶段需求调整数量和大小
    // ============================================================
    TBuf<> stage1Buf;      // Vec1 输入 buffer (~32KB)
    TBuf<> stage2Buf;      // Vec2 计算 buffer (~32KB)
    TBuf<> commonBuf;      // 共享临时 buffer (~32KB)
    // 根据需要添加更多 buffer（如 softmax 的 sum/max/exp）

    // ============================================================
    // GM Workspace — 中间结果双缓冲
    // ============================================================
    // MM1 输出 [2]: ping-pong
    GlobalTensor<float> mm1Res[2];
    // MM2 输出 [2]: ping-pong
    GlobalTensor<float> mm2Res[2];
    // Vec 中间结果 [2]: D>64 时 Vec2 需要额外空间
    GlobalTensor<float> vecRes[2];
    // Vec1 输出（复用 mm1Res 空间，类型转换后尺寸减半）
    GlobalTensor<half>  stage1Res[2];

    // ============================================================
    // Tiling 参数
    // ============================================================
    const TILING_DATA_TYPE* __restrict tilingData;
    TPipe* pipe;
    int32_t blockIdx;
};

// ============================================================
// Process(): 三缓冲流水线主循环
// 所有双 MatMul 算子通用，只需替换 IterateMM1/MM2 和 ProcessVec1/Vec2
// ============================================================
__aicore__ inline void OpImpl::Process()
{
    StageInfo stageInfo[3];
    int64_t taskId = 0;
    event_t evtMte3ToMte2 = static_cast<event_t>(GetTPipePtr()->FetchEventID(HardEvent::MTE3_MTE2));

    // 核内任务范围
    int64_t startIdx = blockIdx * splitFactorSize;
    int64_t endIdx = Min(startIdx + splitFactorSize, totalSize);

    bool notSecondLast = true, notLast = true;
    endIdx += 2; // 三缓冲多跑 +2 轮 flush

    for (int64_t innerIdx = startIdx; innerIdx < endIdx; innerIdx++) {
        if (innerIdx == endIdx - 2) notSecondLast = false;
        else if (innerIdx == endIdx - 1) notLast = false;
        bool notLastTwo = notSecondLast && notLast;

        int64_t loopLimit = 0;
        if (notLastTwo) {
            // 计算当前 inner 的各维度索引和 s2 循环上限
            // ComputeAxisIdx(innerIdx);
            loopLimit = /* CeilDiv(dim2Range, dim2Base) - 1 */ 0;
        }

        for (int64_t loopCount = 0; loopCount <= loopLimit; loopCount++) {
            // --- Stage: Wait MM1(i-1) ---
            if (taskId >= 1 && notLast) {
                WaitMM1Result(stageInfo[(taskId + 2) % 3]);
            }

            // --- Stage: Launch MM1(i) ---
            if (notLastTwo) {
                // SetExtraInfo(stageInfo[taskId % 3], ...);
                IterateMM1(stageInfo[taskId % 3]);
            }

            // --- Stage: Vec1(i-1) + signal for MM2 ---
            if (taskId > 0 && notLast) {
                ProcessVec1(stageInfo[(taskId + 2) % 3]);
                SetFlag<HardEvent::MTE3_MTE2>(evtMte3ToMte2);
            }

            // --- Stage: Wait MM2(i-2) ---
            if (taskId > 1) {
                WaitMM2Result();
            }

            // --- Stage: Launch MM2(i-1) ---
            if (taskId > 0 && notLast) {
                WaitFlag<HardEvent::MTE3_MTE2>(evtMte3ToMte2);
                IterateMM2(stageInfo[(taskId + 2) % 3]);
            }

            // --- Stage: Vec2(i-2) ---
            if (taskId > 1) {
                ProcessVec2(stageInfo[(taskId + 1) % 3]);
            }

            taskId++;
        }
    }
}

// ============================================================
// Workspace 布局初始化
// ============================================================
__aicore__ inline void OpImpl::InitWorkspace(__gm__ uint8_t* workspace)
{
    int64_t mm1Size = /* s1Base * s2Base * nRatio */ 0;
    int64_t mm1Offset = CeilDiv(mm1Size, 128) * 128 * sizeof(float);
    int64_t mm2Size = /* s1Base * dAlign16 */ 0;
    int64_t mm2Offset = CeilDiv(mm2Size, 128) * 128 * sizeof(float);

    // 每核总占用
    int64_t totalOffset = mm1Offset * GM_DOUBLE_BUFFER + mm2Offset * GM_DOUBLE_BUFFER;
    // if (dAlign16 > 64) totalOffset += mm2Offset * GM_DOUBLE_BUFFER; // vec2Res

    int64_t coreBase = blockIdx * totalOffset;

    // MM1 输出 (ping-pong)
    mm1Res[0].SetGlobalBuffer((__gm__ float*)(workspace + coreBase));
    mm1Res[1].SetGlobalBuffer((__gm__ float*)(workspace + coreBase + mm1Offset));

    // stage1 输出复用 mm1 空间（fp16 尺寸 = fp32 的一半）
    stage1Res[0].SetGlobalBuffer((__gm__ half*)(workspace + coreBase));
    stage1Res[1].SetGlobalBuffer((__gm__ half*)(workspace + coreBase + mm1Offset));

    // MM2 输出 (ping-pong)
    int64_t mm2Base = coreBase + mm1Offset * GM_DOUBLE_BUFFER;
    mm2Res[0].SetGlobalBuffer((__gm__ float*)(workspace + mm2Base));
    mm2Res[1].SetGlobalBuffer((__gm__ float*)(workspace + mm2Base + mm2Offset));

    // D>64 时 vec2 额外空间
    // vecRes[0].SetGlobalBuffer((__gm__ float*)(workspace + mm2Base + mm2Offset * 2));
    // vecRes[1].SetGlobalBuffer((__gm__ float*)(workspace + mm2Base + mm2Offset * 3));
}

} // namespace NsOP_NAME
#endif // OP_IMPL_H
