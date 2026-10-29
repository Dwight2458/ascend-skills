#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPQA Diamond **配对**对照：本次（含 #16449）vs 对照实验（不含）。

为什么要做配对而不是比两个百分比
------------------------------
两边跑的是**同一批 198 道题**（选项洗牌规则逐字复刻 `GPQADataset.load`）。对同一批题，
独立样本的 σ 估计（≈3.5pp）**过于保守**：题有难易，两个跑法在难题上一起错、易题上一起对，
方差大部分是共有的。配对只看「一边对另一边错」的**不一致对**，灵敏度高得多。
判据用 McNemar 精确检验：b=只本次对、c=只对照对，原假设下 b ~ Binomial(b+c, 0.5)。

★ 两个必须踩过的坑（都写进本脚本的自检）
------------------------------------
1. **配对键不是行号**。AISBench 的预测按**完成顺序**写盘，输入顺序会被打乱
   （实测第一条的 `id` 是 6）。必须用记录里的 `id` 字段配对。
   用行号配对会得到「gold 不一致 158/198」——那不是洗牌没对齐，是没对齐配对键。
2. **两边要各比各的 gold**。若拿一边的 gold 去判另一边的预测，且两边 gold 不同步，
   会得出完全错误的准确率（实测假到 13%）。

所以本脚本**先自检 gold 一致性**（配对键对了才应该 ≥99% 一致），再只在 gold 一致的行上做 McNemar。

口径（必须逐字一致才可比）：
    explicit        只认显式 `Answer: X` 的**最后一个**
    with_fallback   显式没有时退「结尾括号字母 / 孤立字母」
    official        复刻 AISBench：全文**第一个** `ANSWER: X`

用法:
  python 54_paired_compare.py --ours .../gpqa_predictions.jsonl \
      --before <对照实验的 AISBench predictions.jsonl>
