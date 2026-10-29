// Host 侧模板：OOP Tiling + OpDef + InferShape
// 复杂算子推荐用 Tiling 类封装，简单算子可用单函数
#include "register/op_def_registry.h"
#include "tiling.h"
#include "tiling_type.h"
#include <tiling/platform/platform_ascendc.h>

using namespace ge;

// ==================== Tiling 类 ====================
namespace optiling {

class OpTiling {
public:
    explicit OpTiling(gert::TilingContext* ctx) : ctx_(ctx) {
        tilingData.SetDataPtr(ctx_->GetRawTilingData()->GetData());
    }

    ge::graphStatus DoTiling() {
        auto ret = GetShapeAttrs();  if (ret != GRAPH_SUCCESS) return ret;
        ret = GetPlatformInfo();     if (ret != GRAPH_SUCCESS) return ret;
        ret = ComputeTiling();       if (ret != GRAPH_SUCCESS) return ret;
        ret = ComputeMatMulTiling(); if (ret != GRAPH_SUCCESS) return ret;
        ret = ComputeWorkspace();    if (ret != GRAPH_SUCCESS) return ret;
        return PostTiling();
    }

protected:
    // 1. 解析输入 shape 和属性
    ge::graphStatus GetShapeAttrs() {
        // auto& shape0 = ctx_->GetInputShape(0)->GetStorageShape();
        // bSize = shape0.GetDim(0); ...
        // tilingData.inputParams.set_bSize(bSize); ...
        return GRAPH_SUCCESS;
    }

    // 2. 获取平台信息
    ge::graphStatus GetPlatformInfo() {
        auto platform = platform_ascendc::PlatformAscendC(ctx_->GetPlatformInfo());
        aivNum = platform.GetCoreNumAiv();
        aicNum = platform.GetCoreNumAic();
        platform.GetCoreMemSize(platform_ascendc::CoreMemType::UB, ubSize);
        platform.GetCoreMemSize(platform_ascendc::CoreMemType::L1, l1Size);
        platform.GetCoreMemSize(platform_ascendc::CoreMemType::L0_C, l0cSize);
        return GRAPH_SUCCESS;
    }

    // 3. 计算分块参数
    ge::graphStatus ComputeTiling() {
        // s1Basic = min(64, AlignUp(s1Size, 16));
        // if (totalTasks > aivNum) s1Basic = min(128, ...); // 动态增大
        // s2Basic = min(128, AlignUp(s2Size, 16));
        // tilingData.coreParams.set_s1BaseSize(s1Basic); ...
        // SetMultiCoreParams: totalSize, splitFactorSize
        return GRAPH_SUCCESS;
    }

    // 4. MatMul Tiling（使用 MatmulApiTiling）
    ge::graphStatus ComputeMatMulTiling() {
        auto platform = platform_ascendc::PlatformAscendC(ctx_->GetPlatformInfo());
        matmul_tiling::MatmulApiTiling mm1Api(platform);
        matmul_tiling::MatmulApiTiling mm2Api(platform);

        // MM1: A × B^T → C
        // mm1Api.SetAType(GM, ND, FP16, false);
        // mm1Api.SetBType(GM, ND, FP16, true);   // transposed
        // mm1Api.SetCType(GM, ND, FLOAT);
        // mm1Api.SetShape(s1Basic, s2Basic * nRatio, dSize);
        // mm1Api.SetOrgShape(s1Size, s2Basic * nRatio, s1Stride, s2Stride);
        // mm1Api.SetBias(false);
        // mm1Api.SetBufferSpace(l1Size, l0cSize);
        // mm1Api.GetTiling(tilingData.mm1TilingData);
        // tilingData.mm1TilingData.set_shareMode(0);
        // tilingData.mm1TilingData.set_shareL1Size(l1Size);
        // tilingData.mm1TilingData.set_shareL0CSize(l0cSize);

        // MM2: A × B → C（类似配置）
        return GRAPH_SUCCESS;
    }

    // 5. Workspace 计算
    ge::graphStatus ComputeWorkspace() {
        size_t* ws = ctx_->GetWorkspaceSizes(1);
        // int64_t bmm1Bytes = nRatio * s1Basic * s2Basic * sizeof(float);
        // int64_t bmm2Bytes = s1Basic * alignedD * sizeof(float);
        // ws[0] = (bmm1Bytes * 2 + bmm2Bytes * (dSize > 64 ? 4 : 2)) * aivNum + RESERVE_SIZE;
        return GRAPH_SUCCESS;
    }

    // 6. 保存 Tiling 数据
    ge::graphStatus PostTiling() {
        ctx_->GetRawTilingData()->SetDataSize(tilingData.GetDataSize());
        // MIX 模式 BlockDim 需按比例换算
        // uint32_t blockDim = CalcTschBlockDim(actualUsedAivNum, aicNum, aivNum);
        // ctx_->SetBlockDim(blockDim);
        //
        // TilingKey 必须对应 op_kernel/kernel_tiling_key.h 的 ASCENDC_TPL_SEL 声明。
        // 多变体扩展：在 tiling_key.h 增加维度，本函数按 shape / dtype / flags 选 entry。
        // 多维按声明顺序 + bit 宽度手动拼位，或用 GET_TPL_TILING_KEY(...)（见硬约束 #12）。
        ctx_->SetTilingKey(0);
        return GRAPH_SUCCESS;
    }

protected:
    gert::TilingContext* ctx_;
    OP_NAME_TilingData tilingData;
    uint32_t aivNum, aicNum;
    uint64_t ubSize, l1Size, l0cSize;
};

// Tiling 入口
static ge::graphStatus TilingFunc(gert::TilingContext* context) {
    OpTiling tiling(context);
    return tiling.DoTiling();
}

// Tiling 注册（IMPL_OP_OPTILING 方式，与 OpDef 解耦）
IMPL_OP_OPTILING(OP_NAME)
    .Tiling(TilingFunc);

} // namespace optiling

// ==================== InferShape ====================
namespace ge {
static ge::graphStatus InferShape(gert::InferShapeContext* context) {
    return GRAPH_SUCCESS;
}
}

// ==================== OpDef ====================
namespace ops {
class OP_NAME : public OpDef {
public:
    explicit OP_NAME(const char* name) : OpDef(name) {
        // this->Input("input0").ParamType(REQUIRED).DataType({DT_FLOAT16}).Format({FORMAT_ND});
        // this->Output("output0").ParamType(REQUIRED).DataType({DT_FLOAT}).Format({FORMAT_ND});
        // this->Attr("attr0").AttrType(OPTIONAL).Float(1.0);
        this->SetInferShape(ge::InferShape);
        this->AICore().AddConfig("ascend910b");
    }
};
OP_ADD(OP_NAME);
}
