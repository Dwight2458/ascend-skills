#include "__OP_NAME_SNAKE__.h"
#include "__OP_NAME_SNAKE___tiling.h"

KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_AIC_ONLY);

extern "C" __global__ __aicore__ void __OP_NAME_SNAKE__(
    GM_ADDR a,
    GM_ADDR b,
    GM_ADDR bias,
    GM_ADDR c,
    GM_ADDR workspace,
    GM_ADDR tiling)
{
    REGISTER_TILING_DEFAULT(__OP_NAME_CAMEL__TilingData);
    GET_TILING_DATA(tilingData, tiling);

    AscendC::TPipe pipe;

    using KernelT = Ns__OP_NAME_CAMEL__::Kernel__OP_NAME_CAMEL__<
        __A_CPP_TYPE__, __B_CPP_TYPE__, __C_CPP_TYPE__, __BIAS_CPP_TYPE__>;

    KernelT op;
    REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), op.matmulObj, &tilingData.cubeTilingData);
    op.Init(a, b, bias, c, workspace, tilingData.localMemSize, tilingData.cubeTilingData);

    if (TILING_KEY_IS(1)) {
        op.template Process<false>(&pipe);
    }
}
