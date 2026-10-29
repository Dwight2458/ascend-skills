#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前缀缓存命中率 + 性能测评（PD 或单实例，经 proxy 或直连）。

设计要点（每条都对应一个踩过的坑）：
  * 同时采集 **本地** 与 **external** 两个前缀缓存计数器。
    PD 场景：P(producer) 看本地；D(consumer) 的复用记在 external，只看本地会得到 0 的假象。
  * 打印 **块对齐上限 / 全前缀上限**。hybrid Mamba 的复用受 block 边界约束，
    不知道上限就无法判断"命中率低"是 bug 还是正常。
  * cold / warm 两轮，同 seed。不依赖 /reset_prefix_cache（vLLM 引擎上它是 404）。
  * vllm bench serve 的 `--model` 用**本地权重路径**（加载 tokenizer 用），
    `--served-model-name` 才是发给服务端的模型名 —— 用错会在离线环境静默卡住几十分钟。

用法:
  python 40_prefix_bench.py --tag mr1-p3200 --port 18400 \
      --p-port 18100 --d-port 18200 \
      --tokenizer-path /mnt/weight/Qwen3.6-35B-A3B \
      --num-prompts 32 --prefix-len 3200 --suffix-len 128 --num-prefixes 1 \
      --output-len 32 --max-concurrency 8

