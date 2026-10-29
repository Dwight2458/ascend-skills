#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""前缀缓存命中率采集（本地 + external 两套计数器）。

PD 部署下的读法（踩过的坑，别只看一个）：
  * **P(producer)** 的复用记在本地计数器 `vllm:prefix_cache_{queries,hits}_total`；
  * **D(consumer)** 的复用记在 `vllm:external_prefix_cache_{queries,hits}_total`，
    D 的本地计数器接近 0 —— 只看它会得出"命中率为 0"的假象（本次就踩过）。

按"快照 → 跑负载 → 再快照 → 取差"的方式测，避免累计值被历史请求污染。
"""
import re
import urllib.request

_CACHE = {}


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
        r"^" + re.escape(metric_name) + r"(?:_total)?(?:\{[^}]*\})?\s+([0-9.eE+-]+)\s*$")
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


def snapshot(ports, timeout=30):
    """ports: {role: port}；返回 {role: {...计数器...}}。"""
    snap = {}
    for name, port in ports.items():
        try:
            txt = get_text(f"http://127.0.0.1:{port}/metrics", timeout=timeout)
            snap[name] = {
                "local_queries": sum_counter(txt, "vllm:prefix_cache_queries"),
                "local_hits": sum_counter(txt, "vllm:prefix_cache_hits"),
                "ext_queries": sum_counter(txt, "vllm:external_prefix_cache_queries"),
                "ext_hits": sum_counter(txt, "vllm:external_prefix_cache_hits"),
                "reqs_ok": sum_counter(txt, "vllm:request_success"),
            }
        except Exception as e:  # noqa: BLE001
            snap[name] = {"error": f"{type(e).__name__}: {e}"}
    return snap


def delta(before, after):
    if "error" in before or "error" in after:
        return {"error": before.get("error") or after.get("error")}
    out = {}
    for k in ("local", "ext"):
        q = after[f"{k}_queries"] - before[f"{k}_queries"]
        h = after[f"{k}_hits"] - before[f"{k}_hits"]
        out[f"{k}_queries"] = q
        out[f"{k}_hits"] = h
        out[f"{k}_hit_rate"] = (h / q) if q > 0 else None
    out["reqs_ok"] = after.get("reqs_ok", 0) - before.get("reqs_ok", 0)
    return out


def main():
    import argparse
    import json
    ap = argparse.ArgumentParser(description="打印 P/D 的前缀缓存计数器快照（JSON）")
    ap.add_argument("--port", type=int, action="append", default=[],
                    help="可重复：一次一个端口，第 1 个视作 P，第 2 个视作 D")
    a = ap.parse_args()
    ports = {}
    if len(a.port) > 0:
        ports["prefill"] = a.port[0]
    if len(a.port) > 1:
        ports["decode"] = a.port[1]
    print(json.dumps(snapshot(ports), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
