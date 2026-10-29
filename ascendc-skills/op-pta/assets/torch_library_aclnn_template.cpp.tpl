// 路径 B: TORCH_LIBRARY + EXEC_NPU_CMD 接入模板 (推荐风格)
//
// 实际文件分布 (推荐约定):
//   1. ${op_name_snake}_torch_adpt.h          ← 本模板上半部分 (主实现)
//   2. csrc/torch_binding.cpp                 ← 追加 schema 定义 + PrivateUse1 注册
//   3. csrc/torch_binding_meta.cpp            ← 追加 Meta 实现 + Meta 注册
//
// 使用方法：把所有 ${VAR} 占位符替换为 Step 0 推导的实际值。
//   ${PROJECT_NS}       例: your_project         (你的项目 C++ namespace)
//   ${TORCH_NS}         例: _C_ascend            (Python torch.ops.<NS>.xxx 的 NS)
//   ${OP_NAME_CAMEL}    例: NgramSpecDecode
//   ${op_name_snake}    例: ngram_spec_decode
//   ${UPPER_SNAKE}      例: NGRAM_SPEC_DECODE   (大写蛇形,用于 include guard)
//   ${ACLNN_API}        例: aclnnNgramSpecDecode


// ==========================================================================
// 文件 1: <op_dir>/${op_name_snake}_torch_adpt.h  (主实现)
// ==========================================================================

#ifndef ${UPPER_SNAKE}_TORCH_ADPT_H
#define ${UPPER_SNAKE}_TORCH_ADPT_H

// ★ 头文件顺序: acl/acl.h 必须在 torch 之前 (KB-PTA-005)
#include "acl/acl.h"
#include <torch/extension.h>
#include "torch_npu/csrc/core/npu/NPUStream.h"
#include "aclnn_torch_adapter/op_api_common.h"    // EXEC_NPU_CMD 来源

namespace ${PROJECT_NS} {

// 主函数 (inline, 在 .h 中实现)
inline at::Tensor npu_${op_name_snake}(
    const at::Tensor& self,
    /* 其他参数,按 schema 声明 */
    int64_t some_attr)
{
    // 1. 参数校验 (按算子语义)
    TORCH_CHECK(self.is_privateuseone(),                          // C++ 不是 is_npu()
                "self must be on NPU");
    TORCH_CHECK(self.scalar_type() == at::kFloat || self.scalar_type() == at::kHalf,
                "only fp32/fp16 supported");

    // 2. 输出 shape 推导 (按算子语义)
    auto output_size = self.sizes();

    // 3. 分配输出 tensor
    //    ✅ at::empty_like / at::empty   (路径 B 标准做法)
    //    ❌ at::zeros_like   会与 EXEC_NPU_CMD 调度乱序 (见 stream_sync.md 方式 7)
    at::Tensor result = at::empty(output_size, self.options());

    // 4. 调用 aclnn API
    //    EXEC_NPU_CMD 内部已封装方式 3 (stream(false) + OpCommand lambda),自带正确同步
    //    内部还自动处理: aclnnXxxGetWorkspaceSize / workspace 分配 / aclnnXxx 调用 / 释放
    //    不需要 DO_COMPATIBILITY (那是路径 A 独有的)
    //    不需要手动获取 stream
    EXEC_NPU_CMD(${ACLNN_API}, self, some_attr, result);

    return result;
}

}  // namespace ${PROJECT_NS}

#endif  // ${UPPER_SNAKE}_TORCH_ADPT_H


// ==========================================================================
// 文件 2: 在 csrc/torch_binding.cpp 中追加如下注册代码
// ==========================================================================
#if 0   // 这部分代码追加到 torch_binding.cpp,不在本头文件

#include "<op_dir>/${op_name_snake}_torch_adpt.h"

// schema 定义 (整个项目通常只写一个 TORCH_LIBRARY_EXPAND 块, 在里面挂所有算子 def)
TORCH_LIBRARY_EXPAND(CONCAT(_C, _${PROJECT_NS}), ops) {
    ops.def("npu_${op_name_snake}(Tensor self, int some_attr) -> Tensor");
}

// PrivateUse1 (NPU) 实现 (同理,集中在一个 TORCH_LIBRARY_IMPL_EXPAND 块)
TORCH_LIBRARY_IMPL_EXPAND(CONCAT(_C, _${PROJECT_NS}), PrivateUse1, ops) {
    ops.impl("npu_${op_name_snake}", &${PROJECT_NS}::npu_${op_name_snake});
}

#endif


// ==========================================================================
// 文件 3: 在 csrc/torch_binding_meta.cpp 中追加 Meta 实现 + Meta 注册
// ==========================================================================
#if 0   // 这部分代码追加到 torch_binding_meta.cpp

namespace ${PROJECT_NS}::meta {

// Meta 实现: 只推导 shape/dtype, 不调 EXEC_NPU_CMD, 不分配 device 内存
inline at::Tensor ${op_name_snake}_meta(
    const at::Tensor& self,
    int64_t some_attr)
{
    return at::empty_like(self);   // 简单算子;多输出/shape变化按业务逻辑算
    // 多输出例子:
    //   return std::make_tuple(
    //       at::empty({batch_size}, self.options()),
    //       at::empty({batch_size * k}, self.options()));
    // 动态 shape (torch.compile 用):
    //   return at::empty_symint(out_shape_symint, self.options());
}

}  // namespace ${PROJECT_NS}::meta

// 集中注册 (与其他算子的 meta impl 放在同一个块)
TORCH_LIBRARY_IMPL_EXPAND(CONCAT(_C, _${PROJECT_NS}), Meta, ops) {
    ops.impl("npu_${op_name_snake}", &${PROJECT_NS}::meta::${op_name_snake}_meta);
}

#endif
