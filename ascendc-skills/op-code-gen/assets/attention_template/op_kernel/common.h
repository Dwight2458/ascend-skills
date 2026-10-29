// 公共定义模板：MatMul 类型 + 常量 + 工具函数
#ifndef OP_COMMON_H
#define OP_COMMON_H

#include "kernel_operator.h"
#include "kernel_tiling/kernel_tiling.h"
#include "lib/matmul_intf.h"
#include "lib/matrix/matmul/tiling.h"

using AscendC::LocalTensor;
using AscendC::GlobalTensor;
using AscendC::DataFormat;
using AscendC::ShapeInfo;
using AscendC::DataCopyParams;
using AscendC::DataCopyPadParams;
using AscendC::HardEvent;
using AscendC::SetFlag;
using AscendC::WaitFlag;
using AscendC::BinaryRepeatParams;
using AscendC::Cast;
using AscendC::RoundMode;
using AscendC::SoftmaxFlashV2;
using AscendC::SoftMaxShapeInfo;
using AscendC::TBuf;
using AscendC::TPipe;
using AscendC::TPosition;

// MatMul 配置
constexpr MatmulConfig MM_CFG = GetNormalConfig(true);

// 常量
constexpr int32_t BLOCK_BYTES = 32;
constexpr int32_t FP32_BLOCK_SIZE = BLOCK_BYTES / sizeof(float);   // 8
constexpr int32_t REPEAT_MAX_BYTES = 256;
constexpr int32_t REPEAT_MAX_SIZE = REPEAT_MAX_BYTES / sizeof(float); // 64

// 工具函数
template <typename T1, typename T2>
__aicore__ inline T1 CeilDiv(T1 a, T2 b) { return (b == 0) ? 0 : (a + b - 1) / b; }

template <typename T1, typename T2>
__aicore__ inline T1 Min(T1 a, T2 b) { return (a > b) ? b : a; }

__aicore__ inline int32_t Align16(int32_t v) { return CeilDiv(v, 16) * 16; }

// 2D DataCopy：处理对齐和非对齐两种情况
template <typename T>
__aicore__ inline void DataCopy2D(const LocalTensor<T>& dst, const GlobalTensor<T>& src,
                                   uint32_t rows, uint32_t cols, uint32_t srcStrideCols)
{
    uint64_t blockByte = 32;
    if (cols % (blockByte / sizeof(T)) == 0 && srcStrideCols % (blockByte / sizeof(T)) == 0) {
        auto colBlocks = CeilDiv(cols * sizeof(T), blockByte);
        auto srcBlocks = CeilDiv(srcStrideCols * sizeof(T), blockByte);
        DataCopyParams params(rows, colBlocks, srcBlocks - colBlocks, 0);
        DataCopy(dst, src, params);
    } else {
        auto colBytes = cols * sizeof(T);
        auto colAligned = CeilDiv(static_cast<int64_t>(cols), static_cast<int64_t>(blockByte / sizeof(T)))
                          * (blockByte / sizeof(T));
        DataCopyParams params(rows, colBytes, srcStrideCols * sizeof(T) - colBytes, 0);
        DataCopyPadParams padParams;
        padParams.isPad = true;
        padParams.rightPadding = colAligned - cols;
        padParams.paddingValue = 0;
        DataCopyPad(dst, src, params, padParams);
    }
}

#endif // OP_COMMON_H
