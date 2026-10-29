#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""最小 PD 分离 proxy（控制面专用）——官方示例 proxy 的旁路对照 / 备用方案。

官方示例（examples/disaggregated_prefill_v1/load_balance_proxy_server_example.py）
功能更全但体量大（含负载均衡与 manager 进程），出问题时不易排查。
本文件只有百来行、协议透明，适合：
  - 官方 proxy 行为可疑时做"旁路 proxy"对照（这是有区分力的对照之一）；
  - 需要清楚看到每一步转发内容时。

协议（与官方一致）：
  1. 客户端请求先发给 **P(prefill)**，附
       kv_transfer_params = {"do_remote_decode": True, "do_remote_prefill": False}
     且 max_tokens=1（P 只需做完 prefill 交出一个 token）；
  2. 取 P 响应里的 kv_transfer_params（KV 传输所需 metadata），
     连同客户端原始请求转发给 **D(decode)**；
  3. 把 D 的响应（流式/非流式）原样回给客户端。

KV 数据本身不经过本进程 —— P→D 由 connector(Mooncake) 直连搬运。

用法:
  python 32_min_pd_proxy.py --port 18400 \
      --p http://172.27.5.135:18100 --d http://172.27.5.135:18200
"""
import argparse

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

app = FastAPI()
args = None
client: httpx.AsyncClient = None


@app.post("/v1/completions")
async def completions(request: Request):
    body = await request.json()

    # ---- 1) Prefill ----
    prefill_body = dict(body)
    prefill_body["kv_transfer_params"] = {
        "do_remote_decode": True,
        "do_remote_prefill": False,
    }
    prefill_body["max_tokens"] = 1
    prefill_body["min_tokens"] = 1
    prefill_body["stream"] = False
    prefill_body.pop("stream_options", None)

    try:
        r = await client.post(f"{args.prefill}/v1/completions", json=prefill_body)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            {"error": f"prefill request failed: {type(e).__name__}: {e}"}, status_code=502
        )
    if r.status_code != 200:
        return Response(content=r.content, status_code=r.status_code, media_type="application/json")

    kv_params = r.json().get("kv_transfer_params")
    if not kv_params:
        return JSONResponse(
            {"error": "prefill response has no kv_transfer_params"}, status_code=502
        )

    # ---- 2) Decode ----
    decode_body = dict(body)
    decode_body["kv_transfer_params"] = kv_params

    if body.get("stream"):
        req = client.build_request("POST", f"{args.decode}/v1/completions", json=decode_body)
        resp = await client.send(req, stream=True)

        async def gen():
            try:
                async for chunk in resp.aiter_raw():
                    yield chunk
            finally:
                await resp.aclose()

        return StreamingResponse(
            gen(), status_code=resp.status_code, media_type="text/event-stream"
        )

    try:
        r2 = await client.post(f"{args.decode}/v1/completions", json=decode_body)
    except Exception as e:  # noqa: BLE001
        return JSONResponse(
            {"error": f"decode request failed: {type(e).__name__}: {e}"}, status_code=502
        )
    return Response(content=r2.content, status_code=r2.status_code, media_type="application/json")


# ---- 透传：压测工具与健康检查需要的端点，统一指向 P（生产者）----
@app.post("/tokenize")
async def tokenize(request: Request):
    body = await request.json()
    r = await client.post(f"{args.prefill}/tokenize", json=body)
    return Response(content=r.content, status_code=r.status_code, media_type="application/json")


@app.get("/metrics")
async def metrics():
    """注意：这里返回的是 P 的指标。命中率应以各引擎端口为准，别被这个透传误导。"""
    r = await client.get(f"{args.prefill}/metrics")
    return Response(content=r.content, status_code=r.status_code, media_type="text/plain")


@app.get("/v1/models")
async def models():
    r = await client.get(f"{args.prefill}/v1/models")
    return Response(content=r.content, status_code=r.status_code, media_type="application/json")


@app.get("/healthcheck")
@app.get("/health")
async def health():
    return {"status": "ok"}


def main():
    global args, client
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=18400)
    ap.add_argument("--p", dest="prefill", required=True, help="如 http://172.27.5.135:18100")
    ap.add_argument("--d", dest="decode", required=True, help="如 http://172.27.5.135:18200")
    args = ap.parse_args()
    client = httpx.AsyncClient(timeout=None)
    import uvicorn

    print(f"[min-pd-proxy] {args.host}:{args.port}  P={args.prefill}  D={args.decode}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
