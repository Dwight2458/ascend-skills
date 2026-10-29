#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑一个实验 arm（一轮或多轮 pass）：采集命中率 + 计时 + 打分 + 落盘记录。

实验纪律（缺一条结论就不可比）：
  * 同一个 arm 的多次 pass 之间 **不重启服务**：pass1=cold、pass2=warm。
    cold 必须是"服务刚重启、缓存为空"，不能靠 /reset_prefix_cache
    （vLLM 引擎上该端点是 404，只有示例 proxy 才有）。
  * 每轮前后各打一次 P/D 计数器快照取差，避免累计值互相污染。
  * 请求顺序 / 前缀 / 长度 / 到达率 / 生成参数全部由数据集文件 + 模型配置固定，
    本脚本不引入任何额外随机性。
  * 失败也要落盘（returncode / stderr tail），否则"这一格没有数"无法解释。

用法（在装了 ais_bench 的容器里跑）:
  python 62_run_arm.py --tag pmu16 --arm gpqa_shared3200 \
      --model-abbr vllm-acc-pmu16 --dataset-abbr GPQA_shared3200 \
      --work-dir /mnt/share/.../aisbench_runs/pmu16/gpqa_shared3200 --passes 2 \
      --p-port 18100 --d-port 18200 --out-root /mnt/share/.../results/sweep \
      --rescore /mnt/share/.../scripts/63_score_gpqa.py
