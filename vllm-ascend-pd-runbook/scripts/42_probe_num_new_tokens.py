#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""判别「warm 轮把引擎打死」的触发条件：`num_new_tokens` 是不是被压到 0。

背景（详见 references/pitfalls.md G1）
----------------------------------
整条 prompt 都被前缀缓存命中时，
    num_new_tokens = request.num_tokens - num_computed_tokens   →  0
上游 `vllm/v1/core/sched/scheduler.py` 的 `assert num_new_tokens > 0` 没有这个分支，
于是引擎直接死亡（EngineDeadError）。而"命中变多"正是我们追求的收益，
所以这个崩溃常常是**测评做到一半才冒出来**，且会把要测的那一轮整个挡掉。

判别方式：同一次服务生命周期内的 A/B，**只改一个变量** —— 每条请求留下多少个新 token。
   ① base          原样 N 条            → 全 miss，把 prompt 灌进缓存
   ② base+tail     同样 N 条**各加一段逐条唯一的尾巴** → 留下 ~T 个新 token   ← 测试组
   ③ base          同样 N 条**原样**（已被①完整缓存）  → 0 个新 token          ← 对照组

★ 顺序有意为之：把会崩的 ③ 放最后，否则它会污染后面的结果。
★ 尾巴**逐条唯一**是关键：尾巴相同的话第 1 条会把它缓存住，后面又变成全命中，实验白做。

判读
----
* ②活 ③崩 → 触发条件就是 `num_new_tokens == 0`（"预算穿透"类假设被排除：
  新 token 更多的那组反而活）。
* ②也崩   → 与新 token 数无关，转查 `input_budget - draft_slots`、并发、条数。
* ③没崩   → 本会话未复现，加大压力（条数/并发）再试，不要急着下"不可复现"的结论。

用法（服务已就绪，P/D 端口可写）：
  python 42_probe_num_new_tokens.py --dataset <jsonl> \
      --p-port 18600 --d-port 18700 --num-prompts 100 --tail-tokens 16
  # jsonl 每行 {"prompt"/"question": "..."}，与 60_make_prefix_dataset.py 的产出同构
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request


# ---------------------------------------------------------------- /metrics
def get_text(url, timeout=60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode(errors="replace")


def sum_counter(text, name):
    """同名 metric 的所有 label 序列求和。兼容带/不带 `_total`。"""
    total = 0.0
    pat = re.compile(r"^" + re.escape(name) + r"(?:_total)?(?:\{[^}]*\})?\s+([0-9.eE+-]+)\s*$")
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = pat.match(line.strip())
        if m:
            try:
                total += float(m.group(1))
            except ValueError:
                pass
    return total


def snap(port):
    txt = get_text(f"http://127.0.0.1:{port}/metrics")
    return {
        "queries": sum_counter(txt, "vllm:prefix_cache_queries"),
        "hits": sum_counter(txt, "vllm:prefix_cache_hits"),
        "reqs_ok": sum_counter(txt, "vllm:request_success"),
    }


def alive(port):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10)
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 尾巴
def build_tail(tok, i, n):
    """构造**恰好 n 个 token** 且逐条唯一的尾巴。

    唯一性保证尾巴不可被前一条请求缓存复用；精确长度让"留下的新 token 数"是确定值。
    用 round-trip 校验（encode 长度）避开 BPE 退化边界，找不到就退到"长度接近"。
    """
    for pad_word in (" padding", " pad", " x", " ."):
        pad_ids = tok(pad_word, add_special_tokens=False).input_ids
        if len(pad_ids) != 1:
            continue
        text = f"[{i}]" + pad_word * max(0, n - 2)
        got = tok(text, add_special_tokens=False).input_ids
        if abs(len(got) - n) <= 2:
            return text
    return f"[{i}]" + " padding" * max(0, n - 2)


