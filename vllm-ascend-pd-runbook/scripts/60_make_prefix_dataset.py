#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把"共享前缀 / 每请求唯一前缀 / 无前缀"注入 AISBench 数据集（GSM8K、GPQA Diamond）。

为什么需要它
-----------
1. 前缀缓存只在 **从 prompt 位置 0 起逐 token 相同** 时复用。AISBench 模板头部是
   常量，把前缀拼在 `question` 字段最前面即可命中（模板头 + 前缀 = 稳定共享段）。
2. 各 arm 必须 **每条请求 token 长度相同**，否则 TTFT/吞吐/命中率都不可比。
   本脚本用同一段语料流、同一个 token 数 T 构造 shared / unique 两种前缀。
3. unique（低命中对照）不是"加个序号"：每条请求取语料的不同随机切片，内容本身
   不同 → 位置 0 就分叉 → 任何位置都无法复用，是真正的低命 floor，而不是"少命中一点"。
4. GPQA 的 csv 必须 **整行原样保留**：`GPQADataset.load` 用行号 cnt 决定选项洗牌
   （shuffle_patterns[cnt % 4]），改行序/行数会让 gold 与选项错位；且它按 row[7]
   取题干、row[8..11] 取选项，所以只能改 row[7]，其余字段一个字都不能动。

产出
----
`<out>.jsonl|csv` + `<out>.meta.json`：meta 里记录了每条请求前缀的 sha1/offset/token
数，以及原始数据集的行序指纹，用来自证"同前缀、同顺序、同长度"。

用法
----
python 60_make_prefix_dataset.py --mode gpqa --arm shared --prefix-tokens 3200 \
    --src gpqa_diamond.csv --out datasets/gpqa/gpqa_diamond_shared3200.csv \
    --tokenizer /mnt/weight/Qwen3.6-35B-A3B --corpus datasets/corpus.txt
