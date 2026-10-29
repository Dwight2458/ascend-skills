#include "register/op_def_registry.h"

namespace ge {

static graphStatus InferShapeFor__OP_NAME_CAMEL__(gert::InferShapeContext* context)
{
__INFER_SHAPE_BODY__
}

static graphStatus InferDataTypeFor__OP_NAME_CAMEL__(gert::InferDataTypeContext* context)
{
__INFER_DTYPE_BODY__
}

IMPL_OP_INFERSHAPE(__OP_NAME_CAMEL__)
    .InferShape(InferShapeFor__OP_NAME_CAMEL__)
    .InferDataType(InferDataTypeFor__OP_NAME_CAMEL__);

}  // namespace ge