"""
import argparse
import json
import math
import re
import sys

THINK_CLOSE_RE = re.compile(r"</think\s*>", re.I)
THINK_RE = re.compile(r"<think\b.*?</think\s*>", re.S | re.I)
EXPLICIT = re.compile(
    r"(?:answer|答案)\s*(?:is|:|：|\-|\u2014)?\s*\**\s*\(?\s*([A-D])\s*\)?\s*\**", re.I)
PAREN = re.compile(r"\(\s*([A-D])\s*\)")
LOOSE = re.compile(r"(?<![A-Za-z])([A-D])(?![A-Za-z])")
OFFICIAL = re.compile(r"(?i)ANSWER\s*:\s*([A-D])")


def final_section(text: str) -> str:
    parts = THINK_CLOSE_RE.split(text)
    return parts[-1] if len(parts) > 1 else THINK_RE.sub("", text)


def norm_gold(g):
    """gold 可能是字母，也可能是选项正文（此时抽字母只是**猜测**，会给出噪声）。

    这里如实区分：返回 (letter_or_None, raw)。raw 用于自检 gold 是否被 mangle。
    """
    raw = str(g or "").strip()
    if len(raw) == 1 and raw.upper() in "ABCD":
        return raw.upper(), raw
    m = re.match(r"^\s*\(?([A-D])\)?\s*[.):：]?\s*$", raw, re.I)
    if m:
        return m.group(1).upper(), raw
    m = re.search(r"(?i)\b([A-D])\b", raw)      # 兜底：正文里抽字母（噪声来源）
    return (m.group(1).upper() if m else None), raw


def preds(text: str):
    body = final_section(text)
    ms = EXPLICIT.findall(body)
    p_ex = ms[-1].upper() if ms else None
    p_fb = p_ex
    if p_fb is None:
        ms = PAREN.findall(body)
        p_fb = ms[-1].upper() if ms else None
    if p_fb is None:
        ms = LOOSE.findall(body)
        p_fb = ms[-1].upper() if ms else None
    m = OFFICIAL.search(text)
    return {"explicit": p_ex, "with_fallback": p_fb,
            "official": (m.group(1).upper() if m else None)}


def load(path, key_field):
    out = {}
    for idx, line in enumerate(open(path, encoding="utf-8")):
        r = json.loads(line)
        g, raw_g = norm_gold(r.get("gold"))
        key = r.get(key_field)
        key = idx if key is None else int(key)
        out[key] = {
            "gold": g, "raw_gold": raw_g,
            "p": preds(str(r.get("prediction") or "")),
            "trunc": str(r.get("finish_reason") or "") == "length",
        }
    return out


def binom_cdf(k, n):
    return sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)


def mcnemar_exact(b, c, total):
    """b=只本次对, c=只对照对, total=配对样本数 N。

    McNemar 精确检验：原假设下 b ~ Binomial(b+c, 0.5)。
    配对差值 d = (b-c)/N 的方差 = (b+c)/N^2（只有不一致对贡献方差），
    所以 se = sqrt(b+c)/N —— ★ 分母是**样本数 N**，不是不一致对数 b+c。
    （写成 sqrt(b+c)/(b+c) 会得到 1/sqrt(b+c)，把 SE 夸大到 9 倍。）
    """
    n = b + c
    if n == 0:
        return 1.0, 0.0
    lo, hi = min(b, c), max(b, c)
    p = min(1.0, 2 * min(binom_cdf(lo, n), 1 - binom_cdf(hi - 1, n)))
    se = math.sqrt(n) / total if total else 0.0
    return p, se


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ours", required=True)
    ap.add_argument("--before", required=True)
    ap.add_argument("--ours-key", default="i")
    ap.add_argument("--before-key", default="id")
    a = ap.parse_args()

    print(f"本次(含#16449) : {a.ours}   [键={a.ours_key}]")
    print(f"对照(不含)     : {a.before}   [键={a.before_key}]")

    ours = load(a.ours, a.ours_key)
    before = load(a.before, a.before_key)
    keys = sorted(set(ours) & set(before))
    print(f"两边都有的键   : {len(keys)}   (本次 {len(ours)} 条 / 对照 {len(before)} 条)")
    if not keys:
        sys.exit("!! 无可配对样本：配对键不对（AISBench 用 id，别用行号）")

    agree = [k for k in keys if ours[k]["gold"] == before[k]["gold"]]
    dis = [k for k in keys if ours[k]["gold"] != before[k]["gold"]]
    print(f"gold 一致      : {len(agree)}/{len(keys)}"
          + ("  ← 配对键正确" if len(dis) <= 2 else "  ← !! 配对键仍不对，下面的数字不可信"))
    if dis[:3]:
        print("   不一致样例 (键, 本次gold/raw, 对照gold/raw):",
              [(k, ours[k]["gold"], ours[k]["raw_gold"][:24],
                before[k]["gold"], before[k]["raw_gold"][:24]) for k in dis[:3]])
    print(f"gold 原始值样例: 本次 {[ours[k]['raw_gold'] for k in keys[:5]]}")
    print(f"                对照 {[before[k]['raw_gold'] for k in keys[:5]]}")
    print()

    rows = {}
    hdr = (f"{'口径':<16}{'本次':>9}{'对照':>9}{'差(pp)':>9}{'±(pp)':>8}"
           f"{'双对':>6}{'双错':>6}{'只本次对':>9}{'只对照对':>9}{'McNemar p':>11}{'判定':>16}")
    print(hdr)
    print("-" * len(hdr))
    for key in ("explicit", "with_fallback", "official"):
        ok_o = ok_b = both = neither = only_o = only_b = 0
        for k in agree:                       # ★ 只在 gold 一致的行上配对
            g = ours[k]["gold"]
            o = ours[k]["p"][key] == g
            bb = before[k]["p"][key] == g
            ok_o += o
            ok_b += bb
            both += (o and bb)
            neither += (not o and not bb)
            only_o += (o and not bb)
            only_b += (bb and not o)
        n = len(agree)
        if not n:
            continue
        po, pb = 100.0 * ok_o / n, 100.0 * ok_b / n
        p, se = mcnemar_exact(only_o, only_b, n)
        d = po - pb
        verdict = ("无显著差异 (p>=0.05)" if p >= 0.05 else
                   ("本次显著更好" if ok_o > ok_b else "本次显著更差"))
        print(f"{key:<16}{po:>8.2f}%{pb:>8.2f}%{d:>+8.2f}{100*se:>+8.2f}"
              f"{both:>6}{neither:>6}{only_o:>9}{only_b:>9}{p:>11.3f}{verdict:>16}")
        rows[key] = {"ours": round(po, 2), "before": round(pb, 2),
                     "diff_pp": round(d, 2), "se_pp": round(100 * se, 2),
                     "both_ok": both, "both_bad": neither,
                     "only_ours": only_o, "only_before": only_b,
                     "mcnemar_p": round(p, 4)}

    print()
    tr_o = sum(1 for k in agree if ours[k]["trunc"])
    tr_b = sum(1 for k in agree if before[k]["trunc"])
    print(f"被 max_tokens 截断: 本次 {tr_o}/{len(agree)}  对照 {tr_b}/{len(agree)}"
          "   ← 对照的 AISBench 记录里没有 finish_reason 字段，其 0 不代表没截断")

    # ---- 判别分析：差异是「截断」造成的，还是「推理能力退化」？----
    # 本次记录了 finish_reason，可以把同一批题按是否被 max_tokens 截断拆开再配对。
    # 若**未截断**子集上两边打平、差异全在**被截断**子集 → 是输出预算问题，不是退化。
    print()
    print("=== 按「本次是否被 max_tokens 截断」拆分（判别截断假设）===")
    h2 = (f"{'子集':<10}{'口径':<16}{'本次':>9}{'对照':>9}{'差(pp)':>9}"
          f"{'只本次对':>9}{'只对照对':>9}{'McNemar p':>11}")
    print(h2)
    print("-" * len(h2))
    split_rows = {}
    for sname, sel in (("未截断", lambda k: not ours[k]["trunc"]),
                       ("被截断", lambda k: ours[k]["trunc"])):
        sub = [k for k in agree if sel(k)]
        if not sub:
            continue
        split_rows[sname] = {"n": len(sub)}
        for key in ("explicit", "with_fallback", "official"):
            ok_o = ok_b = only_o = only_b = 0
            for k in sub:
                g = ours[k]["gold"]
                o = ours[k]["p"][key] == g
                bb = before[k]["p"][key] == g
                ok_o += o
                ok_b += bb
                only_o += (o and not bb)
                only_b += (bb and not o)
            n = len(sub)
            po, pb = 100.0 * ok_o / n, 100.0 * ok_b / n
            p, _ = mcnemar_exact(only_o, only_b, n)
            print(f"{sname:<10}{key:<16}{po:>8.2f}%{pb:>8.2f}%{po-pb:>+8.2f}"
                  f"{only_o:>9}{only_b:>9}{p:>11.3f}")
            split_rows[sname][key] = {"ours": round(po, 2), "before": round(pb, 2),
                                      "diff_pp": round(po - pb, 2),
                                      "only_ours": only_o, "only_before": only_b,
                                      "mcnemar_p": round(p, 4)}
    print("PAIR_JSON " + json.dumps({
        "n_paired": len(agree), "gold_mismatch": len(dis), "rows": rows,
        "split_by_truncation": split_rows,
        "truncated_ours": tr_o, "truncated_before_recorded": tr_b,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
