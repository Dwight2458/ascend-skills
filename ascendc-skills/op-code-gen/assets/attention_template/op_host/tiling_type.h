// 通用工具函数（直接复用，无需修改）
#pragma once
#include <cstdint>

namespace optiling {

#define CHECK_RET(cond, return_expr) do { if ((cond)) { return_expr; } } while (0)
#define CHECK_NULL(cond, return_expr) do { if ((cond == nullptr)) { return_expr; } } while (0)
#define LOG_PRINT(message, ...) do { printf(message, ##__VA_ARGS__); } while (0)

struct AiCoreParams {
    uint64_t ubSize;
    uint64_t blockDim;
    uint64_t aicNum;
    uint64_t l1Size;
    uint64_t l0aSize;
    uint64_t l0bSize;
    uint64_t l0cSize;
};

template <typename T> static T AlignUp(T a, T b) {
    return (b == 0) ? 0 : (a + b - 1) / b * b;
}

template <typename T> static T CeilDivision(T a, T b) {
    return (b == 0) ? 0 : (a + b - 1) / b;
}

// MIX 模式 BlockDim 换算：AIV 核数按 AIC:AIV 比例折算
uint32_t CalcTschBlockDim(uint32_t sliceNum, uint32_t aicCoreNum, uint32_t aivCoreNum) {
    if (aicCoreNum == 0 || aivCoreNum == 0 || aicCoreNum > aivCoreNum) return sliceNum;
    uint32_t ratio = aivCoreNum / aicCoreNum;
    return (sliceNum + ratio - 1) / ratio;
}

} // namespace optiling
