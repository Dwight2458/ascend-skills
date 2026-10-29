#include "__OP_NAME_SNAKE___tiling.h"
#include <cstdint>
#include "register/op_def_registry.h"
#include "graph/utils/type_utils.h"
#include "tiling/platform/platform_ascendc.h"

namespace optiling {
const uint32_t BLOCK_SIZE = 32;
const uint32_t BUFFER_NUM = 2;

static void SetTilingData(TilingData& tiling,
                          uint32_t smallCoreDataNum,
                          uint32_t bigCoreDataNum,
                          uint32_t tileDataNum,
                          uint32_t smallTailDataNum,
                          uint32_t bigTailDataNum,
                          uint32_t finalSmallTileNum,
                          uint32_t finalBigTileNum,
                          uint32_t tailBlockNum)
{
    tiling.set_smallCoreDataNum(smallCoreDataNum);
    tiling.set_bigCoreDataNum(bigCoreDataNum);
    tiling.set_tileDataNum(tileDataNum);
    tiling.set_smallTailDataNum(smallTailDataNum);
    tiling.set_bigTailDataNum(bigTailDataNum);
    tiling.set_finalSmallTileNum(finalSmallTileNum);
    tiling.set_finalBigTileNum(finalBigTileNum);
    tiling.set_tailBlockNum(tailBlockNum);
}

static ge::graphStatus TilingFunc(gert::TilingContext* context)
{
    TilingData tiling;
    uint64_t ubSize = 0;
    auto ascendcPlatform = platform_ascendc::PlatformAscendC(context->GetPlatformInfo());
    ascendcPlatform.GetCoreMemSize(platform_ascendc::CoreMemType::UB, ubSize);
    auto coreNum = ascendcPlatform.GetCoreNum();

    // 二元逐元素 vector 模板：tiling 由 x 的 shape/dtype 驱动。
    uint64_t inputNum =
        static_cast<uint64_t>(context->GetInputShape(0)->GetStorageShape().GetShapeSize());
    uint32_t typeLength = 0;
    ge::TypeUtils::GetDataTypeLength(
        context->GetInputDesc(0)->GetDataType(), typeLength);
    if (typeLength == 0) {
        return ge::GRAPH_FAILED;
    }
    if (inputNum == 0) {
        SetTilingData(tiling, 0, 0, 0, 0, 0, 0, 0, 0);
        context->SetBlockDim(1);
        tiling.SaveToBuffer(
            context->GetRawTilingData()->GetData(),
            context->GetRawTilingData()->GetCapacity());
        context->GetRawTilingData()->SetDataSize(tiling.GetDataSize());
        size_t *currentWorkspace = context->GetWorkspaceSizes(1);
        currentWorkspace[0] = 0;
        return ge::GRAPH_SUCCESS;
    }

    uint64_t inputLength = inputNum * static_cast<uint64_t>(typeLength);
    uint64_t inputBytes = static_cast<uint64_t>(typeLength);

    // x/y/z 共享 UB；int8 路径额外预留两个临时 TBuf。
    uint64_t ubDataNumber = (inputBytes == 1) ? 5 : 3;
    uint64_t tileBlockNum = (ubSize / BLOCK_SIZE / BUFFER_NUM) / ubDataNumber;
    if (tileBlockNum == 0) {
        return ge::GRAPH_FAILED;
    }
    uint64_t tileDataNum = (tileBlockNum * BLOCK_SIZE) / inputBytes;
    if (tileDataNum == 0) {
        return ge::GRAPH_FAILED;
    }

    uint64_t inputLengthAlign32 =
        (((inputLength + BLOCK_SIZE - 1) / BLOCK_SIZE) * BLOCK_SIZE);
    coreNum = (coreNum < inputLengthAlign32 / BLOCK_SIZE) ? coreNum
                                                          : inputLengthAlign32 / BLOCK_SIZE;
    coreNum = (coreNum >= 1) ? coreNum : 1;

    uint64_t everyCoreInputBlockNum = inputLengthAlign32 / BLOCK_SIZE / coreNum;
    uint64_t tailBlockNum = (inputLengthAlign32 / BLOCK_SIZE) % coreNum;

    uint64_t smallCoreDataNum = everyCoreInputBlockNum * BLOCK_SIZE / inputBytes;
    uint64_t smallTileNum = everyCoreInputBlockNum / tileBlockNum;
    uint64_t finalSmallTileNum =
        (everyCoreInputBlockNum % tileBlockNum) == 0 ? smallTileNum : smallTileNum + 1;
    uint64_t smallTailDataNum = smallCoreDataNum - (tileDataNum * smallTileNum);
    smallTailDataNum = smallTailDataNum == 0 ? tileDataNum : smallTailDataNum;

    everyCoreInputBlockNum += 1;
    uint64_t bigCoreDataNum = everyCoreInputBlockNum * BLOCK_SIZE / inputBytes;
    uint64_t bigTileNum = everyCoreInputBlockNum / tileBlockNum;
    uint64_t finalBigTileNum =
        (everyCoreInputBlockNum % tileBlockNum) == 0 ? bigTileNum : bigTileNum + 1;
    uint64_t bigTailDataNum = bigCoreDataNum - tileDataNum * bigTileNum;
    bigTailDataNum = bigTailDataNum == 0 ? tileDataNum : bigTailDataNum;

    if (smallCoreDataNum > UINT32_MAX || bigCoreDataNum > UINT32_MAX ||
        tileDataNum > UINT32_MAX || smallTailDataNum > UINT32_MAX ||
        bigTailDataNum > UINT32_MAX || finalSmallTileNum > UINT32_MAX ||
        finalBigTileNum > UINT32_MAX || tailBlockNum > UINT32_MAX) {
        return ge::GRAPH_FAILED;
    }

    SetTilingData(tiling,
                  static_cast<uint32_t>(smallCoreDataNum),
                  static_cast<uint32_t>(bigCoreDataNum),
                  static_cast<uint32_t>(tileDataNum),
                  static_cast<uint32_t>(smallTailDataNum),
                  static_cast<uint32_t>(bigTailDataNum),
                  static_cast<uint32_t>(finalSmallTileNum),
                  static_cast<uint32_t>(finalBigTileNum),
                  static_cast<uint32_t>(tailBlockNum));

    context->SetBlockDim(coreNum);
    tiling.SaveToBuffer(
        context->GetRawTilingData()->GetData(),
        context->GetRawTilingData()->GetCapacity());
    context->GetRawTilingData()->SetDataSize(tiling.GetDataSize());
    size_t *currentWorkspace = context->GetWorkspaceSizes(1);
    currentWorkspace[0] = 0;
    return ge::GRAPH_SUCCESS;
}
}  // namespace optiling

