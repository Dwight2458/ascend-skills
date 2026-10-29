#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""让 vLLM-Ascend 的 DeepSeek-V4.1 drafter 导入变为可选（只改构建副本）。

现象：worker 初始化直接
    ModuleNotFoundError: No module named 'vllm.models.deepseek_v4_1'
与用哪个模型无关（被 import 期无条件导入牵连）。

根因：
  vllm_ascend/spec_decode/llm_base_proposer.py 在 import 期无条件
      from vllm_ascend.models.deepseek_v41.dspark import DSparkDeepseekV41ForCausalLM
  其依赖链最终需要 vllm/models/deepseek_v4_1/ 包——该包只存在于 vLLM main，
  release 分支没有。于是只要启动 vLLM worker（model_runner_v1 -> spec_decode ->
  ... -> llm_base_proposer）就崩。

处置：DSparkDeepseekV41ForCausalLM 只作为 _HIDDEN_STATE_DRAFTER_TYPES 元组的一个成员
用于 isinstance 判断，对非 DeepSeek-V4.1 模型无作用，因此把导入改为 try/except 并过滤 None 是安全的。

反例（别这么做）：把 vLLM main 的整个 deepseek_v4_1 包拷到 release 树上。
它还会引用 main 才有的其它内部 API（实测卡在 hc_collapse_triton），越补越多。

用法: python patch_optional_dsv41.py <vllm-ascend 根目录> [更多根目录...]
"""
import os
import sys

OLD_IMPORT = "from vllm_ascend.models.deepseek_v41.dspark import DSparkDeepseekV41ForCausalLM\n"
NEW_IMPORT = (
    "# vLLM release branches have no vllm/models/deepseek_v4_1 package, which this\n"
    "# drafter depends on. It only feeds an isinstance registry below, so it is\n"
    "# optional. Keep the rest of the spec-decode stack importable.\n"
    "try:\n"
    "    from vllm_ascend.models.deepseek_v41.dspark import DSparkDeepseekV41ForCausalLM\n"
    "except ImportError:  # vLLM build without DeepSeek-V4.1 support\n"
    "    DSparkDeepseekV41ForCausalLM = None\n"
)

OLD_TUPLE = """_HIDDEN_STATE_DRAFTER_TYPES: tuple[type, ...] = (
    Eagle3LlamaForCausalLM,
    DFlashQwen3ForCausalLM,
    Qwen3DSparkForCausalLM,
    K3DSparkForCausalLM,
    Eagle3VwnLlamaForCausalLM,
    Eagle3DeepseekV2ForCausalLM,
    DSparkDeepseekV4ForCausalLM,
    DSparkDeepseekV41ForCausalLM,
)
"""

NEW_TUPLE = """_HIDDEN_STATE_DRAFTER_TYPES: tuple[type, ...] = tuple(
    t
    for t in (
        Eagle3LlamaForCausalLM,
        DFlashQwen3ForCausalLM,
        Qwen3DSparkForCausalLM,
        K3DSparkForCausalLM,
        Eagle3VwnLlamaForCausalLM,
        Eagle3DeepseekV2ForCausalLM,
        DSparkDeepseekV4ForCausalLM,
        DSparkDeepseekV41ForCausalLM,
    )
    if t is not None
)
"""

MARK = "DSparkDeepseekV41ForCausalLM = None"


def patch(root):
    target = os.path.join(root, "vllm_ascend", "spec_decode", "llm_base_proposer.py")
    if not os.path.isfile(target):
        return f"SKIP  未找到 {target}"
    src = open(target, encoding="utf-8").read()
    if MARK in src:
        return "SKIP  补丁已存在"
    if OLD_IMPORT not in src or OLD_TUPLE not in src:
        return "FAIL  未找到预期代码片段（上游可能已改动，请人工核对）"
    src = src.replace(OLD_IMPORT, NEW_IMPORT, 1).replace(OLD_TUPLE, NEW_TUPLE, 1)
    open(target, "w", encoding="utf-8").write(src)
    return f"OK    {target}"


def main():
    roots = sys.argv[1:] or ["."]
    rc = 0
    for r in roots:
        msg = patch(r)
        print(msg)
        if msg.startswith("FAIL"):
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
