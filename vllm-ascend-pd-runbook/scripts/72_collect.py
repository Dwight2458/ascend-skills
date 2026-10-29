#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总 pmu 扫描结果，打印可直接贴进文档的表格。

读两类文件（都在 results/sweep 下）：
  * <tag>/<arm>.json      —— 62_run_arm.py 的产出（每 pass 的命中/耗时/精度）
  * <tag>-prep/summary.json —— 21_prefix_bench.py 的产出（prefix_repetition，冷/热两轮 + 性能）

口径说明（PD 下三个计数器各自是什么，别混）：
  * P 的 `local`：生产者侧**真正的**前缀复用 —— 原始 bug 就看这个。
  * D 的 `local`：消费者侧复用自己已持有的块。
  * D 的 `ext`  ：`ext_queries` = 提示中**没被本地命中**的那部分，
                  `ext_hits/ext_queries` ≈ 连接器把 KV 从 P 取回的填充率
                  （PD 下天然接近 100%），**不是复用率**。踩过：把它当复用率写进结论。
"""
import argparse
import glob
import json
import os
import re
import sys


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def tok_per_req(d, role="prefill"):
    """命中 token/请求 = local_hits / reqs_ok。"""
    h = (d or {}).get(role) or {}
    n = h.get("reqs_ok") or 0
    if not n:
        return None
    return h.get("local_hits", 0) / n


def pct(v):
    return "  n/a" if v is None else f"{100.0 * v:6.2f}%"


def collect(root):
    rows = []
    tags = sorted({os.path.basename(os.path.dirname(p))
                   for p in glob.glob(os.path.join(root, "*", "*.json"))})
    def key(t):
        m = re.match(r"pmu(\d+)", t)
        return (0, int(m.group(1))) if m else (1, t)
    for tag in sorted(tags, key=key):
        for f in sorted(glob.glob(os.path.join(root, tag, "*.json"))):
            d = load(f)
            if not d or "passes" not in d:
                continue
            for p in d["passes"]:
                pre, dec = p["hit"].get("prefill", {}), p["hit"].get("decode", {})
                rs = p.get("rescore") or {}
                rows.append({
                    "tag": tag, "arm": d["arm"], "phase": p["phase"],
                    "p_local": pre.get("local_hit_rate"),
                    "p_tpr": tok_per_req(p["hit"], "prefill"),
                    "d_local": dec.get("local_hit_rate"),
                    "d_tpr": tok_per_req(p["hit"], "decode"),
                    "d_ext": dec.get("ext_hit_rate"),
                    "acc": rs.get("acc"), "acc_off": rs.get("acc_official_rule"),
                    "dur": p["duration_s"], "rc": p["returncode"],
                })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="/mnt/share/b00934843/qwen36-apc-pd/results/sweep")
    ap.add_argument("--csv", default="", help="另存为 csv")
    a = ap.parse_args()

    rows = collect(a.root)
    if not rows:
        print(f"（{a.root} 下还没有结果）")
        return

    def num(v, w=10):
        return "  n/a" if v is None else f"{v:{w}.0f}"

    def pp(v):
        return "  n/a" if v is None else f"{v:6.2f}"

    hdr = (f"{'tag':<9}{'arm':<30}{'phase':<6}"
           f"{'P命中%':>8}{'P命中tok/req':>13}{'D本地%':>9}{'D本地tok/req':>13}"
           f"{'D_ext填充%':>11}{'精度%':>8}{'耗时s':>8}")
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        print(f"{r['tag']:<9}{r['arm']:<30}{r['phase']:<6}"
              f"{pct(r['p_local']):>8}"
              f"{num(r['p_tpr']):>13}"
              f"{pct(r['d_local']):>9}"
              f"{num(r['d_tpr']):>13}"
              f"{pct(r['d_ext']):>11}"
              f"{pp(r['acc']):>8}"
              f"{r['dur']:8.0f}")

    if a.csv:
        import csv as _csv
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = _csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\n已写 {a.csv}")


if __name__ == "__main__":
    main()
