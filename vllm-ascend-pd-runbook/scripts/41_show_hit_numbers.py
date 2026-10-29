#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打印命中率原始分子/分母 + 理论上限，避免"只看到一个百分数"就被误导。

为什么需要它：
  - 命中率是 token 级，必须同时给 hits/queries 才能复核；
  - PD 场景 D(consumer) 要看 `external` 计数器，只看本地会得到 0 的假象；
  - hybrid Mamba 的命中率受 block 边界约束，"多少算好"要先算上限。

用法: python 41_show_hit_numbers.py <summary.json> [block_size]
      block_size 不给则用 summary 里记的；再不给默认 1024（以服务日志里的实际值为准）。
"""
import json
import sys

path = sys.argv[1]
d = json.load(open(path))
c = d["config"]
blk = int(sys.argv[2]) if len(sys.argv) > 2 else int(d.get("ceilings", {}).get("block_size", 1024))

total = c["prefix_len"] + c["suffix_len"]
aligned = (c["prefix_len"] // blk) * blk

print(f"file    : {path}")
print(f"config  : prefix_len={c['prefix_len']} suffix_len={c['suffix_len']} "
      f"num_prefixes={c['num_prefixes']} num_prompts={c['num_prompts']} "
      f"concurrency={c['max_concurrency']} output_len={c['output_len']}")
print(f"每条输入: {total} tokens")
print(f"上限    : 块对齐({blk}) {aligned}/{total} = {aligned/total:.2%} ; "
      f"全前缀 {c['prefix_len']}/{total} = {c['prefix_len']/total:.2%}")
print()

def rate_of(h, key_rate, key_hits, key_queries):
    """命中率：优先用记录里的 rate；缺失则由 hits/queries 现算。

    这样既能读新版 40_prefix_bench.py 的 summary，也能读只有分子/分母的旧格式。
    """
    r = h.get(key_rate)
    if r is not None:
        return float(r)
    q = h.get(key_queries) or 0
    return (h.get(key_hits) or 0) / q if q else None


for r in d.get("rounds", []):
    print(f"--- {r['round']}   bench_rc={r.get('bench_returncode')}  {r.get('bench_duration_s')}s")
    for role, h in (r.get("hit") or {}).items():
        if not h:
            print(f"    {role:8s} (无数据)")
            continue
        lr = rate_of(h, "hit_rate", "hits", "queries")
        print(f"    {role:8s}[本地]     queries={h.get('queries', 0):.0f}  "
              f"hits={h.get('hits', 0):.0f}  hit_rate={'n/a' if lr is None else f'{lr:.4f}'}")
        if h.get("ext_queries"):
            er = rate_of(h, "ext_hit_rate", "ext_hits", "ext_queries")
            print(f"    {role:8s}[external] queries={h['ext_queries']:.0f}  "
                  f"hits={h.get('ext_hits', 0):.0f}  "
                  f"hit_rate={'n/a' if er is None else f'{er:.4f}'}")
    p = r.get("perf") or {}
    if p:
        print(f"    perf: 完成 {p.get('completed')}/{c['num_prompts']} | "
              f"TTFT mean={p.get('mean_ttft_ms', 0):.0f}ms p99={p.get('p99_ttft_ms', 0):.0f}ms | "
              f"TPOT mean={p.get('mean_tpot_ms', 0):.2f}ms | "
              f"ITL mean={p.get('mean_itl_ms', 0):.1f}ms median={p.get('median_itl_ms', 0):.1f}ms | "
              f"E2EL mean={p.get('mean_e2el_ms', 0):.0f}ms | out={p.get('output_throughput', 0):.1f} tok/s")
    print()

print("读法提醒：")
print("  * cold 轮的 TTFT 含首轮编译/图捕获开销，不要当稳态值；命中率在 cold 轮非 0 是正常的")
print("    （同一轮内前面的请求会把前缀写进缓存，后面的请求命中）。")
print("  * 若命中率明显低于块对齐上限，再结合 prefix_len 与上限的整除关系判断是 bug 还是粒度问题。")
print("  * 角色与计数器：P(producer/prefill) 看【本地】计数器；D(consumer/decode) 看【external】计数器")
print("    —— KV 经传输拿到的复用记在 external，只看 D 的本地计数器会得到 0 的假象。")
