// 路径 A: op-plugin aclnn 适配代码模板
// 使用方法：把所有 ${VAR} 占位符替换为 Step 0 推导的实际值。
//   ${OP_NAME_CAMEL}    例: CumSum
//   ${op_name_snake}    例: cumsum
//   ${ACLNN_API}        例: aclnnCumsum
// 详细模式按算子语义选用,见 references/code_patterns.md。

#include "op_plugin/AclOpsInterface.h"      // 回退接口
#include "op_plugin/OpApiInterface.h"       // 自身声明 (codegen 生成)
#include "op_plugin/utils/op_api_common.h"  // EXEC_NPU_CMD / DO_COMPATIBILITY 宏

namespace op_api {
using npu_preparation = at_npu::native::OpPreparation;

// ========== 主函数 ==========
at::Tensor ${op_name_snake}(const at::Tensor& self, /* 其他参数 */) {
    // 1. 兼容性检查：aclnn API 不可用时回退到 acl_op
    //    判定:先 grep AclOpsInterface.h 看是否有 acl_op::${op_name_snake} 声明
    //         有 -> 保留下行;无 -> 删除整行(见 KB-PTA-002)
    DO_COMPATIBILITY(${ACLNN_API}, acl_op::${op_name_snake}(self, /* 其他参数 */));

    // 2. 推导输出 shape 和 dtype (按需替换)
    auto output_size = op_infer::input_same_output_size(self);   // 其他可选:见 code_patterns.md "常用输出 Shape 推导函数"
    at::ScalarType result_type = self.scalar_type();

    // 3. 分配输出 tensor (op-plugin 路径:用 OpPreparation 保留 NPU format)
    at::Tensor result = npu_preparation::apply_tensor_without_format(
        output_size, self.options().dtype(result_type));

    // 4. 执行 aclnn 算子
    //    若需传 at::ScalarType 给 aclnn API,先转: convert_to_acl_data_type(dtype)
    EXEC_NPU_CMD(${ACLNN_API}, self, /* 其他参数 */, result);

    return result;
}

// ========== out 变体 ==========
at::Tensor& ${op_name_snake}_out(const at::Tensor& self, /* 其他参数 */,
                                  at::Tensor& result) {
    DO_COMPATIBILITY(${ACLNN_API}, acl_op::${op_name_snake}_out(self, /* ... */, result));
    npu_preparation::check_tensor({self}, result, result, self.sizes());
    EXEC_NPU_CMD(${ACLNN_API}, self, /* 其他参数 */, result);
    return result;
}

// ========== inplace 变体 ==========
at::Tensor& ${op_name_snake}_(at::Tensor& self, /* 其他参数 */) {
    DO_COMPATIBILITY(aclnnInplace${OP_NAME_CAMEL},
                     acl_op::${op_name_snake}_(self, /* ... */));
    npu_preparation::check_memory({self}, {self});                // 防 self/output 重叠
    EXEC_NPU_CMD(aclnnInplace${OP_NAME_CAMEL}, self, /* 其他参数 */);
    return self;
}

}  // namespace op_api
