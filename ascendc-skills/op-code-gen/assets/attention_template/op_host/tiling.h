// TilingData 结构模板
// 根据算子需要添加/修改字段，保持分组结构
#include <tiling/tiling_api.h>
#include "register/tilingdata_base.h"

namespace optiling {

// 输入参数组
BEGIN_TILING_DATA_DEF(InputParams)
    TILING_DATA_FIELD_DEF(int64_t, bSize);
    TILING_DATA_FIELD_DEF(int64_t, s1Size);
    TILING_DATA_FIELD_DEF(int64_t, s2Size);
    TILING_DATA_FIELD_DEF(int64_t, dSize);
    TILING_DATA_FIELD_DEF(float, scaleValue);
    // 根据算子添加：n2Size, gSize 等
END_TILING_DATA_DEF;
REGISTER_TILING_DATA_CLASS(InputParamsOp, InputParams)

// 多核分配参数
BEGIN_TILING_DATA_DEF(MultiCoreParams)
    TILING_DATA_FIELD_DEF(int64_t, totalSize);
    TILING_DATA_FIELD_DEF(int64_t, splitFactorSize);
END_TILING_DATA_DEF;
REGISTER_TILING_DATA_CLASS(MultiCoreParamsOp, MultiCoreParams)

// 单核计算参数
BEGIN_TILING_DATA_DEF(CoreParams)
    TILING_DATA_FIELD_DEF(int32_t, s1BaseSize);
    TILING_DATA_FIELD_DEF(int64_t, s1OuterSize);
    TILING_DATA_FIELD_DEF(int32_t, s2BaseSize);
    TILING_DATA_FIELD_DEF(int32_t, nRatio);
END_TILING_DATA_DEF;
REGISTER_TILING_DATA_CLASS(CoreParamsOp, CoreParams)

// 顶层 TilingData：嵌套子结构 + MatMul tiling
BEGIN_TILING_DATA_DEF(OP_NAME_TilingData)
    TILING_DATA_FIELD_DEF_STRUCT(InputParams, inputParams);
    TILING_DATA_FIELD_DEF_STRUCT(MultiCoreParams, multiCoreParams);
    TILING_DATA_FIELD_DEF_STRUCT(CoreParams, coreParams);
    TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, mm1TilingData);
    TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, mm2TilingData);
    // 可选：TILING_DATA_FIELD_DEF_STRUCT(SoftMaxTiling, softmaxTilingData);
END_TILING_DATA_DEF;
REGISTER_TILING_DATA_CLASS(OP_NAME, OP_NAME_TilingData)

} // namespace optiling