"""
import argparse
import csv
import hashlib
import json
import os
import random
import sys


def sha1_text(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def load_corpus_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def exact_slice(tok, stream, off, T, max_try=80):
    """从 stream[off:] 取 T 个 token，decode→re-encode 必须仍为 T 个才接受。

    为什么要 round-trip 校验：BPE decode/encode 对极少数 token 边界不是恒等的
    （字节级 BPE 的半个 UTF-8 字符、特殊片段）。不校验就会出现"名义 3200、
    实际 3199"的请求，各 arm 长度就会参差，实验不可比。
    返回 (text, ids, off)；找不到就抛错（宁可失败也不要静默降级）。
    """
    n = len(stream)
    for k in range(max_try):
        o = (off + k) % max(1, n - T)
        ids = stream[o:o + T]
        if len(ids) < T:
            ids = ids + stream[:T - len(ids)]
        text = tok.decode(ids)
        back = tok(text, add_special_tokens=False).input_ids
        if len(back) == T:
            return text, back, o
    raise RuntimeError(
        f"在 offset={off} 起 {max_try} 个位置内找不到 decode/encode 恒等的 {T} token 切片；"
        "请换更长的语料或换 T（避免选到 tokenizer 的退化边界）")


def build_prefixes(tok, stream, T, n, arm, seed, base_off=0):
    """返回 [(text, sha, off)] * n。

    shared : 全部请求同一段（位置 0 逐 token 相同 → 可复用）
    unique : 每条请求一段不同随机切片（位置 0 即不同 → 不可复用）
    none   : 返回 [("", ..., -1)] * n

    base_off 让不同数据集的 shared 前缀取语料的不同区段。虽然各 arm 的模板头不同、
    从位置 0 起 hash 链就分叉（跨 arm 本来也复用不了），但用不同区段可以把这个
    隐患彻底消掉，review 时不需要再推理一遍。
    """
    if arm == "none":
        return [("", "", -1)] * n
    if arm == "shared":
        text, _ids, off = exact_slice(tok, stream, base_off, T)
        sha = sha1_text(text)
        return [(text, sha, off)] * n
    if arm == "unique":
        rng = random.Random(seed)
        span = max(1, len(stream) - T)
        out, seen = [], set()
        for i in range(n):
            ok = False
            for _ in range(200):
                off = rng.randrange(span)
                text, _ids, o = exact_slice(tok, stream, off, T)
                sha = sha1_text(text)
                if sha not in seen:
                    seen.add(sha)
                    out.append((text, sha, o))
                    ok = True
                    break
            if not ok:
                raise RuntimeError(f"第 {i} 条找不到互不相同的前缀切片，请加长语料")
        return out
    raise ValueError(arm)


def inject_gsm8k(src, dst, prefixes, T):
    """GSM8K jsonl：question = 前缀 + 空行 + 原 question；answer 不动。"""
    rows = []
    with open(src, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    if len(rows) < len(prefixes):
        raise SystemExit(f"数据集只有 {len(rows)} 行，需要 {len(prefixes)} 行")
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        for i, r in enumerate(rows):
            pre = prefixes[i][0]
            q = (pre + "\n\n" + r["question"]) if pre else r["question"]
            f.write(json.dumps({"question": q, "answer": r["answer"]},
                               ensure_ascii=False) + "\n")
    return rows


def inject_gpqa(src, dst, prefixes, T):
    """GPQA csv：只改 row[7]（题干），其余字段/行序原样保留。"""
    with open(src, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    header, data = rows[0], rows[1:]
    data = [r for r in data if len(r) > 11]
    if len(data) < len(prefixes):
        raise SystemExit(f"GPQA 只有 {len(data)} 行，需要 {len(prefixes)} 行")
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    with open(dst, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for i, r in enumerate(data):
            pre = prefixes[i][0]
            r = list(r)
            r[7] = (pre + "\n\n" + r[7]) if pre else r[7]
            w.writerow(r)
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["gpqa", "gsm8k"])
    ap.add_argument("--arm", required=True, choices=["shared", "unique", "none"])
    ap.add_argument("--src", required=True, help="原始数据集（gpqa csv / gsm8k jsonl）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--prefix-tokens", type=int, default=3200)
    ap.add_argument("--limit", type=int, default=0, help="只取前 N 条（0=全部）")
    ap.add_argument("--tokenizer", required=True)
    ap.add_argument("--corpus", required=True, help="语料纯文本，用于切前缀")
    ap.add_argument("--seed", type=int, default=20260923)
    ap.add_argument("--base-offset", type=int, default=0,
                    help="shared 前缀在语料里的起始 offset，用于让不同数据集取不同区段")
    a = ap.parse_args()

    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(a.tokenizer, trust_remote_code=True)

    # 先数出样本数：前缀条数必须与注入行数一致。
    # GPQA 的 csv 表头字段数也 >11，必须从 rows[1:] 起数，否则会多算 1 条
    # （踩过：报 "GPQA 只有 198 行，需要 199 行"）。
    if a.mode == "gsm8k":
        with open(a.src, encoding="utf-8") as f:
            n = sum(1 for line in f if line.strip())
    else:
        with open(a.src, encoding="utf-8", newline="") as f:
            rows_all = list(csv.reader(f))
        n = sum(1 for r in rows_all[1:] if len(r) > 11)
    total = n
    if a.limit:
        n = min(n, a.limit)

    stream = tok(load_corpus_text(a.corpus), add_special_tokens=False).input_ids
    if a.arm != "none" and len(stream) < a.prefix_tokens * 2:
        raise SystemExit(f"语料只有 {len(stream)} token，不足以切 {a.prefix_tokens} token 前缀")

    prefixes = build_prefixes(tok, stream, a.prefix_tokens, n, a.arm, a.seed,
                              a.base_offset)
    if a.limit:
        # 注入前 N 行：先截断数据集再注入，保证行序与全量一致
        if a.mode == "gsm8k":
            with open(a.src, encoding="utf-8") as f:
                head = [ln for ln in f if ln.strip()][:n]
            tmp = a.src + f".head{n}.jsonl"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(head)
            rows = inject_gsm8k(tmp, a.out, prefixes, a.prefix_tokens)
        else:
            with open(a.src, encoding="utf-8", newline="") as f:
                allr = list(csv.reader(f))
            tmp = a.src + f".head{n}.csv"
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(allr[0])
                w.writerows([r for r in allr[1:] if len(r) > 11][:n])
            rows = inject_gpqa(tmp, a.out, prefixes, a.prefix_tokens)
    elif a.mode == "gsm8k":
        rows = inject_gsm8k(a.src, a.out, prefixes, a.prefix_tokens)
    else:
        rows = inject_gpqa(a.src, a.out, prefixes, a.prefix_tokens)

    meta = {
        "mode": a.mode, "arm": a.arm, "prefix_tokens": a.prefix_tokens,
        "n_requests": len(rows), "n_dataset_total": total,
        "seed": a.seed, "src": os.path.abspath(a.src), "corpus": os.path.abspath(a.corpus),
        "corpus_tokens": len(stream),
        "src_order_sha1": sha1_text(json.dumps(
            [r["question"] if a.mode == "gsm8k" else r[7] for r in rows],
            ensure_ascii=False)),
        "prefixes": [{"i": i, "sha1": s, "off": o, "ntok": a.prefix_tokens if s else 0}
                     for i, (_t, s, o) in enumerate(prefixes)],
    }
    with open(a.out + ".meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    uniq = len({s for _t, s, _o in prefixes if s})
    print(f"[OK] {a.mode}/{a.arm} -> {a.out}")
    print(f"     请求数={len(rows)}  前缀 token={a.prefix_tokens}  不同前缀数={uniq}  "
          f"语料={len(stream)} token")
    print(f"     meta: {a.out}.meta.json  (src_order_sha1={meta['src_order_sha1']})")


if __name__ == "__main__":
    main()
