#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPQA Diamond：MTP 关 vs MTP 开 的**配对**对照 + 截断判别。

为什么必须配对：两次运行题目完全相同（同一份 198 题、temperature=0），逐题配对
比"两个总精度相减"灵敏得多。同时把被 max_tokens 截断的题单独剔出来看 ——
截断题会把"答错"和"没写完"混在一起，整体精度会被截断率稀释（上个任务就是这个坑：
max_tokens=2048 时 106/198 被截断，整体差 −5pp 全来自截断）。

打分口径与 63_score_gpqa.py 一致：先切到最后一个 </think> 之后，再在该段内取
**最后一个**显式答案（Answer: X / answer is X / (X)），都没有才退回孤立字母。

用法:
  python 53_paired_gpqa.py <mtp0.jsonl> <mtp1.jsonl> [--tokenizer <权重目录>] [--max-tokens 4096]
"""
import argparse
import json
import math
import os
import re
import sys

THINK_CLOSE_RE = re.compile(r"</think\s*>", re.I)
THINK_RE = re.compile(r"<think\b.*?</think\s*>", re.S | re.I)
EXPLICIT = re.compile(
    r"(?:answer|答案)\s*(?:is|:|：|\-|\u2014)?\s*\**\s*\(?\s*([A-D])\s*\)?\s*\**", re.I)
PAREN = re.compile(r"\(\s*([A-D])\s*\)")
LOOSE = re.compile(r"(?<![A-Za-z])([A-D])(?![A-Za-z])")


def final_section(text):
    parts = THINK_CLOSE_RE.split(text)
    if len(parts) > 1:
        return parts[-1]
    return THINK_RE.sub("", text)


def pred_of(text):
    body = final_section(text)
    ms = EXPLICIT.findall(body)
    if ms:
        return ms[-1].upper()
    ms = PAREN.findall(body)
    if ms:
        return ms[-1].upper()
    ms = LOOSE.findall(body)
    return ms[-1].upper() if ms else "NULL"


def gold_of(text):
    m = re.search(r"([A-D])", str(text))
    return m.group(1).upper() if m else None


def official_pred(text):
    """复刻 AISBench GPQA_Simple_Eval_postprocess：全文里**第一个** ANSWER: X。"""
    m = re.search(r"(?i)ANSWER\s*:\s*([A-D])", str(text))
    return m.group(1).upper() if m else "NULL"


def binom_p(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n))


def trunc_flags(paths, tokenizer, max_tokens, limit_margin=16):
    """用 tokenizer 数每条预测的 token 数，>= max_tokens - margin 视为被截断。"""
    if not tokenizer or not os.path.isdir(tokenizer):
        return {p: {} for p in paths}
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(tokenizer, trust_remote_code=True)
    out = {}
    for p in paths:
        recs = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
        flags = {}
        for i, r in enumerate(recs):
            ntok = len(tok(str(r.get("prediction") or ""), add_special_tokens=False)["input_ids"])
            flags[r.get("id", i)] = ntok >= (max_tokens - limit_margin)
        out[p] = flags
        print(f"  [{os.path.basename(os.path.dirname(os.path.dirname(p)))}] "
              f"截断 {sum(flags.values())}/{len(flags)}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("p0")          # MTP 关
    ap.add_argument("p1")          # MTP 开
    ap.add_argument("--tokenizer", default="/mnt/weight/Qwen3.6-35B-A3B")
    ap.add_argument("--max-tokens", type=int, default=4096)
    a = ap.parse_args()

    r0 = [json.loads(l) for l in open(a.p0, encoding="utf-8") if l.strip()]
    r1 = [json.loads(l) for l in open(a.p1, encoding="utf-8") if l.strip()]
    print(f"MTP 关 {len(r0)} 题   MTP 开 {len(r1)} 题")

    print("\n--- 截断判别（tokenizer 计数）---")
    tflags = trunc_flags([a.p0, a.p1], a.tokenizer, a.max_tokens)
    f0, f1 = tflags[a.p0], tflags[a.p1]

    m0 = {r.get("id", i): r for i, r in enumerate(r0)}
    m1 = {r.get("id", i): r for i, r in enumerate(r1)}
    common = sorted(set(m0) & set(m1), key=str)
    print(f"可配对题数 {len(common)}")

    stat = {"both": 0, "only0": 0, "only1": 0, "neither": 0}
    off0 = off1 = off_ours0 = off_ours1 = 0
    tri = {"both": 0, "only0": 0, "only1": 0, "neither": 0}
    n_all = n_clean = 0

    for k in common:
        g = gold_of(m0[k].get("gold"))
        if g is None:
            continue
        t0 = str(m0[k].get("prediction") or "")
        t1 = str(m1[k].get("prediction") or "")
        o0 = pred_of(t0) == g
        o1 = pred_of(t1) == g
        off0 += official_pred(t0) == g
        off1 += official_pred(t1) == g
        truncated = f0.get(k, False) or f1.get(k, False)
        n_all += 1
        if o0 and o1:
            stat["both"] += 1
        elif o0:
            stat["only0"] += 1
        elif o1:
            stat["only1"] += 1
        else:
            stat["neither"] += 1
        if not truncated:
            n_clean += 1
            if o0 and o1:
                tri["both"] += 1
            elif o0:
                tri["only0"] += 1
            elif o1:
                tri["only1"] += 1
            else:
                tri["neither"] += 1

    acc0 = 100.0 * (stat["both"] + stat["only0"]) / n_all
    acc1 = 100.0 * (stat["both"] + stat["only1"]) / n_all
    print("\n--- 全部 198 题 ---")
    print(f"  MTP 关（重算口径）: {acc0:.2f}%   ({(stat['both'] + stat['only0'])}/{n_all})")
    print(f"  MTP 开（重算口径）: {acc1:.2f}%   ({(stat['both'] + stat['only1'])}/{n_all})")
    print(f"  官方口径: 关 {100.0 * off0 / n_all:.2f}%   开 {100.0 * off1 / n_all:.2f}%")
    print(f"  配对: 都对 {stat['both']} / 只关对 {stat['only0']} / 只开对 {stat['only1']} / 都错 {stat['neither']}")
    print(f"  McNemar p = {binom_p(stat['only0'], stat['only1']):.4f}")

    if n_clean:
        c0 = 100.0 * (tri["both"] + tri["only0"]) / n_clean
        c1 = 100.0 * (tri["both"] + tri["only1"]) / n_clean
        print(f"\n--- 仅未截断的 {n_clean} 题（区分力更强）---")
        print(f"  MTP 关: {c0:.2f}%   MTP 开: {c1:.2f}%")
        print(f"  配对: 都对 {tri['both']} / 只关对 {tri['only0']} / 只开对 {tri['only1']} / 都错 {tri['neither']}")
        print(f"  McNemar p = {binom_p(tri['only0'], tri['only1']):.4f}")

    print("\n结论读法：p 大 = 两者无差异（即开/关 MTP 精度一致）；"
          "两侧都远高于随机(25%) 说明服务健康。")


if __name__ == "__main__":
    main()
