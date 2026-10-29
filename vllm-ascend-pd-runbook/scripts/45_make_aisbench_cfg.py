#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成本次任务的 AISBench 配置（模型 + 数据集），放在自己目录用 --config-dir 注入。

为什么不用 site-packages 里的内置 gsm8k 配置，两点都踩过：
  1) 内置 0-shot 模板里没有 "#### <数字>" 示例，模型不会输出该格式，
     Gsm8kEvaluator 抽不到答案 —— 实测只有 1.67%（而人工重算是 86.67%）。
     这里用官方 4-shot CoT 模板（内含 "#### N" 示例）。
  2) host_port 必须指向**本次任务**的 proxy，不能沿用上一次任务的值（18400 → 18800）。

精度口径：AISBench 自带的 gsm8k_postprocess 对"模型在答案里复述 Question:"的样本会
抽错（它先 split('Question:')）。所以主结果是 31_rescore_gsm8k.py 的重算值，
AISBench 原始值一并保留作对照 —— 两个都写进结果，避免"换打分器把结论换掉"。

用法:
  python 15_make_aisbench_cfg.py --cfg-dir <目录> --proxy-port 18800 \
      --model /mnt/weight/Qwen3.6-35B-A3B --dataset-dir <gsm8k_300_none 目录>
"""
import argparse
import os

MODEL_TMPL = '''# 自动生成（15_make_aisbench_cfg.py）—— 请勿手改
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
            ignore_eos=False,{extra}
        ),
        # 剥掉 thinking 段再做抽取：否则 GSM8K 的抽取会拿到思考过程中的草稿答案
        pred_postprocessor=dict(type=extract_non_reasoning_content),
    )
]
'''

# 官方 gsm8k_gen_4_shot_cot_str 的 4-shot CoT 模板，原样保留（含 "#### N" 示例）
DATASET_TMPL = '''# 自动生成（15_make_aisbench_cfg.py）—— 请勿手改
# 4-shot CoT 模板从官方 gsm8k_gen_4_shot_cot_str.py 原样提取
from ais_bench.benchmark.openicl.icl_prompt_template import PromptTemplate
from ais_bench.benchmark.openicl.icl_retriever import ZeroRetriever
from ais_bench.benchmark.openicl.icl_inferencer import GenInferencer
from ais_bench.benchmark.datasets import (GSM8KDataset, gsm8k_postprocess,
                                          gsm8k_dataset_postprocess, Gsm8kEvaluator)

template = {template!r}

{abbr}_datasets = [
    dict(
        abbr='{abbr}',
        type=GSM8KDataset,
        path='{dataset_dir}',
        reader_cfg=dict(input_columns=['question'], output_column='answer'),
        infer_cfg=dict(
            prompt_template=dict(type=PromptTemplate, template=template),
            retriever=dict(type=ZeroRetriever),
            inferencer=dict(type=GenInferencer)),
        eval_cfg=dict(
            evaluator=dict(type=Gsm8kEvaluator),
            pred_postprocessor=dict(type=gsm8k_postprocess),
            dataset_postprocessor=dict(type=gsm8k_dataset_postprocess)),
    )
]
'''

TEMPLATE = (
    "Question: Angelo and Melanie want to plan how many hours over the next week they should "
    "study together for their test next week. They have 2 chapters of their textbook to study "
    "and 4 worksheets to memorize. They figure out that they should dedicate 3 hours to each "
    "chapter of their textbook and 1.5 hours for each worksheet. If they plan to study no more "
    "than 4 hours each day, how many days should they plan to study total over the next week if "
    "they take a 10-minute break every hour, include 3 10-minute snack breaks each day, and 30 "
    "minutes for lunch each day?\nLet's think step by step\nAnswer:\n"
    "Angelo and Melanie think they should dedicate 3 hours to each of the 2 chapters, 3 hours x "
    "2 chapters = 6 hours total.\nFor the worksheets they plan to dedicate 1.5 hours for each "
    "worksheet, 1.5 hours x 4 worksheets = 6 hours total.\nAngelo and Melanie need to start "
    "with planning 12 hours to study, at 4 hours a day, 12 / 4 = 3 days.\nHowever, they need to "
    "include time for breaks and lunch. Every hour they want to include a 10-minute break, so "
    "12 total hours x 10 minutes = 120 extra minutes for breaks.\nThey also want to include 3 "
    "10-minute snack breaks, 3 x 10 minutes = 30 minutes.\nAnd they want to include 30 minutes "
    "for lunch each day, so 120 minutes for breaks + 30 minutes for snack breaks + 30 minutes "
    "for lunch = 180 minutes, or 180 / 60 minutes per hour = 3 extra hours.\nSo Angelo and "
    "Melanie want to plan 12 hours to study + 3 hours of breaks = 15 hours total.\nThey want to "
    "study no more than 4 hours each day, 15 hours / 4 hours each day = 3.75\nThey will need to "
    "plan to study 4 days to allow for all the time they need.\nThe answer is 4\n\n"
    "Question: Mark's basketball team scores 25 2 pointers, 8 3 pointers and 10 free throws.  "
    "Their opponents score double the 2 pointers but half the 3 pointers and free throws.  "
    "What's the total number of points scored by both teams added together?\nLet's think step by "
    "step\nAnswer:\nMark's team scores 25 2 pointers, meaning they scored 25*2 = 50 points in 2 "
    "pointers.\nHis team also scores 6 3 pointers, meaning they scored 8*3 = 24 points in 3 "
    "pointers\nThey scored 10 free throws, and free throws count as one point so they scored "
    "10*1 = 10 points in free throws.\nAll together his team scored 50+24+10 = 84 points\n"
    "Mark's opponents scored double his team's number of 2 pointers, meaning they scored 50*2 = "
    "100 points in 2 pointers.\nHis opponents scored half his team's number of 3 pointers, "
    "meaning they scored 24/2 = 12 points in 3 pointers.\nThey also scored half Mark's team's "
    "points in free throws, meaning they scored 10/2 = 5 points in free throws.\nAll together "
    "Mark's opponents scored 100+12+5 = 117 points\nThe total score for the game is both team's "
    "scores added together, so it is 84+117 = 201 points\nThe answer is 201\n\n"
    "Question: Bella has two times as many marbles as frisbees. She also has 20 more frisbees "
    "than deck cards. If she buys 2/5 times more of each item, what would be the total number of "
    "the items she will have if she currently has 60 marbles?\nLet's think step by step\n"
    "Answer:\nWhen Bella buys 2/5 times more marbles, she'll have increased the number of "
    "marbles by 2/5*60 = 24\nThe total number of marbles she'll have is 60+24 = 84\nIf Bella "
    "currently has 60 marbles, and she has two times as many marbles as frisbees, she has 60/2 "
    "= 30 frisbees.\nIf Bella buys 2/5 times more frisbees, she'll have 2/5*30 = 12 more "
    "frisbees.\nThe total number of frisbees she'll have will increase to 30+12 = 42\nBella also "
    "has 20 more frisbees than deck cards, meaning she has 30-20 = 10 deck cards\nIf she buys "
    "2/5 times more deck cards, she'll have 2/5*10 = 4 more deck cards.\nThe total number of "
    "deck cards she'll have is 10+4 = 14\nTogether, Bella will have a total of 14+42+84 = 140 "
    "items\nThe answer is 140\n\n"
    "Question: A group of 4 fruit baskets contains 9 apples, 15 oranges, and 14 bananas in the "
    "first three baskets and 2 less of each fruit in the fourth basket. How many fruits are "
    "there?\nLet's think step by step\nAnswer:\nFor the first three baskets, the number of "
    "apples and oranges in one basket is 9+15 = 24\nIn total, together with bananas, the number "
    "of fruits in one basket is 24+14 = 38 for the first three baskets.\nSince there are three "
    "baskets each having 38 fruits, there are 3*38 = 114 fruits in the first three baskets.\n"
    "The number of apples in the fourth basket is 9-2 = 7\nThere are also 15-2 = 13 oranges in "
    "the fourth basket\nThe combined number of oranges and apples in the fourth basket is 13+7 "
    "= 20\nThe fourth basket also has 14-2 = 12 bananas.\nIn total, the fourth basket has "
    "20+12 = 32 fruits.\nThe four baskets together have 32+114 = 146 fruits.\nThe answer is 146"
    "\n\nQuestion: {question}\nLet's think step by step\nAnswer:\n"
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg-dir", required=True)
    ap.add_argument("--proxy-port", type=int, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--dataset-dir", required=True)
    ap.add_argument("--think", choices=["on", "off"], default="off",
                    help="off=显式 enable_thinking=False（确定性好、省时）；on=让模型自行思考")
    ap.add_argument("--max-out-len", type=int, default=1024)
    ap.add_argument("--dataset-abbr", default="GSM8K_300_none")
    ap.add_argument("--batch-size", type=int, default=8)
    args = ap.parse_args()

    os.makedirs(os.path.join(args.cfg_dir, "models"), exist_ok=True)
    os.makedirs(os.path.join(args.cfg_dir, "datasets"), exist_ok=True)

    if args.think == "off":
        model_abbr = "vllm-acc-gsm8k-nothink"
        extra = "\n            chat_template_kwargs=dict(enable_thinking=False),"
    else:
        model_abbr = "vllm-acc-gsm8k-think"
        extra = ""

    mpath = os.path.join(args.cfg_dir, "models", model_abbr + ".py")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(MODEL_TMPL.format(abbr=model_abbr, model=args.model,
                                  port=args.proxy_port, max_out_len=args.max_out_len,
                                  batch_size=args.batch_size, extra=extra))

    dpath = os.path.join(args.cfg_dir, "datasets", args.dataset_abbr + ".py")
    with open(dpath, "w", encoding="utf-8") as f:
        f.write(DATASET_TMPL.format(template=TEMPLATE, abbr=args.dataset_abbr,
                                    dataset_dir=args.dataset_dir))

    test_jsonl = os.path.join(args.dataset_dir, "test.jsonl")
    n = sum(1 for _ in open(test_jsonl, encoding="utf-8")) if os.path.isfile(test_jsonl) else -1
    print(f"  model   : {mpath}")
    print(f"  dataset : {dpath}")
    print(f"  代理端口: {args.proxy_port}   思考: {args.think}   max_out_len: {args.max_out_len}")
    print(f"  数据集  : {test_jsonl}  样本数={n}")
    if n <= 0:
        raise SystemExit(f"!! 数据集不存在或为空: {test_jsonl}")
    print(f"  ABBR_MODEL={model_abbr}")
    print(f"  ABBR_DATASET={args.dataset_abbr}")


if __name__ == "__main__":
    main()
