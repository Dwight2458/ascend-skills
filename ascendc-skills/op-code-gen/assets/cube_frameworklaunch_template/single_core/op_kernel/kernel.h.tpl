#pragma once

#include "kernel_operator.h"
#ifndef ASCENDC_CUBE_ONLY
#define ASCENDC_CUBE_ONLY
#endif
#include "lib/matmul_intf.h"

namespace Ns__OP_NAME_CAMEL__ {

using namespace matmul;

__aicore__ inline uint32_t CeilDiv(uint32_t a, uint32_t b)
{
    return (a + b - 1) / b;
}

template <typename AType, typename BType, typename CType, typename BiasType>
class Kernel__OP_NAME_CAMEL__ {
public:
    __aicore__ inline Kernel__OP_NAME_CAMEL__() {}

    __aicore__ inline void Init(
        GM_ADDR a,
        GM_ADDR b,
        GM_ADDR bias,
        GM_ADDR c,
        GM_ADDR workspace,
        uint64_t memSize,
        const TCubeTiling& tiling)
    {
        (void)workspace;
        tiling_ = tiling;
        localMemSize_ = memSize;
        aGlobal_.SetGlobalBuffer(reinterpret_cast<__gm__ AType*>(a), tiling.M * tiling.Ka);
        bGlobal_.SetGlobalBuffer(reinterpret_cast<__gm__ BType*>(b), tiling.Kb * tiling.N);
        cGlobal_.SetGlobalBuffer(reinterpret_cast<__gm__ CType*>(c), tiling.M * tiling.N);
        biasGlobal_.SetGlobalBuffer(reinterpret_cast<__gm__ BiasType*>(bias), tiling.N);

        int32_t offsetA = 0;
        int32_t offsetB = 0;
        int32_t offsetC = 0;
        int32_t offsetBias = 0;
        CalcOffset(GetBlockIdx(), tiling, offsetA, offsetB, offsetC, offsetBias);
        aGlobal_ = aGlobal_[offsetA];
        bGlobal_ = bGlobal_[offsetB];
        cGlobal_ = cGlobal_[offsetC];
        biasGlobal_ = biasGlobal_[offsetBias];
    }

    template <bool setTmpSpace = false>
    __aicore__ inline void Process(AscendC::TPipe* pipe)
    {
        if (GetBlockIdx() >= 1) {
            return;
        }

        if constexpr (setTmpSpace) {
            AscendC::TBuf<> tmpMMFormatUb;
            AscendC::LocalTensor<uint8_t> mmFormatUb;
            pipe->InitBuffer(tmpMMFormatUb, localMemSize_);
            mmFormatUb = tmpMMFormatUb.Get<uint8_t>(localMemSize_);
            matmulObj.SetLocalWorkspace(mmFormatUb);
        }

        matmulObj.SetTensorA(aGlobal_);
        matmulObj.SetTensorB(bGlobal_);
        // 如果算子无 bias，请删除 host Bias 类型设置、kernel SetBias 与 biasGlobal_。
        matmulObj.SetBias(biasGlobal_);
        matmulObj.IterateAll(cGlobal_);
        matmulObj.End();
    }

    __aicore__ inline void CalcOffset(
        int32_t blockIdx,
        const TCubeTiling& tiling,
        int32_t& offsetA,
        int32_t& offsetB,
        int32_t& offsetC,
        int32_t& offsetBias)
    {
        auto mSingleBlocks = CeilDiv(tiling.M, tiling.singleCoreM);
        auto mCoreIdx = blockIdx % mSingleBlocks;
        auto nCoreIdx = blockIdx / mSingleBlocks;

        offsetA = mCoreIdx * tiling.Ka * tiling.singleCoreM;
        offsetB = nCoreIdx * tiling.singleCoreN;
        offsetC = mCoreIdx * tiling.N * tiling.singleCoreM + nCoreIdx * tiling.singleCoreN;
        offsetBias = nCoreIdx * tiling.singleCoreN;
    }

public:
    Matmul<
        MatmulType<AscendC::TPosition::GM, CubeFormat::ND, AType>,
        MatmulType<AscendC::TPosition::GM, CubeFormat::ND, BType>,
        MatmulType<AscendC::TPosition::GM, CubeFormat::ND, CType>,
        MatmulType<AscendC::TPosition::GM, CubeFormat::ND, BiasType>> matmulObj;

private:
    AscendC::GlobalTensor<AType> aGlobal_;
    AscendC::GlobalTensor<BType> bGlobal_;
    AscendC::GlobalTensor<CType> cGlobal_;
    AscendC::GlobalTensor<BiasType> biasGlobal_;
    TCubeTiling tiling_;
    uint64_t localMemSize_ = 0;
};

}  // namespace Ns__OP_NAME_CAMEL__
