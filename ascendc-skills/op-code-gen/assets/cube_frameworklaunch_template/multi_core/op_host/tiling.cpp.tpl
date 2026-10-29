#include <algorithm>
#include <climits>
#include <cstdint>

#include "register/op_def_registry.h"
#include "tiling/platform/platform_ascendc.h"
#include "tiling/tiling_api.h"
#include "__OP_NAME_SNAKE___tiling.h"

using namespace matmul_tiling;

namespace optiling {

namespace {

constexpr int32_t BASE_M = __BASE_M__;
constexpr int32_t BASE_N = __BASE_N__;
constexpr int32_t MAX_SINGLE_CORE_M = __SINGLE_CORE_M__;
constexpr int32_t MIN_CUBE_BLOCK = 16;

int32_t AlignUp(int32_t value, int32_t align)
{
    if (value <= 0 || align <= 0) {
        return 0;
    }
    return (value + align - 1) / align * align;
}

uint32_t CeilDiv(uint32_t a, uint32_t b)
{
    return (b == 0U) ? 0U : (a + b - 1U) / b;
}

}  // namespace

ge::graphStatus __OP_NAME_CAMEL__TilingFunc(gert::TilingContext* context)
{
    if (context == nullptr) {
        return ge::GRAPH_FAILED;
    }

    auto ascendcPlatform = platform_ascendc::PlatformAscendC(context->GetPlatformInfo());
    auto shapeA = context->GetInputTensor(0)->GetOriginShape();
    auto shapeB = context->GetInputTensor(1)->GetOriginShape();
    if (shapeA.GetDimNum() != 2 || shapeB.GetDimNum() != 2) {
        return ge::GRAPH_FAILED;
    }

    int64_t m64 = shapeA.GetDim(0);
    int64_t k64 = shapeA.GetDim(1);
    int64_t bK64 = shapeB.GetDim(0);
    int64_t n64 = shapeB.GetDim(1);
    if (m64 <= 0 || n64 <= 0 || k64 <= 0 || k64 != bK64 ||
        m64 > INT32_MAX || n64 > INT32_MAX || k64 > INT32_MAX) {
        return ge::GRAPH_FAILED;
    }

    int32_t m = static_cast<int32_t>(m64);
    int32_t n = static_cast<int32_t>(n64);
    int32_t k = static_cast<int32_t>(k64);
    int32_t singleCoreM = std::min(MAX_SINGLE_CORE_M, AlignUp(m, MIN_CUBE_BLOCK));
    int32_t singleCoreN = AlignUp(n, MIN_CUBE_BLOCK);
    int32_t baseM = std::max(MIN_CUBE_BLOCK, std::min(BASE_M, singleCoreM));
    int32_t baseN = std::max(MIN_CUBE_BLOCK, std::min(BASE_N, singleCoreN));
    if (singleCoreM <= 0 || singleCoreN <= 0) {
        return ge::GRAPH_FAILED;
    }

    uint32_t mBlocks = CeilDiv(static_cast<uint32_t>(m), static_cast<uint32_t>(singleCoreM));
    uint32_t nBlocks = CeilDiv(static_cast<uint32_t>(n), static_cast<uint32_t>(singleCoreN));
    uint32_t totalBlocks = mBlocks * nBlocks;
    uint32_t aicCoreNum = ascendcPlatform.GetCoreNumAic();
    uint32_t usedCoreNum = totalBlocks == 0U ? 1U : std::min(totalBlocks, std::max(1U, aicCoreNum));

    MultiCoreMatmulTiling cubeTiling(ascendcPlatform);
    cubeTiling.SetDim(ascendcPlatform.GetCoreNumAiv());
    cubeTiling.SetAType(TPosition::GM, CubeFormat::ND, __MM_A_TILING_DTYPE__);
    cubeTiling.SetBType(TPosition::GM, CubeFormat::ND, __MM_B_TILING_DTYPE__);
    cubeTiling.SetCType(TPosition::GM, CubeFormat::ND, __MM_C_TILING_DTYPE__);
    // 如果算子无 bias，请删除 SetBiasType，并把 EnableBias 改为 false。
    cubeTiling.SetBiasType(TPosition::GM, CubeFormat::ND, __MM_BIAS_TILING_DTYPE__);
    cubeTiling.SetShape(m, n, k);
    cubeTiling.SetOrgShape(m, n, k);
    cubeTiling.SetSingleShape(singleCoreM, singleCoreN, -1);
    cubeTiling.SetFixSplit(baseM, baseN, -1);
    cubeTiling.EnableBias(true);
    cubeTiling.SetBufferSpace(-1, -1, -1);

    __OP_NAME_CAMEL__TilingData* tiling = context->GetTilingData<__OP_NAME_CAMEL__TilingData>();
    if (tiling == nullptr || cubeTiling.GetTiling(tiling->cubeTilingData) == -1) {
        return ge::GRAPH_FAILED;
    }

    uint64_t localMemSize = 0;
    ascendcPlatform.GetCoreMemSize(platform_ascendc::CoreMemType::UB, localMemSize);
    tiling->localMemSize = localMemSize;

    context->SetBlockDim(usedCoreNum);
    context->SetTilingKey(1);

    size_t* workspaceSizes = context->GetWorkspaceSizes(1);
    workspaceSizes[0] = static_cast<size_t>(ascendcPlatform.GetLibApiWorkSpaceSize());
    return ge::GRAPH_SUCCESS;
}

IMPL_OP_OPTILING(__OP_NAME_CAMEL__).Tiling(__OP_NAME_CAMEL__TilingFunc);

}  // namespace optiling
