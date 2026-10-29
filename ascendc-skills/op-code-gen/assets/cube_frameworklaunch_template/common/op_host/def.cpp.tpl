#include "register/op_def_registry.h"

namespace ops {

class __OP_NAME_CAMEL__ : public OpDef {
public:
    explicit __OP_NAME_CAMEL__(const char* name) : OpDef(name)
    {
__INPUT_REGISTRATION_BLOCK__
__OUTPUT_REGISTRATION_BLOCK__
        // target_soc_shorts 由 design_plan.md 决定；每个短名至少一条 AddConfig。
__AICORE_CONFIG_BLOCK__
    }
};

OP_ADD(__OP_NAME_CAMEL__);

}  // namespace ops
