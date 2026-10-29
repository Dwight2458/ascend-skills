#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPQA Diamond 三口径打分（无需重新推理）。

为什么要三口径
------------
对照实验在同一批预测上先后用过两个版本的打分器，报告里的字段含义不同，直接对表会错：
  * `acc16`（旧打分器）: `acc` 含「括号字母 / 孤立字母」兜底
  * `acc16b`（新打分器）: `acc` 只算**显式**答案，兜底另记 `acc_with_fallback`
本脚本一次性给出三档，谁跟谁比一目了然：
  1) explicit   —— 只认 `Answer: X` / `answer is X` / `答案是 X` 的**最后一个**
  2) fallback   —— 显式没有时退到「结尾括号字母」再退到「孤立字母」（= 旧 `acc` / 新 `acc_with_fallback`）
  3) official   —— 复刻 AISBench `GPQA_Simple_Eval_postprocess`：全文**第一个** `ANSWER: X`

思考段处理
--------
Qwen3.6 默认先输出一大段 thinking（模板注入 `<think>`，补全里只有收尾 `</think>`），
thinking 里会复述选项和草稿答案。所以一律**先切到最后一个 `</think>` 之后**再抽取。
若输出没有 thinking 段（如显式关思考），该操作是恒等的。

用法: python 52_score_gpqa_full.py <predictions.jsonl>
     （predictions.jsonl 每行 {"prediction":..., "gold":"A"}）
"""
import json
import re
import sys

THINK_CLOSE_RE = re.compile(r"</think\s*>", re.I)
THINK_RE = re.compile(r"<think\b.*?</think\s*>", re.S | re.I)

EXPLICIT = re.compile(
    r"(?:answer|答案)\s*(?:is|:|：|\-|\u2014)?\s*\**\s*\(?\s*([A-D])\s*\)?\s*\**",
    re.I)
PAREN = re.compile(r"\(\s*([A-D])\s*\)")
LOOSE = re.compile(r"(?<![A-Za-z])([A-D])(?![A-Za-z])")
OFFICIAL = re.compile(r"(?i)ANSWER\s*:\s*([A-D])")


def final_section(text: str) -> str:
    parts = THINK_CLOSE_RE.split(text)
    if len(parts) > 1:
        return parts[-1]
    return THINK_RE.sub("", text)


def norm_gold(g):
    g = str(g or "").strip()
    if len(g) == 1 and g.upper() in "ABCD":
        return g.upper()
    m = re.search(r"(?i)\b([A-D])\b", g)
    return m.group(1).upper() if m else None


def score(path):
    recs = [json.loads(line) for line in open(path, encoding="utf-8")]
    n = ok_ex = ok_fb = ok_of = 0
    null_ex = null_fb = has_think = trunc = 0
    for r in recs:
        text = str(r.get("prediction") or "")
        gold = norm_gold(r.get("gold"))
        if gold is None:
            continue
        n += 1
        if "<think" in text.lower() or "</think" in text.lower():
            has_think += 1
        if str(r.get("finish_reason") or "") == "length":
            trunc += 1
        body = final_section(text)

        ms = EXPLICIT.findall(body)
        p_ex = ms[-1].upper() if ms else "NULL"

        p_fb = p_ex
        if p_fb == "NULL":
            ms = PAREN.findall(body)
            p_fb = ms[-1].upper() if ms else "NULL"
        if p_fb == "NULL":
            ms = LOOSE.findall(body)
            p_fb = ms[-1].upper() if ms else "NULL"

        m = OFFICIAL.search(text)
        p_of = m.group(1).upper() if m else "NULL"

        null_ex += (p_ex == "NULL")
        null_fb += (p_fb == "NULL")
        ok_ex += (p_ex == gold)
        ok_fb += (p_fb == gold)
        ok_of += (p_of == gold)

    def pc(k):
        return f"{k}/{n} = {100.0 * k / n:.2f}%" if n else "n/a"

    print(f"样本数                    : {n}")
    print(f"输出含 thinking 段         : {has_think}/{n}")
    print(f"被 max_tokens 截断         : {trunc}/{n}")
    print("-" * 64)
    print(f"[1] 显式答案口径           : {pc(ok_ex)}   (抽不到显式答案: {null_ex})")
    print(f"[2] 含兜底（旧acc/新acc_with_fallback）: {pc(ok_fb)}   (仍抽不到: {null_fb})")
    print(f"[3] AISBench 官方口径      : {pc(ok_of)}   ← 取全文第一个 ANSWER: X，思考段会污染")
    print("SCORE_JSON " + json.dumps({
        "n": n, "has_think": has_think, "truncated": trunc,
        "null_explicit": null_ex, "null_with_fallback": null_fb,
        "acc_explicit": round(100.0 * ok_ex / n, 2) if n else None,
        "acc_with_fallback": round(100.0 * ok_fb / n, 2) if n else None,
        "acc_official_rule": round(100.0 * ok_of / n, 2) if n else None,
    }, ensure_ascii=False))


if __name__ == "__main__":
    score(sys.argv[1])
