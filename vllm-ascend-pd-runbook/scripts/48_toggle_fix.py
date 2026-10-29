#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把**已安装包**里的 v2 model_runner 判据在「修复后 / 修复前」之间来回切。

用途：做一次区分力最强的对照 —— 同样 PD + MRv2 + MTP 关 + recompute scheduler，
      只把 PR#17445 的那一行换回 PR#17128 的旧写法，看精度是否塌掉。
      （这就是 runbook 说的「结论要给出反证」。）

  修复后（PR#17445）: if np.any(batch_req_state.num_computed_prefill_tokens_np < batch_req_state.prefill_len_np):
  修复前（PR#17128）: if batch_req_state.has_prefill:

用法:
  python 26_toggle_fix.py --dir <已安装 vllm_ascend 目录> --set pre|post
"""
import argparse
import os
import re
import shutil
import sys

POST = "if np.any(batch_req_state.num_computed_prefill_tokens_np < batch_req_state.prefill_len_np):"
PRE = "if batch_req_state.has_prefill:"

# 旧写法所在的位置：紧跟在 "Get prefill tokens if any" 注释之后的那一行
CTX_BEFORE = """        # Get prefill tokens if any.
        if batch_req_state.has_prefill:"""
CTX_AFTER = """        # Graph dispatch may classify a PD prompt-tail step as decode, but
        # its input still comes from all_token_ids rather than sampled tokens.
        # Keep input preparation tied to the actual prefill progress so the
        # prompt tail and MTP lookahead are populated even on a decode graph.
        if np.any(batch_req_state.num_computed_prefill_tokens_np < batch_req_state.prefill_len_np):"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="已安装 vllm_ascend 包目录")
    ap.add_argument("--set", choices=["pre", "post"], required=True)
    ap.add_argument("--no-backup", action="store_true")
    a = ap.parse_args()

    target = os.path.join(a.dir, "worker", "v2", "model_runner.py")
    if not os.path.isfile(target):
        print(f"!! 未找到 {target}")
        return 2

    if not a.no_backup:
        bak = target + ".prefix-orig"
        if not os.path.exists(bak):
            shutil.copy2(target, bak)
            print(f"  备份 -> {bak}")

    src = open(target, encoding="utf-8").read()

    if a.set == "pre":
        if CTX_BEFORE in src:
            print("  已经是修复前写法，无需改")
        elif CTX_AFTER in src:
            src = src.replace(CTX_AFTER, CTX_BEFORE, 1)
            open(target, "w", encoding="utf-8").write(src)
            print("  已切到【修复前】(has_prefill)")
        else:
            print("!! 两种写法都没找到，人工确认")
            return 3
    else:
        if CTX_AFTER in src:
            print("  已经是修复后写法，无需改")
        elif CTX_BEFORE in src:
            src = src.replace(CTX_BEFORE, CTX_AFTER, 1)
            open(target, "w", encoding="utf-8").write(src)
            print("  已切到【修复后】(num_computed_prefill_tokens_np < prefill_len_np)")
        else:
            print("!! 两种写法都没找到，人工确认")
            return 3

    cur = open(target, encoding="utf-8").read()
    print("  当前判据:",
          "修复后" if POST in cur else ("修复前" if CTX_BEFORE in cur else "未知"))
    print("  has_prefill 出现次数:", len(re.findall(r"has_prefill", cur)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
