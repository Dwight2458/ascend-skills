#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPQA Diamond 重打分（thinking 感知），无需重新推理。

为什么不能直接用 AISBench 的 postprocess：
  * `gpqa_gen_0_shot_str` 用 `first_option_postprocess`：一堆中文/英文"答案是 X"
    模式里的 **第一个** 命中，且是在**整段文本**里找。Qwen3.6 默认输出一大段
    thinking（模板注入了 <think>，所以补全里只有收尾的 </think>），thinking 里
    复述选项/草稿答案极为常见 → 抽到思考过程中的字母。
  * `gpqa_gen_0_shot_cot_chat_prompt` 用 `GPQA_Simple_Eval_postprocess`：
    `re.search(r'(?i)ANSWER\\s*:\\s*([A-D])')` —— 同样是 **第一个** 匹配。

本脚本口径：先切到最后一个 </think> 之后（拿"最终答案段"），再在该段内取
**最后一个** 显式答案（Answer: X / answer is X / (X) 结尾），都没有才退回整段
最后一个孤立字母。同时输出官方口径结果做对照。

用法: python 63_score_gpqa.py <predictions.jsonl>
"""
import json
import re
import sys

THINK_CLOSE_RE = re.compile(r"</think\s*>", re.I)
THINK_RE = re.compile(r"<think\b.*?</think\s*>", re.S | re.I)

# 显式答案：Answer: X / Answer：X / **Answer: X** / answer is X / 答案: X
EXPLICIT = re.compile(
    r"(?:answer|答案)\s*(?:is|:|：|\-|\u2014)?\s*\**\s*\(?\s*([A-D])\s*\)?\s*\**",
    re.I)
# 结尾括号字母 "(C)" / "C)" 这类
PAREN = re.compile(r"\(\s*([A-D])\s*\)")
# 兜底：孤立字母（前后不是字母，避免匹配到单词内的字母）
LOOSE = re.compile(r"(?<![A-Za-z])([A-D])(?![A-Za-z])")


def final_section(text: str) -> str:
    """取最后一个 </think> 之后的文本；没有则去掉整段 thinking。"""
    parts = THINK_CLOSE_RE.split(text)
    if len(parts) > 1:
        return parts[-1]
    return THINK_RE.sub("", text)


def pred_ours(text: str):
    body = final_section(text)
    ms = EXPLICIT.findall(body)
    if ms:
        return ms[-1].upper()
    ms = PAREN.findall(body)
    if ms:
        return ms[-1].upper()
    ms = LOOSE.findall(body)
    return ms[-1].upper() if ms else "NULL"


def pred_aisbench(text: str):
    """复刻 GPQA_Simple_Eval_postprocess：全文第一个 ANSWER: X。"""
    m = re.search(r"(?i)ANSWER\s*:\s*([A-D])", text)
    return m.group(1).upper() if m else "NULL"


def norm_gold(g):
    g = str(g or "").strip()
    if len(g) == 1 and g.upper() in "ABCD":
        return g.upper()
    m = re.search(r"(?i)\b([A-D])\b", g)
    return m.group(1).upper() if m else None


def main():
    path = sys.argv[1]
    recs = [json.loads(line) for line in open(path, encoding="utf-8")]
    n = ok = ok_ai = has_think = null_ours = 0
    bad = []
    for r in recs:
        text = str(r.get("prediction") or "")
        gold = norm_gold(r.get("gold"))
        if gold is None:
            continue
        n += 1
        if "<think" in text.lower():
            has_think += 1
        po, pa = pred_ours(text), pred_aisbench(text)
        null_ours += po == "NULL"
        ok += po == gold
        ok_ai += pa == gold
        if po != gold and len(bad) < 8:
            bad.append((po, gold, final_section(text)[-150:].replace("\n", " ")))
    out = {"n": n, "has_think": has_think, "null_ours": null_ours,
           "acc": round(100.0 * ok / n, 2) if n else None,
           "acc_official_rule": round(100.0 * ok_ai / n, 2) if n else None}
    print(f"样本数                    : {n}")
    print(f"输出含 thinking 的比例     : {has_think}/{n} "
          f"= {(has_think / n if n else 0):.1%}")
    print(f"抽取为 NULL（本脚本）      : {null_ours}")
    print("-" * 60)
    print(f"AISBench 口径精度(复刻)    : {ok_ai}/{n} "
          f"= {(100.0 * ok_ai / n if n else 0):.2f}%")
    print(f"去 thinking 后精度（本脚本）: {ok}/{n} "
          f"= {(100.0 * ok / n if n else 0):.2f}%")
    if bad:
        print("-" * 60)
        print("错误样例 (pred, gold, tail):")
        for b in bad:
            print(f"  pred={b[0]!r} gold={b[1]!r} tail=...{b[2]}")
    print("RESCORE_JSON " + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