"""
import argparse
import csv
import glob
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from importlib import import_module  # noqa: E402

hitmetrics = import_module("64_hitmetrics")

RESCORE_MARK = "RESCORE_JSON "


def run_once(cmd, cwd, timeout=21600):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return {"returncode": p.returncode, "duration_s": round(time.time() - t0, 1),
            "stdout_tail": (p.stdout or "")[-3000:], "stderr_tail": (p.stderr or "")[-2000:]}


def find_pred_file(work_dir):
    """AISBench 把预测写到 <work_dir>/<ts>/predictions/<model>/<dataset>.jsonl。"""
    pats = [os.path.join(work_dir, "*", "predictions", "*", "*.jsonl"),
            os.path.join(work_dir, "predictions", "*", "*.jsonl")]
    hits = []
    for p in pats:
        hits += glob.glob(p)
    return max(hits, key=os.path.getmtime) if hits else None


def parse_summary(work_dir):
    """从 AISBench summary csv 里抠出 accuracy（官方口径，仅作参考）。"""
    csvs = glob.glob(os.path.join(work_dir, "*", "summary", "summary_*.csv"))
    if not csvs:
        return None, None
    path = max(csvs, key=os.path.getmtime)
    try:
        with open(path, encoding="utf-8") as f:
            rows = list(csv.reader(f))
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"
    for r in rows:
        if "accuracy" in ",".join(r).lower():
            for cell in reversed(r):
                try:
                    return float(cell), path
                except ValueError:
                    continue
    return None, path


def do_rescore(script, pred_file):
    """调用打分脚本；它用 `RESCORE_JSON {...}` 一行返回结构化结果。"""
    r = subprocess.run([sys.executable, script, pred_file],
                       capture_output=True, text=True)
    print((r.stdout or "")[-1500:], flush=True)
    for line in (r.stdout or "").splitlines():
        if line.startswith(RESCORE_MARK):
            try:
                return json.loads(line[len(RESCORE_MARK):])
            except json.JSONDecodeError:
                return None
    return None


def fmt(v):
    return "n/a" if v is None else f"{v:.2%}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True, help="本轮配置名，如 pmu16")
    ap.add_argument("--arm", required=True)
    ap.add_argument("--model-abbr", required=True)
    ap.add_argument("--dataset-abbr", required=True)
    ap.add_argument("--work-dir", required=True, help="ais_bench --work-dir 的父目录")
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--passes", type=int, default=2)
    ap.add_argument("--p-port", type=int, default=18100)
    ap.add_argument("--d-port", type=int, default=18200)
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--n-req", type=int, default=0,
                    help="本 arm 的请求数（= 数据集的 N）。计数器里会混入 AISBench 的"
                         " 1 次连通性预热请求与上一 arm 的尾巴，用已知 N 换算成"
                         "【每请求命中 token】才准")
    ap.add_argument("--config-dir", default="", help="AISBench --config-dir（自有配置根目录）")
    ap.add_argument("--rescore", default="")
    a = ap.parse_args()

    ports = {"prefill": a.p_port, "decode": a.d_port}
    outdir = os.path.join(a.out_root, a.tag)
    os.makedirs(outdir, exist_ok=True)
    rec_path = os.path.join(outdir, f"{a.arm}.json")
    rec = {"tag": a.tag, "arm": a.arm, "model_abbr": a.model_abbr,
           "dataset_abbr": a.dataset_abbr, "passes": []}

    for i in range(1, a.passes + 1):
        wd = os.path.join(a.work_dir, f"pass{i}")
        os.makedirs(wd, exist_ok=True)
        before = hitmetrics.snapshot(ports)
        cmd = ["ais_bench", "--models", a.model_abbr, "--datasets", a.dataset_abbr,
               "--work-dir", wd, "--dump-eval-details"]
        if a.config_dir:
            cmd += ["--config-dir", a.config_dir]
        print(f"\n>>> [{a.tag}/{a.arm} pass{i}] " + " ".join(cmd), flush=True)
        run = run_once(cmd, a.cwd)
        time.sleep(3)
        after = hitmetrics.snapshot(ports)
        acc_ai, sumpath = parse_summary(wd)
        pred = find_pred_file(wd)
        scored = do_rescore(a.rescore, pred) if (pred and a.rescore) else None

        entry = {
            "phase": "cold" if i == 1 else "warm",
            "n_req": a.n_req,
            "hit": {k: hitmetrics.delta(before[k], after[k]) for k in ports},
            "returncode": run["returncode"], "duration_s": run["duration_s"],
            "accuracy_summary": acc_ai, "summary_csv": sumpath,
            "rescore": scored, "pred_file": pred,
            "stdout_tail": run["stdout_tail"], "stderr_tail": run["stderr_tail"],
        }
        # 每请求命中 token：★ 必须除以"本 pass 实际完成的请求数"（reqs_ok 的增量），
        # 不能除以数据集 N —— AISBench 会额外发 1 条连通性预热请求（实测 N=32 时
        # 观察到 33 条）。踩过：除以 N 会把 GPQA 的 3072 误算成 3168，进而得出
        # "命中超过了块边界"的错误结论（实际 101376 = 33 × 3072，正好 3 个整块）。
        # 注意 warm 轮所有请求都命中时该值即"稳态每请求复用长度"；
        # cold 轮是混合（预热那条不命中），这时它只是均值，判读要看 hit_rate 原始值。
        for role, d in entry["hit"].items():
            done = d.get("reqs_ok") or 0
            d["hits_per_req"] = (d.get("local_hits") or 0) / done if done else None
            d["queries_per_req"] = (d.get("local_queries") or 0) / done if done else None
        # 有效性自检：一条请求都没打到引擎，说明数据集/配置有问题（踩过：
        # GSM8KDataset.load 忽略 name，给文件路径会静默读到 0 条，AISBench
        # 依然 rc=0 并输出"全 -"的汇总）。这种 pass 不能算有效结果，
        # 否则会被断点续跑逻辑当成"已完成"，错误数据静默进表。
        seen = sum((d.get("local_queries") or 0) + (d.get("ext_queries") or 0)
                   for d in entry["hit"].values())
        entry["total_queries"] = seen
        if seen <= 0:
            entry["invalid"] = "no requests observed on P/D（数据集加载为空？）"
        rec["passes"].append(entry)
        print(f">>> [{a.tag}/{a.arm} pass{i}] phase={entry['phase']} "
              f"rc={run['returncode']} {run['duration_s']}s "
              f"acc_official={acc_ai} acc_ours={None if not scored else scored.get('acc')}",
              flush=True)
        for role, d in entry["hit"].items():
            tpr = d.get("hits_per_req")
            extra = "" if tpr is None else f" [{tpr:.1f} tok/req]"
            print(f"    {role}: local={d.get('local_hits')}/{d.get('local_queries')}"
                  f"{extra} ({fmt(d.get('local_hit_rate'))})  "
                  f"ext={d.get('ext_hits')}/{d.get('ext_queries')}"
                  f" ({fmt(d.get('ext_hit_rate'))})", flush=True)
        if entry.get("invalid"):
            print(f"!! [{a.tag}/{a.arm} pass{i}] {entry['invalid']}", flush=True)

    bad = [p for p in rec["passes"] if p.get("invalid")]
    if bad:
        # 只写 .invalid.json：保留证据，但让 71/70 的"已完成"判断（看 <arm>.json）失败，
        # 下次跑本 arm 时会重试。
        ipath = os.path.join(outdir, f"{a.arm}.invalid.json")
        with open(ipath, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        print(f"\n!! {len(bad)}/{len(rec['passes'])} 个 pass 无效，写入 {ipath}"
              f"（不写 {os.path.basename(rec_path)}，以便重试）")
        sys.exit(2)

    print(f"\n=== 记录已写入 {rec_path} ===")


if __name__ == "__main__":
    main()