单实例：把 --p-port/--d-port 都指向同一个端口即可。
"""
import argparse
import json
import os
import re
import subprocess
import time
import urllib.request

RESULT_DIR = os.environ.get("RESULT_DIR", "./results")


def http_post(url, timeout=120):
    req = urllib.request.Request(url, data=b"", method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(errors="replace")


def get_text(url, timeout=60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode(errors="replace")


def sum_counter(metrics_text, metric_name):
    """同名 metric 的所有 label 序列求和。

    prometheus_client 会给 Counter 追加 `_total`，所以实际暴露的是
    vllm:prefix_cache_queries_total 等；这里兼容带/不带 `_total` 两种写法。
    """
    total = 0.0
    pat = re.compile(
        r"^" + re.escape(metric_name) + r"(?:_total)?(?:\{[^}]*\})?\s+([0-9.eE+-]+)\s*$"
    )
    for line in metrics_text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = pat.match(line.strip())
        if m:
            try:
                total += float(m.group(1))
            except ValueError:
                pass
    return total


def snapshot(ports):
    """ports: {role: port}，采集本地与 external 两套计数器。"""
    snap = {}
    for name, port in ports.items():
        try:
            txt = get_text(f"http://127.0.0.1:{port}/metrics")
            snap[name] = {
                "queries": sum_counter(txt, "vllm:prefix_cache_queries"),
                "hits": sum_counter(txt, "vllm:prefix_cache_hits"),
                "ext_queries": sum_counter(txt, "vllm:external_prefix_cache_queries"),
                "ext_hits": sum_counter(txt, "vllm:external_prefix_cache_hits"),
            }
        except Exception as e:  # noqa: BLE001
            snap[name] = {"error": f"{type(e).__name__}: {e}"}
    return snap


def delta(before, after):
    if "error" in before or "error" in after:
        return None
    dq, dh = after["queries"] - before["queries"], after["hits"] - before["hits"]
    eq, eh = after["ext_queries"] - before["ext_queries"], after["ext_hits"] - before["ext_hits"]
    return {
        "queries": dq, "hits": dh, "hit_rate": (dh / dq) if dq > 0 else None,
        "ext_queries": eq, "ext_hits": eh, "ext_hit_rate": (eh / eq) if eq > 0 else None,
    }


def run_bench(a, round_name, outdir):
    outfile = os.path.join(outdir, f"bench-{a.tag}-{round_name}.json")
    cmd = [
        "vllm", "bench", "serve",
        "--model", a.tokenizer_path,            # ★ 本地路径，不是服务名
        "--served-model-name", a.model,
        "--base-url", f"http://127.0.0.1:{a.port}",
        "--dataset-name", "prefix_repetition",
        "--prefix-repetition-prefix-len", str(a.prefix_len),
        "--prefix-repetition-suffix-len", str(a.suffix_len),
        "--prefix-repetition-num-prefixes", str(a.num_prefixes),
        "--prefix-repetition-output-len", str(a.output_len),
        "--num-prompts", str(a.num_prompts),
        "--request-rate", str(a.request_rate),
        "--max-concurrency", str(a.max_concurrency),
        "--seed", str(a.seed),
        "--percentile-metrics", "ttft,tpot,itl,e2el",
        "--metric-percentiles", "50,95,99",
        "--save-result", "--result-dir", outdir, "--result-filename", outfile,
        "--ignore-eos",
    ]
    print(f"\n>>> [{round_name}] " + " ".join(cmd), flush=True)
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.time() - t0
    print((p.stdout or "")[-2500:], flush=True)
    if p.returncode != 0:
        print("!! bench 失败 stderr tail:\n" + (p.stderr or "")[-2000:], flush=True)
    res = None
    if os.path.exists(outfile):
        try:
            res = json.load(open(outfile))
        except Exception as e:  # noqa: BLE001
            print(f"!! 结果解析失败: {e}", flush=True)
    return {"round": round_name, "returncode": p.returncode, "duration_s": round(dt, 1), "result": res}


def summarize(res):
    r = (res or {}).get("result") or {}
    keys = [
        "mean_ttft_ms", "median_ttft_ms", "p99_ttft_ms",
        "mean_tpot_ms", "median_tpot_ms", "p99_tpot_ms",
        "mean_itl_ms", "median_itl_ms", "p99_itl_ms",
        "mean_e2el_ms", "p99_e2el_ms",
        "request_throughput", "output_throughput", "total_token_throughput",
        "completed", "num_prompts",
    ]
    return {k: r.get(k) for k in keys if k in r}


def ceilings(prefix_len, suffix_len, block_size):
    total = prefix_len + suffix_len
    blk = (prefix_len // block_size) * block_size
    return {
        "per_request_input": total,
        "block_size": block_size,
        "block_aligned_ceiling": blk / total,
        "full_prefix_ceiling": prefix_len / total,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--model", default="qwen3.6", help="服务端模型名(served-model-name)")
    ap.add_argument("--tokenizer-path", required=True, help="本地权重路径（离线必需）")
    ap.add_argument("--port", type=int, required=True, help="请求入口（proxy 或引擎端口）")
    ap.add_argument("--p-port", type=int, help="P(producer) 引擎端口，用于取命中率")
    ap.add_argument("--d-port", type=int, help="D(consumer) 引擎端口")
    ap.add_argument("--num-prompts", type=int, default=32)
    ap.add_argument("--prefix-len", type=int, default=3200)
    ap.add_argument("--suffix-len", type=int, default=128)
    ap.add_argument("--num-prefixes", type=int, default=1)
    ap.add_argument("--output-len", type=int, default=32)
    ap.add_argument("--request-rate", type=float, default=float("inf"))
    ap.add_argument("--max-concurrency", type=int, default=8, help="不要超过 --max-num-seqs")
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument(
        "--block-size", type=int, default=1024,
        help="取服务日志里 'Setting attention block size to N tokens' 的实际值",
    )
    ap.add_argument("--skip-reset", action="store_true", help="默认会尝试 reset（失败无害）")
    a = ap.parse_args()

    outdir = os.path.join(RESULT_DIR, a.tag)
    os.makedirs(outdir, exist_ok=True)

    ports = {}
    if a.p_port:
        ports["prefill"] = a.p_port
    if a.d_port:
        ports["decode"] = a.d_port

    summary = {
        "tag": a.tag,
        "config": {
            "num_prompts": a.num_prompts, "prefix_len": a.prefix_len,
            "suffix_len": a.suffix_len, "num_prefixes": a.num_prefixes,
            "output_len": a.output_len, "request_rate": a.request_rate,
            "max_concurrency": a.max_concurrency, "seed": a.seed,
            "entry_port": a.port, "p_port": a.p_port, "d_port": a.d_port,
        },
        "ceilings": ceilings(a.prefix_len, a.suffix_len, a.block_size),
    }
    c = summary["ceilings"]
    print(f"每条请求输入 {c['per_request_input']} tokens; "
          f"block_size={c['block_size']}; "
          f"块对齐上限={c['block_aligned_ceiling']:.2%}; "
          f"全前缀上限={c['full_prefix_ceiling']:.2%}")

    if not a.skip_reset:
        try:
            http_post(f"http://127.0.0.1:{a.port}/reset_prefix_cache")
            print(">>> 已重置前缀缓存")
        except Exception as e:  # noqa: BLE001
            # vLLM 引擎上该端点是 404（示例 proxy 才有），属正常
            print(f">>> reset_prefix_cache 不可用（正常，忽略）: {e}")
        time.sleep(3)

    rounds = []
    for rname in ("cold", "warm"):
        before = snapshot(ports)
        res = run_bench(a, rname, outdir)
        time.sleep(3)
        after = snapshot(ports)
        rounds.append({
            "round": rname,
            "hit": {k: delta(before[k], after[k]) for k in ports},
            "perf": summarize(res),
            "bench_returncode": res["returncode"],
            "bench_duration_s": res["duration_s"],
        })
        got = {k: (None if not v or v.get("hit_rate") is None else round(v["hit_rate"], 4))
               for k, v in rounds[-1]["hit"].items()}
        ext = {k: (None if not v or v.get("ext_hit_rate") is None else round(v["ext_hit_rate"], 4))
               for k, v in rounds[-1]["hit"].items()}
        print(f">>> [{rname}] 本地命中率={json.dumps(got)}  external={json.dumps(ext)}", flush=True)

    summary["rounds"] = rounds
    out = os.path.join(outdir, "summary.json")
    json.dump(summary, open(out, "w"), indent=2, ensure_ascii=False)
    print(f"\n=== 汇总已写入 {out} ===")
    print("提示：P 看本地命中率；D 看 external 命中率；两者都要与上面打印的上限对照。")


if __name__ == "__main__":
    main()
