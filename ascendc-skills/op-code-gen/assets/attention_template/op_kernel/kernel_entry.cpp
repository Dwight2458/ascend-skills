// MIX 双 MatMul 算子入口（TPL 标准，硬约束 #12）
//   占位符说明（由 op-code-gen 按算子替换）：
//     KERNEL_NAME      — kernel 函数名（小写 snake_case，如 my_attention）
//     TILING_DATA_TYPE — TilingData 类名（大驼峰 + "TilingData"，如 MyAttentionTilingData）
//     OP_NAME          — 算子大驼峰名，与 tiling_key.h / OpDef 一致
#include "kernel_operator.h"
#include "impl.h"
#include "kernel_tiling_key.h"
using namespace AscendC;

// 文件作用域 feature declare —— 与官方 FlashAttentionScore 对齐
// （`KERNEL_TASK_TYPE_DEFAULT` 宏展开为 `auto __enable_feature_for_compile_default = value;`，
//  放文件作用域让 opc codegen 工具扫描到，而不是放到 template 函数体里变成 local）
KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIC_1_2);

template <uint32_t tKey>
__global__ __aicore__ void KERNEL_NAME(
    GM_ADDR input0, GM_ADDR input1, GM_ADDR input2,
    GM_ADDR output0, GM_ADDR output1, GM_ADDR output2,
    GM_ADDR workspace, GM_ADDR tiling)
{
    TPipe tPipe;
    AscendC::SetMaskNorm();

    // 注：`REGISTER_TILING_DEFAULT(TILING_DATA_TYPE)` 在这里会触发 "incomplete type 用 sizeof" 错误，
    // 因为 kernel_entry.cpp 在 opc PRECOMPILE/INFERCHANNEL 阶段还没拿到 TilingData 完整定义。
    // 官方 FA 能用 `REGISTER_TILING_DEFAULT` 是因为它**手写**了一份 `op_kernel/arch32/<op>_tiling.h`
    // 用 plain C++ class 提供完整类型。我们的 asset 走 opc auto-gen 路线，不需要此宏。
    GET_TILING_DATA_WITH_STRUCT(TILING_DATA_TYPE, tilingDataIn, tiling);
    const TILING_DATA_TYPE* __restrict tilingData = &tilingDataIn;
    const TCubeTiling* __restrict mm1Tiling = &(tilingData->mm1TilingData);
    const TCubeTiling* __restrict mm2Tiling = &(tilingData->mm2TilingData);

    if constexpr (tKey == 0) {
        NsOP_NAME::OpImpl op;
        REGIST_MATMUL_OBJ(&tPipe, GetSysWorkSpacePtr(),
                          op.mm1_, mm1Tiling, op.mm2_, mm2Tiling);
        op.Init(input0, input1, input2, output0, output1, output2,
                GetUserWorkspace(workspace), tilingData, &tPipe);
        op.Process();
    }
    // 扩展多变体（不同 dtype / layout / dropout 等）时：
    //   1) kernel_tiling_key.h 增加维度 / SEL 条目
    //   2) 此处增加 `else if constexpr (tKey == N) { ... }` 分支
    //   3) host.cpp Tiling 把 SetTilingKey(N) 指向对应 entry
}
