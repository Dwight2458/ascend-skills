#pragma once

#include "tiling/template_argument.h"

// 默认保留 sample 的 1/2 两个 entry：
//   1 -> 常规路径
//   2 -> 需要 SetLocalWorkspace 的路径（例如 ASCEND310P）
// 若设计只保留一个 entry，可删掉另一个，并同步 host SetTilingKey。
ASCENDC_TPL_ARGS_DECL(__OP_NAME_CAMEL__,
    ASCENDC_TPL_UINT_DECL(tKey, ASCENDC_TPL_4_BW, ASCENDC_TPL_UI_LIST, 1, 2));

ASCENDC_TPL_SEL(
    ASCENDC_TPL_ARGS_SEL(ASCENDC_TPL_UINT_SEL(tKey, ASCENDC_TPL_UI_LIST, 1, 2))
);
