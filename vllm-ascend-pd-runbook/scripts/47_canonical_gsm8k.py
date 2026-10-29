#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GSM8K 单一口径重算（canonical scorer）——本次所有 GSM8K 数字都以本脚本为准。

为什么要有这个脚本：
  本次先后出现两个打分器，对**同一份预测**给出不同精度，差异全部来自千分位逗号：
    技能带来的 31_rescore_gsm8k.py 的 ANSWER_RE/NUM_RE 不做逗号归一化，
    "The answer is 70,000" 被抽成 "70" → 判错（系统性低估 1.0~1.67pp）。
  这正是技能自己那句"换个打分器就把结论换掉是最常见的自欺"。

  所以这里**不重新实现**打分逻辑，而是直接 import 46_pair_score_gsm8k.py 里的
  pred_of / gold_of / eq（单一实现，杜绝口径漂移）；额外统计"含千分位逗号的答案"
  条数，把两个口径差异的来源量化出来。

用法:
  python 54_canonical_gsm8k.py <predictions.jsonl> [<predictions.jsonl> ...]
"""
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("s27", os.path.join(HERE, "46_pair_score_gsm8k.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

# 模型写出的带千分位逗号的 "The answer is N"
COMMA_ANSWER = re.compile(r"[Tt]he answer is\s*\$?-?[\d,]*,\d")


def score(path):
    recs = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    n = ok = comma = 0
    null = 0
    for i, r in enumerate(recs):
        g = S.gold_of(str(r.get("gold") or ""))
        if g is None:
            continue
        p_raw = str(r.get("prediction") or "")
        if COMMA_ANSWER.search(p_raw):
            comma += 1
        p = S.pred_of(p_raw)
        if p == "NULL":
            null += 1
        n += 1
        ok += S.eq(p, g)
    return n, ok, comma, null


def main():
    print("GSM8K 单一口径（pred/gold 归一化千分位逗号；实现在 46_pair_score_gsm8k.py）")
    print(f"{'run':<34} {'n':>4} {'acc':>8}  {'含逗号答案':>10} {'抽取NULL':>8}")
    for p in sys.argv[1:]:
        n, ok, comma, null = score(p)
        tag = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(p))))
        print(f"{tag:<34} {n:>4} {100.0 * ok / n:>7.2f}% {comma:>10} {null:>8}")


if __name__ == "__main__":
    main()