namespace ge {
static ge::graphStatus InferShape(gert::InferShapeContext* context)
{
    const gert::Shape* xShape = context->GetInputShape(0);
    gert::Shape* zShape = context->GetOutputShape(0);
    *zShape = *xShape;
    return GRAPH_SUCCESS;
}

static graphStatus InferDataType(gert::InferDataTypeContext* context)
{
    const auto inputDataType = context->GetInputDataType(0);
    context->SetOutputDataType(0, inputDataType);
    return ge::GRAPH_SUCCESS;
}
}  // namespace ge

namespace ops {
class __OP_NAME_CAMEL__ : public OpDef {
public:
    explicit __OP_NAME_CAMEL__(const char* name) : OpDef(name)
    {
        this->Input("x")
            .ParamType(REQUIRED)
            .DataType({__DTYPE_LIST__})
            .Format({__FORMAT_LIST__})
            .UnknownShapeFormat({__FORMAT_LIST__});
        this->Input("y")
            .ParamType(REQUIRED)
            .DataType({__DTYPE_LIST__})
            .Format({__FORMAT_LIST__})
            .UnknownShapeFormat({__FORMAT_LIST__});
        this->Output("z")
            .ParamType(REQUIRED)
            .DataType({__DTYPE_LIST__})
            .Format({__FORMAT_LIST__})
            .UnknownShapeFormat({__FORMAT_LIST__});
        this->SetInferShape(ge::InferShape).SetInferDataType(ge::InferDataType);
        this->AICore()
            .SetTiling(optiling::TilingFunc);
        // 按 design_plan.md §1 的 target_soc_shorts 展开，每个短名一条
        __AICORE_CONFIGS__
    }
};

OP_ADD(__OP_NAME_CAMEL__);
}  // namespace ops
