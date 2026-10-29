#ifndef __OP_NAME_SNAKE___TILING_H
#define __OP_NAME_SNAKE___TILING_H

// Cube frameworklaunch sample style:
// the raw tiling struct is shared by host and kernel, while this host header
// only declares the tiling entry used by op_def. Do not replace this with
// macro-based tiling registration unless the kernel entry is changed back to TPL style.
#include "../op_kernel/__OP_NAME_SNAKE___tiling.h"

#include "graph/graph.h"
#include "register/op_def_registry.h"

namespace optiling {

ge::graphStatus __OP_NAME_CAMEL__TilingFunc(gert::TilingContext* context);

}  // namespace optiling

#endif  // __OP_NAME_SNAKE___TILING_H
