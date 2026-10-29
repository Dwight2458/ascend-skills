#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""量出 hybrid Mamba 模型（如 Qwen3.6-35B-A3B）的 mamba state 尺寸与页面口径。

为什么需要它：hybrid 模型的"一页"不是显而易见的常量——
每个 linear_attention 层有 2 组 state（conv / ssm-recurrent），TP 会切分它们，
block_size 会被 ascend 自动抬高以对齐 attention/mamba page，
而且 **开 MTP 会改变 conv state 的第一维**（多一个位置）。
这些都会影响"命中少一页"这类现象的判读。

走的是引擎自己的代码路径（get_mamba_state_shape_from_config /
get_mamba_state_dtype_from_config），与 vllm-ascend 的 patch_mamba_config.py 同口径，
因此结果可以直接和日志里的
  "Setting attention block size to N tokens ..." /
  "Padding mamba page size by X%" 对上。

用法:
  VLLM_VERSION=<release 版本> TP=4 MODEL=/mnt/weight/<model> python 50_probe_mamba_state.py
  # 想看 MTP 的影响：MTP=1
"""
import math
import os

MODEL = os.environ.get("MODEL")
if not MODEL:
    raise SystemExit("需要设置 MODEL=<权重目录>")
TP = int(os.environ.get("TP", "4"))
MTP = os.environ.get("MTP", "0") == "1"

import torch  # noqa: E402
from vllm.engine.arg_utils import EngineArgs  # noqa: E402
from vllm.model_executor.models.registry import ModelRegistry  # noqa: E402

DTYPE_SIZE = {
    torch.float32: 4, torch.bfloat16: 2, torch.float16: 2,
    torch.int8: 1, torch.uint8: 1,
}


def probe(tp, mtp):
    kw = dict(
        model=MODEL, trust_remote_code=True, tensor_parallel_size=tp,
        enable_prefix_caching=True, max_model_len=32768,
        mamba_cache_mode="align", prefix_match_unit=16,
    )
    if mtp:
        kw["speculative_config"] = {"method": "qwen3_5_mtp", "num_speculative_tokens": 1}

    vllm_config = EngineArgs(**kw).create_engine_config()
    mc, cc, pc = vllm_config.model_config, vllm_config.cache_config, vllm_config.parallel_config
    model_cls, _ = ModelRegistry.resolve_model_cls(mc.architecture, model_config=mc)

    label = f"TP{tp}{' + MTP' if mtp else ''}"
    print("=" * 78)
    print(f"{label}")
    print(f"  architecture           : {mc.architecture}")
    print(f"  use_mla                : {mc.use_mla}")
    print(f"  attn_num_kv_heads/rank : {mc.get_num_kv_heads(pc)}")
    print(f"  head_size              : {mc.get_head_size()}")
    print(f"  block_size(effective)  : {cc.block_size}   ← 以服务日志里的实际值为准")
    print(f"  mamba_cache_mode       : {cc.mamba_cache_mode}")

    shapes = model_cls.get_mamba_state_shape_from_config(vllm_config)
    dtypes = model_cls.get_mamba_state_dtype_from_config(vllm_config)
    sizes = []
    print(f"  mamba state 组数       : {len(shapes)}")
    for i, (sh, dt) in enumerate(zip(shapes, dtypes)):
        elems = math.prod(sh)
        nb = elems * DTYPE_SIZE[dt]
        sizes.append(nb)
        print(f"    [{i}] shape={tuple(sh)} dtype={dt} elems={elems:,} -> {nb:,} B = {nb/1024:.1f} KiB")

    kv_ts = 2  # bf16 默认
    head, nkv = mc.get_head_size(), mc.get_num_kv_heads(pc)
    attn_single_token_k = head * nkv * kv_ts
    attn_token = 2 * head * nkv * kv_ts
    attn_page = cc.block_size * attn_token
    target = attn_page + min(sizes)

    print()
    print("  --- 每个 linear_attention 层 ---")
    print(f"  ssm(recurrent) page    : {max(sizes):,} B = {max(sizes)/1024:.1f} KiB = {max(sizes)/1024/1024:.4f} MiB")
    print(f"  conv page              : {min(sizes):,} B = {min(sizes)/1024:.1f} KiB")
    print(f"  mamba raw (ssm+conv)   : {sum(sizes):,} B = {sum(sizes)/1024:.1f} KiB")
    print(f"  attn single-token K    : {attn_single_token_k} B")
    print(f"  attn token (K+V)       : {attn_token} B")
    print(f"  attn page              : {attn_page:,} B = {attn_page/1024/1024:.4f} MiB")
    print(f"  target mamba page      : {target:,} B = {target/1024/1024:.4f} MiB  (padded)")
    print(f"  padding                : {min(sizes):,} B = {100*min(sizes)/target:.2f}%   ← 对上日志的 padding %")


probe(TP, MTP)
