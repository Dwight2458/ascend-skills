// Attention 模板的 TPL tiling_key 声明
// 起手式：只声明 1 个 entry（tKey=0）；按需扩展多维（dtype / layout / flag 等）
// 扩展示例（多维 UINT）：
//   ASCENDC_TPL_ARGS_DECL(OP_NAME,
//       ASCENDC_TPL_UINT_DECL(dtype,    ASCENDC_TPL_4_BW, ASCENDC_TPL_UI_LIST, 0, 1, 2),
//       ASCENDC_TPL_UINT_DECL(layout,   ASCENDC_TPL_4_BW, ASCENDC_TPL_UI_LIST, 0, 1, 2, 3),
//       ASCENDC_TPL_UINT_DECL(hasDrop,  ASCENDC_TPL_1_BW, ASCENDC_TPL_UI_LIST, 0, 1));  // bool 用 1 bit UINT 即可
//   ASCENDC_TPL_SEL(
//       ASCENDC_TPL_ARGS_SEL(
//           ASCENDC_TPL_UINT_SEL(dtype,   ASCENDC_TPL_UI_LIST, 0, 1, 2),
//           ASCENDC_TPL_UINT_SEL(layout,  ASCENDC_TPL_UI_LIST, 0, 1, 2, 3),
//           ASCENDC_TPL_UINT_SEL(hasDrop, ASCENDC_TPL_UI_LIST, 0, 1)));
//   // entry 总数 = 笛卡儿积；host 编码按声明顺序左移 bit 宽度拼位，或用 GET_TPL_TILING_KEY()
#pragma once
#include "tiling/template_argument.h"

ASCENDC_TPL_ARGS_DECL(OP_NAME,
    ASCENDC_TPL_UINT_DECL(tKey, ASCENDC_TPL_4_BW, ASCENDC_TPL_UI_LIST, 0));

ASCENDC_TPL_SEL(
    ASCENDC_TPL_ARGS_SEL(ASCENDC_TPL_UINT_SEL(tKey, ASCENDC_TPL_UI_LIST, 0))
);
