#pragma once

#include "kernel_operator.h"

// 将该模板复制到算子的公共 kernel 头文件中，并按算子命名空间、
// GM/UB 行布局和尾块语义裁剪。DataCopyPadCustom 的 310P 分支参考
// moe_finalize_routing_v2_common.h；UB 到 GM 的非对齐写回必须先确认
// 目标 GM 行尾存在可覆盖 padding，不能把 32B 对齐当作扩大逻辑输出。
namespace ASCENDC_310P_COMPAT {
using namespace AscendC;

constexpr int64_t kBlockBytes = 32;

__aicore__ inline int64_t AlignUpInt64(int64_t value, int64_t unit)
{
    return unit == 0 ? value : (value + unit - 1) / unit * unit;
}

template <HardEvent event>
__aicore__ inline void SetAndWait(HardEvent evt)
{
    event_t eventId = static_cast<event_t>(GetTPipePtr()->FetchEventID(evt));
    SetFlag<event>(eventId);
    WaitFlag<event>(eventId);
}

template <typename T, typename CopyParamType, typename PadParamType>
__aicore__ inline void DataCopyPadCustom(
    LocalTensor<T> dstLocal, GlobalTensor<T> srcGm, CopyParamType params, PadParamType padParams)
{
#if defined(__CCE_AICORE__) && __CCE_AICORE__ == 200
    int64_t elem = params.blockLen / sizeof(T);
    int64_t elemPerBlock = kBlockBytes / sizeof(T);
    int64_t alignedElem = AlignUpInt64(elem, elemPerBlock);

    if (likely(alignedElem == elem)) {
        DataCopyParams copyParams = {
            params.blockCount, static_cast<uint16_t>(alignedElem / elemPerBlock), 0, 0};
        DataCopy(dstLocal, srcGm, copyParams);
        return;
    }

    DataCopyParams rowCopyParams = {1, static_cast<uint16_t>(alignedElem / elemPerBlock), 0, 0};
    for (uint32_t row = 0; row < params.blockCount; ++row) {
        DataCopy(dstLocal[row * alignedElem], srcGm[row * elem], rowCopyParams);
    }

    // 该兼容路径不会写入 padParams 指定的 padding 值。如果后续计算会读取
    // padded tail，需要按算子语义清零或填充 dstLocal[row * alignedElem + elem ...]。
    (void)padParams;
#else
    DataCopyPad(dstLocal, srcGm, params, padParams);
#endif
}

template <typename T>
__aicore__ inline void DataCopyPadCustom(GlobalTensor<T> dstGm, LocalTensor<T> srcLocal, DataCopyParams params)
{
#if defined(__CCE_AICORE__) && __CCE_AICORE__ == 200
    int64_t elem = params.blockLen / sizeof(T);
    int64_t elemPerBlock = kBlockBytes / sizeof(T);
    int64_t alignedElem = AlignUpInt64(elem, elemPerBlock);

    if (likely(alignedElem == elem)) {
        DataCopyParams copyParams = {
            params.blockCount, static_cast<uint16_t>(alignedElem / elemPerBlock), 0, 0};
        DataCopy(dstGm, srcLocal, copyParams);
        return;
    }

    // 与 moe_finalize_routing_v2_common.h 的 310P 写回方式保持一致：
    // 每个逻辑行按 32B 对齐长度写回。仅当 GM 行尾 padding 可覆盖、
    // 或调用点能证明被扩写区域不会被当作相邻逻辑输出读取时使用。
    DataCopyParams rowCopyParams = {1, static_cast<uint16_t>(alignedElem / elemPerBlock), 0, 0};
    for (uint32_t row = 0; row < params.blockCount; ++row) {
        DataCopy(dstGm[row * elem], srcLocal[row * alignedElem], rowCopyParams);
    }
#else
    DataCopyPad(dstGm, srcLocal, params);
#endif
}

template <typename T>
__aicore__ inline void CopyGmToUbPadCompat(
    LocalTensor<T> dstLocal, GlobalTensor<T> srcGm, DataCopyParams params, DataCopyPadParams padParams)
{
    DataCopyPadCustom(dstLocal, srcGm, params, padParams);
}

template <typename T>
__aicore__ inline void CopyGmToUbPadExtCompat(
    LocalTensor<T> dstLocal, GlobalTensor<T> srcGm, DataCopyExtParams params, DataCopyPadExtParams<T> padParams)
{
    DataCopyPadCustom(dstLocal, srcGm, params, padParams);
}

// 标量/短尾原子加写回的 310P 兼容路径。适用于 DataCopyPad 原来只写
// 一个标量、且目标 GM 后面紧邻其他逻辑元素的场景。调用点应在外层
// 使用 SetAtomicAdd/SetAtomicNone 包住该 helper；不要改成从 V 计算结果
// 直接 GetValue 后做 AscendC::AtomicAdd，除非已经补齐 V/S 同步并完成精度验证。
template <typename T>
__aicore__ inline void DataCopyAtomicCompat(GlobalTensor<T> dstGm, LocalTensor<T> srcLocal, int64_t elem)
{
#if defined(__CCE_AICORE__) && __CCE_AICORE__ == 200
    int64_t elemPerBlock = kBlockBytes / sizeof(T);
    int64_t alignedElem = AlignUpInt64(elem, elemPerBlock);
    if (alignedElem != elem) {
        SetAndWait<HardEvent::MTE2_S>(HardEvent::MTE2_S);
        SetAndWait<HardEvent::V_S>(HardEvent::V_S);
        for (int64_t i = elem; i < alignedElem; ++i) {
            srcLocal.SetValue(i, T(0));
        }
        SetAndWait<HardEvent::S_MTE3>(HardEvent::S_MTE3);
    }
    DataCopyParams copyParams = {1, static_cast<uint16_t>(alignedElem / elemPerBlock), 0, 0};
    DataCopy(dstGm, srcLocal, copyParams);
#else
    DataCopyPad(dstGm, srcLocal, {1, static_cast<uint16_t>(elem * sizeof(T)), 0, 0});
#endif
}

template <typename T>
__aicore__ inline void CopyUbToGmTailSafe(
    GlobalTensor<T> dstGm, LocalTensor<T> srcLocal, int64_t blockCount, int64_t blockLenBytes)
{
    int64_t elem = blockLenBytes / sizeof(T);
    int64_t elemPerBlock = kBlockBytes / sizeof(T);
    int64_t alignedElem = AlignUpInt64(elem, elemPerBlock);

    if (alignedElem == elem) {
        DataCopyPadCustom(dstGm, srcLocal,
            {static_cast<uint16_t>(blockCount), static_cast<uint16_t>(blockLenBytes), 0, 0});
        return;
    }

    if (blockCount != 1) {
        for (int64_t row = 0; row < blockCount; ++row) {
            CopyUbToGmTailSafe(dstGm[row * elem], srcLocal[row * alignedElem], 1, blockLenBytes);
            PipeBarrier<PIPE_MTE3>();
        }
        return;
    }

    if (elem < elemPerBlock) {
        for (int64_t i = 0; i < elem; ++i) {
            dstGm.SetValue(i, srcLocal.GetValue(i));
        }
        return;
    }

    int64_t mainElem = elem / elemPerBlock * elemPerBlock;
    if (mainElem > 0) {
        DataCopyParams mainParams = {1, static_cast<uint16_t>(mainElem / elemPerBlock), 0, 0};
        DataCopy(dstGm, srcLocal, mainParams);
    }

    // 最后一次 32B 写从逻辑尾部回退，避免覆盖当前行之外的输出元素。
    SetAndWait<HardEvent::MTE2_S>(HardEvent::MTE2_S);
    SetAndWait<HardEvent::V_S>(HardEvent::V_S);
    for (int64_t i = 0; i < elemPerBlock; ++i) {
        srcLocal.SetValue(mainElem + i, srcLocal.GetValue(elem - elemPerBlock + i));
    }
    SetAndWait<HardEvent::S_MTE3>(HardEvent::S_MTE3);

    DataCopyParams tailParams = {1, 1, 0, 0};
    DataCopy(dstGm[elem - elemPerBlock], srcLocal[mainElem], tailParams);
}

}  // namespace ASCENDC_310P_COMPAT
