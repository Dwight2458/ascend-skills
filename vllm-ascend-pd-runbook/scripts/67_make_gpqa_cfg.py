#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成本次 GPQA 用的 AISBench 配置（模型 + 数据集），用 --config-dir 注入。

数据集配置逐字沿用上个任务验证过的 GPQA_diamond_none.py（官方
gpqa_gen_0_shot_cot_chat_prompt 模板 + GPQAEvaluator + GPQA_Simple_Eval_postprocess），
只把路径固定成本机存在的 gpqa 目录；模型配置只改 abbr / 输出预算 / 端口。

★ 输出预算为什么给 4096：上个任务在同口径（关思考）下用 max_tokens=2048 时
  198 题里有 106 题被截断，整体精度变成"截断率"的度量。给大一点让更多题写出
  `Answer: X`，配对比较才落在真正的"答对/答错"上。

用法:
  python 28_make_gpqa_cfg.py --cfg-dir <目录> --proxy-port 18800 \
      --model /mnt/weight/Qwen3.6-35B-A3B \
      --dataset-dir /mnt/share/b00934843/qwen36-apc-pd/datasets/gpqa --max-out-len 4096
"""
import argparse
import os

MODEL_TMPL = '''# 自动生成（28_make_gpqa_cfg.py）—— 请勿手改
from ais_bench.benchmark.models import VLLMCustomAPIChatStream
from ais_bench.benchmark.utils.postprocess.model_postprocessors import (
    extract_non_reasoning_content)

models = [
    dict(
        attr="service",
        type=VLLMCustomAPIChatStream,
        abbr='{abbr}',
        path="{model}",
        model="qwen3.6",
        api_key="",
        request_rate=0,
        retry=3,
        host_ip="127.0.0.1",
        host_port={port},
        max_out_len={max_out_len},
        batch_size={batch_size},
        generation_kwargs=dict(
            temperature=0,
            ignore_eos=False,
            chat_template_kwargs=dict(enable_thinking=False),
        ),
        # 剥掉 thinking 段再做抽取，避免抽到思考过程中的草稿答案
        pred_postprocessor=dict(type=extract_non_reasoning_content),
    )
]
'''

DATASET_TMPL = '''# 自动生成（28_make_gpqa_cfg.py）—— 请勿手改
# 模板与后处理逐字对齐官方 gpqa_gen_0_shot_cot_chat_prompt.py
from ais_bench.benchmark.openicl.icl_prompt_template import PromptTemplate
from ais_bench.benchmark.openicl.icl_retriever import ZeroRetriever
from ais_bench.benchmark.openicl.icl_inferencer import GenInferencer
from ais_bench.benchmark.datasets import GPQADataset, GPQA_Simple_Eval_postprocess, GPQAEvaluator

align_prompt = """Answer the following multiple choice question. The last line of your response should be of the following format: 'Answer: $LETTER' (without quotes) where LETTER is one of ABCD. Think step by step before answering.

{{question}}

A) {{A}}
B) {{B}}
C) {{C}}
D) {{D}}"""

{abbr}_datasets = [
    dict(
        abbr='{abbr}',
        type=GPQADataset,
        path='{dataset_dir}',
        name='{csv_name}',
        reader_cfg=dict(input_columns=['question', 'A', 'B', 'C', 'D'],
                        output_column='answer'),
        infer_cfg=dict(
            prompt_template=dict(type=PromptTemplate,
                                 template=dict(round=[dict(role='HUMAN',
                                                           prompt=align_prompt)])),
            retriever=dict(type=ZeroRetriever),
            inferencer=dict(type=GenInferencer)),
        eval_cfg=dict(evaluator=dict(type=GPQAEvaluator),
                      pred_postprocessor=dict(type=GPQA_Simple_Eval_postprocess)),
    )
]
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg-dir", required=True)
    ap.add_argument("--proxy-port", type=int, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--dataset-dir", required=True)
    ap.add_argument("--csv-name", default="gpqa_diamond_none.csv")
    ap.add_argument("--max-out-len", type=int, default=4096)
    ap.add_argument("--dataset-abbr", default="GPQA_diamond_none")
    ap.add_argument("--model-abbr", default=None)
    ap.add_argument("--batch-size", type=int, default=8)
    args = ap.parse_args()

    os.makedirs(os.path.join(args.cfg_dir, "models"), exist_ok=True)
    os.makedirs(os.path.join(args.cfg_dir, "datasets"), exist_ok=True)

    model_abbr = args.model_abbr or f"vllm-gpqa-not{args.max_out_len}"
    mpath = os.path.join(args.cfg_dir, "models", model_abbr + ".py")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(MODEL_TMPL.format(abbr=model_abbr, model=args.model, port=args.proxy_port,
                                  max_out_len=args.max_out_len, batch_size=args.batch_size))

    dpath = os.path.join(args.cfg_dir, "datasets", args.dataset_abbr + ".py")
    csv = os.path.join(args.dataset_dir, args.csv_name)
    with open(dpath, "w", encoding="utf-8") as f:
        f.write(DATASET_TMPL.format(abbr=args.dataset_abbr, dataset_dir=args.dataset_dir,
                                    csv_name=args.csv_name))

    n = sum(1 for _ in open(csv, encoding="utf-8")) - 1 if os.path.isfile(csv) else -1
    print(f"  model   : {mpath}")
    print(f"  dataset : {dpath}")
    print(f"  代理端口: {args.proxy_port}   max_out_len: {args.max_out_len}  批次: {args.batch_size}")
    print(f"  数据    : {csv}  题目数={n}")
    if n <= 0:
        raise SystemExit(f"!! 数据集不存在或为空: {csv}")
    print(f"  ABBR_MODEL={model_abbr}")
    print(f"  ABBR_DATASET={args.dataset_abbr}")


if __name__ == "__main__":
    main()