# ---------------------------------------------------------------- 跑一轮
def run_round(tag, prompts, out_jsonl, args, result_dir):
    os.makedirs(result_dir, exist_ok=True)
    with open(out_jsonl, "w", encoding="utf-8") as f:
        for p in prompts:
            f.write(json.dumps({"prompt": p, "output_tokens": args.output_len},
                               ensure_ascii=False) + "\n")
    outfile = os.path.join(result_dir, f"bench-{tag}.json")
    cmd = [
        "vllm", "bench", "serve",
        "--model", args.tokenizer_path,          # 本地权重路径（离线必需，见 SKILL 阶段 4）
        "--served-model-name", args.model,
        "--base-url", f"http://127.0.0.1:{args.base_url_port}",
        "--dataset-name", "custom",
        "--dataset-path", out_jsonl,
        "--custom-output-len", str(args.output_len),
        "--num-prompts", str(len(prompts)),
        "--max-concurrency", str(args.max_concurrency),
        "--disable-shuffle", "--ignore-eos", "--trust-remote-code",
        "--save-result", "--result-dir", result_dir, "--result-filename", outfile,
    ]
    print(f"\n>>> [{tag}] n={len(prompts)}", flush=True)
    before = snap(args.p_port)
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    wall = round(time.time() - t0, 1)
    time.sleep(3)
    after = snap(args.p_port) if alive(args.p_port) else None

    completed = None
    if os.path.exists(outfile):
        try:
            completed = json.load(open(outfile)).get("result", {}).get("completed")
        except Exception:  # noqa: BLE001
            pass
    if after is None:
        rec = {"tag": tag, "completed": completed, "wall_s": wall, "p_alive": False,
               "returncode": p.returncode}
    else:
        q = after["queries"] - before["queries"]
        h = after["hits"] - before["hits"]
        done = after["reqs_ok"] - before["reqs_ok"] or completed or 1
        rec = {"tag": tag, "completed": completed, "wall_s": wall, "p_alive": True,
               "returncode": p.returncode,
               "queries_per_req": q / done, "hits_per_req": h / done,
               "new_per_req": (q - h) / done}
    print(f"    completed={completed}  alive={rec['p_alive']}  " +
          (f"new/req={rec.get('new_per_req'):.1f}" if rec.get("new_per_req") is not None else ""),
          flush=True)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True, help="jsonl，每行含 prompt/question 字段")
    ap.add_argument("--base-url-port", type=int, default=18800, help="proxy 或服务端口")
    ap.add_argument("--p-port", type=int, default=18600, help="P 的 /metrics 端口")
    ap.add_argument("--model", default="qwen3.6")
    ap.add_argument("--tokenizer-path", default="/mnt/weight/Qwen3.6-35B-A3B")
    ap.add_argument("--num-prompts", type=int, default=100)
    ap.add_argument("--tail-tokens", type=int, default=16)
    ap.add_argument("--output-len", type=int, default=64)
    ap.add_argument("--max-concurrency", type=int, default=8)
    ap.add_argument("--result-dir", default="./results/probe-num-new-tokens")
    a = ap.parse_args()

    rows = []
    with open(a.dataset, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                r = json.loads(line)
                rows.append(r.get("prompt") or r.get("question"))
    rows = rows[: a.num_prompts]
    if not rows:
        raise SystemExit("数据集为空")

    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(a.tokenizer_path, trust_remote_code=True)
    tailed = [p + build_tail(tok, i, a.tail_tokens) for i, p in enumerate(rows)]

    recs = [
        run_round("1-base",     rows,    os.path.join(a.result_dir, "1-base.jsonl"),    a, a.result_dir),
        run_round("2-tail",     tailed,  os.path.join(a.result_dir, "2-tail.jsonl"),    a, a.result_dir),
        run_round("3-same",     rows,    os.path.join(a.result_dir, "3-same.jsonl"),    a, a.result_dir),
    ]

    print("\n" + "=" * 76)
    print(f"{'步骤':<16}{'完成':>8}{'queries/req':>13}{'hits/req':>10}{'≈new/req':>10}{'P 存活':>9}")
    print("-" * 76)
    for r, note in zip(recs, ("全 miss（灌缓存）",
                              f"留 ~{a.tail_tokens} 新 token  ← 测试组",
                              "num_new_tokens=0 ← 对照组")):
        f = lambda v: "n/a" if v is None else f"{v:.1f}"
        print(f"{r['tag']:<16}{str(r.get('completed')):>8}"
              f"{f(r.get('queries_per_req')):>13}{f(r.get('hits_per_req')):>10}"
              f"{f(r.get('new_per_req')):>10}{('✅' if r['p_alive'] else '❌'):>9}   {note}")
    print()
    ok2, ok3 = recs[1]["p_alive"], recs[2]["p_alive"]
    if ok2 and not ok3:
        print("结论：**触发条件就是 `num_new_tokens == 0`**（整条 prompt 全命中）。")
        print("      新 token 更多的测试组反而活 → 「预算穿透」类假设被排除。")
    elif not ok2:
        print("结论：与新 token 数**无关**（测试组也崩）。")
        print("      转查 input_budget - draft_slots、并发、条数；或关 MTP（draft_slots=0）再试。")
    else:
        print("结论：本会话**未复现**崩溃。加大压力（条数/并发）再试，不要下「不可复现」的结论。")
    print(f"\n结果目录: {a.result_dir}")


if __name__ == "__main__":
    main()
