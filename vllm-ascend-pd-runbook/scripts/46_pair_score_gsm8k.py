#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GSM8K 两次运行（修复前 / 修复后）的**配对**对照。

为什么必须配对：两次运行的题目完全相同（同一份 300 条数据集、temperature=0），
所以逐题配对比较比"两个总精度相减"灵敏得多，也不会被题目难度差异污染。

两个口径：
  ① 精度：McNemar 精确检验（只看两边不一致的题）
  ② 行为异常率：输出里出现 <think> 的比例（修复后为 0；修复前为非 0）
     —— 4-shot CoT 模板要求直接给 "The answer is N"，模型自己跑回思考模式
        说明它看到的上下文被扰动过。这是比精度更灵敏的判据。

用法:
  python 27_paired_gsm8k.py <修复前 predictions.jsonl> <修复后 predictions.jsonl>
"""
import json
import math
import re
import sys

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
ANSWER_RE = re.compile(r"[Tt]he answer is\s*\$?(-?[\d,]+(?:\.\d+)?)")
THINK_CLOSE_RE = re.compile(r"</think[^>]*>", re.IGNORECASE)
THINK_RE = re.compile(r"<think[^>]*>", re.IGNORECASE)


def final_section(text):
    parts = THINK_CLOSE_RE.split(text)
    if len(parts) > 1:
        return parts[-1]
    return THINK_RE.sub("", text)


def gold_of(text):
    if "####" not in text:
        return None
    return text.split("####")[-1].replace(",", "").strip()


def pred_of(text):
    body = final_section(text)
    ms = ANSWER_RE.findall(body)
    if ms:
        return ms[-1].replace(",", "").strip()
    nums = NUM_RE.findall(body)
    return nums[-1].replace(",", "") if nums else "NULL"


def eq(p, g):
    try:
        return p == g or abs(float(p) - float(g)) < 1e-6
    except (ValueError, TypeError):
        return False


def binom_p(b, c):
    """McNemar 精确检验（双尾，二项分布 p=0.5）。"""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def load(path):
    recs = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line:
            recs.append(json.loads(line))
    return recs


def main():
    pre = load(sys.argv[1])
    post = load(sys.argv[2])
    print(f"修复前样本数 {len(pre)}   修复后样本数 {len(post)}")

    # 配对键：优先 id，退化为顺序
    def key(r, i):
        return r.get("id", i)

    premap = {key(r, i): r for i, r in enumerate(pre)}
    postmap = {key(r, i): r for i, r in enumerate(post)}
    common = sorted(set(premap) & set(postmap), key=str)
    print(f"可配对题目数 {len(common)}")

    both_ok = pre_ok_post_bad = pre_bad_post_ok = both_bad = 0
    think_pre = think_post = 0
    flip_examples = []
    for k in common:
        rp, rq = premap[k], postmap[k]
        tp = str(rp.get("prediction") or "")
        tq = str(rq.get("prediction") or "")
        g = gold_of(str(rp.get("gold") or ""))
        if g is None:
            continue
        op = eq(pred_of(tp), g)
        oq = eq(pred_of(tq), g)
        hp = "<think" in tp.lower()
        hq = "<think" in tq.lower()
        think_pre += hp
        think_post += hq
        if op and oq:
            both_ok += 1
        elif op and not oq:
            pre_ok_post_bad += 1
            if len(flip_examples) < 5:
                flip_examples.append(("修复前对/修复后错", rp.get("id"), g, tp[-140:], tq[-140:]))
        elif not op and oq:
            pre_bad_post_ok += 1
        else:
            both_bad += 1

    n = len(common)
    acc_pre = 100.0 * (both_ok + pre_ok_post_bad) / n
    acc_post = 100.0 * (both_ok + pre_bad_post_ok) / n
    print()
    print(f"  配对精度（修复前）: {acc_pre:.2f}%   ({both_ok + pre_ok_post_bad}/{n})")
    print(f"  配对精度（修复后）: {acc_post:.2f}%   ({both_ok + pre_bad_post_ok}/{n})")
    print(f"  差异              : {acc_post - acc_pre:+.2f} pp")
    print()
    print("  --- 精度 McNemar 精确检验 ---")
    print(f"    修复前对/修复后错 : {pre_ok_post_bad}")
    print(f"    修复前错/修复后对 : {pre_bad_post_ok}")
    print(f"    都对 {both_ok}   都错 {both_bad}")
    print(f"    p = {binom_p(pre_ok_post_bad, pre_bad_post_ok):.4f}")
    print()
    print("  --- ★ 行为异常：输出含 <think> 的比例（更灵敏的判据）---")
    print(f"    修复前 {think_pre}/{n} = {100.0 * think_pre / n:.2f}%")
    print(f"    修复后 {think_post}/{n} = {100.0 * think_post / n:.2f}%")
    p_think = binom_p(think_pre, think_post) if think_post <= think_pre else binom_p(think_post, think_pre)
    print(f"    p = {p_think:.6f}")
    if flip_examples:
        print()
        print("  --- 修复前对/修复后错的样例（噪声下限参考）---")
        for lab, rid, g, a, b in flip_examples:
            print(f"    id={rid} gold={g}")
            print(f"      前: ...{a}")
            print(f"      后: ...{b}")


if __name__ == "__main__":
    main()
