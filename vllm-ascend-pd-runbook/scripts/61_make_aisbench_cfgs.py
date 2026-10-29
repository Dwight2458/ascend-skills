#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 AISBench 的 dataset / model 配置文件（放在自己的目录，不污染 site-packages）。

为什么这样生成
------------
* AISBench 的 `--config-dir <dir>` 会**优先**搜索 `<dir>/datasets` 与 `<dir>/models`，
  配置里出现绝对路径的数据集也是允许的（`get_data_path` 对 `/` 开头的路径原样返回）。
  所以本次实验的配置与数据集全部放在自己的共享目录，**不写进容器 site-packages**，
  避免像上一轮那样把同事的软链（gsm8k/test.jsonl）覆盖掉。
* 数据集配置的契约（读 `cli/config_manager.py:_load_datasets_config`）：
  文件里必须有一个**名字以 `_datasets` 结尾**的变量，其值是 list[dict]。
  变量名不是从文件名推的，所以这里统一用 `<abbr>_datasets`。
* GPQA 的模板/后处理与官方 `gpqa_gen_0_shot_cot_chat_prompt.py` 逐字一致；
  GSM8K 的 4-shot CoT 模板很长，直接从官方配置里读出来再 `repr()` 内联，
  避免手抄出错（官方模板里的 few-shot 示例必须是原样的）。
* 模型配置里 `temperature=0`、`ignore_eos=False`（开 ignore_eos 会强制跑满
  max_out_len，精度就废了），并按需带 `chat_template_kwargs.enable_thinking=false`
  （关思考能大幅缩短输出，用于需要跑很多轮的扫描；开思考用于正式精度）。

用法
----
python 61_make_aisbench_cfgs.py --aisbench <pkg> --cfgroot <我的配置根目录> \
    --kind gpqa --abbr GPQA_shared3200 --dataset-file <abs csv> \
    --model-abbr vllm-acc-pmu16 --port 18400 --max-out-len 2048 --batch-size 8
"""
import argparse
import os
import re


GPQA_ALIGN_PROMPT = """
Answer the following multiple choice question. The last line of your response should be of the following format: 'Answer: $LETTER' (without quotes) where LETTER is one of ABCD. Think step by step before answering.

{question}

A) {A}
B) {B}
C) {C}
D) {D}
""".strip()


def read_official_text(aisbench, relpath):
    with open(os.path.join(aisbench, relpath), encoding="utf-8") as f:
        return f.read()


def extract_gsm8k_template(aisbench):
    """从官方 4-shot CoT 配置里抠出 template 字符串（原样，不许改）。"""
    txt = read_official_text(
        aisbench, "benchmark/configs/datasets/gsm8k/gsm8k_gen_4_shot_cot_str.py")
    m = re.search(r'template=(?:\'\'\'|""")(.*?)(?:\'\'\'|""")', txt, re.S)
    if not m:
        raise SystemExit("无法从官方 gsm8k 配置里解析出 template")
    t = m.group(1)
    # 官方写法是 template='''\<换行>Question: ...，去掉那个续行反斜杠
    if t.startswith("\\\n"):
        t = t[2:]
    return t


def write_dataset_cfg(args):
    abbr = args.abbr
    path = os.path.dirname(os.path.abspath(args.dataset_file))
    name = os.path.basename(args.dataset_file)
    if args.kind == "gpqa":
        body = f'''# 自动生成，请勿手改（61_make_aisbench_cfgs.py）
# 模板与后处理逐字对齐官方 gpqa_gen_0_shot_cot_chat_prompt.py
from ais_bench.benchmark.openicl.icl_prompt_template import PromptTemplate
from ais_bench.benchmark.openicl.icl_retriever import ZeroRetriever
from ais_bench.benchmark.openicl.icl_inferencer import GenInferencer
from ais_bench.benchmark.datasets import GPQADataset, GPQA_Simple_Eval_postprocess, GPQAEvaluator

align_prompt = """{GPQA_ALIGN_PROMPT}"""

{abbr}_datasets = [
    dict(
        abbr='{abbr}',
        type=GPQADataset,
        path='{path}',
        name='{name}',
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
    else:
        template = extract_gsm8k_template(args.aisbench)
        # ★ GSM8KDataset.load(path) 只接一个 path，**完全忽略 name**，且写死读
        #   <path>/train.jsonl 与 <path>/test.jsonl（两个都必须存在，train 可以为空）。
        # ★ 两个硬约束（都踩过，且症状都是"AISBench rc=0 但 0 样本、指标全 -"）：
        #   1) `GSM8KDataset.load(path)` 的签名只有 path，**多传 name 会 TypeError**
        #      （官方 4-shot 配置里也没有 name，只有 path）。所以这里不写 name。
        #   2) 它固定读 `<path>/train.jsonl` 与 `<path>/test.jsonl`（两个都要存在，
        #      train 可为空文件），因此 path 必须指向目录 —— 由 65_gen_datasets.sh
        #      为每条 arm 建好 `datasets/gsm8k/<abbr>/{test,train}.jsonl`。
        d = os.path.abspath(args.dataset_file)
        path = os.path.join(os.path.dirname(d), os.path.basename(d)[:-len(".jsonl")])
        body = f'''# 自动生成，请勿手改（61_make_aisbench_cfgs.py）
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
        path='{path}',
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
    dst = os.path.join(args.cfgroot, "datasets", f"{abbr}.py")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(body)
    return dst


def write_model_cfg(args):
    gk = ["temperature=0", "ignore_eos=False"]
    if args.nothink:
        gk.append('chat_template_kwargs=dict(enable_thinking=False)')
    gk_s = ",\n            ".join(gk)
    body = f'''# 自动生成，请勿手改（61_make_aisbench_cfgs.py）
from ais_bench.benchmark.models import VLLMCustomAPIChatStream
from ais_bench.benchmark.utils.postprocess.model_postprocessors import (
    extract_non_reasoning_content)

models = [
    dict(
        attr="service",
        type=VLLMCustomAPIChatStream,
        abbr='{args.model_abbr}',
        path="{args.tokenizer}",
        model="{args.model}",
        api_key="",
        request_rate=0,
        retry=2,
        host_ip="127.0.0.1",
        host_port={args.port},
        max_out_len={args.max_out_len},
        batch_size={args.batch_size},
        generation_kwargs=dict(
            {gk_s},
        ),
        # 官方基座配置就带这个：剥掉 thinking 段再做抽取，
        # 否则 GSM8K/GPQA 的抽取会拿到思考过程中的草稿答案（本次踩过）。
        pred_postprocessor=dict(type=extract_non_reasoning_content),
    )
]
'''
    dst = os.path.join(args.cfgroot, "models", f"{args.model_abbr}.py")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(body)
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aisbench", required=True, help="AISBench 包根目录")
    ap.add_argument("--cfgroot", required=True, help="我的配置根目录（含 datasets/ models/）")
    ap.add_argument("--kind", choices=["gpqa", "gsm8k"], default="")
    ap.add_argument("--abbr", default="", help="数据集配置名（也是 abbr）")
    ap.add_argument("--dataset-file", default="", help="数据集绝对路径")
    ap.add_argument("--model-abbr", default="", help="若给出则同时生成模型配置")
    ap.add_argument("--port", type=int, default=18400)
    ap.add_argument("--tokenizer", default="/mnt/weight/Qwen3.6-35B-A3B")
    ap.add_argument("--model", default="qwen3.6")
    ap.add_argument("--max-out-len", type=int, default=2048)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--nothink", action="store_true", help="关闭思考（enable_thinking=False）")
    a = ap.parse_args()

    if a.kind:
        print("[dataset] " + write_dataset_cfg(a))
    if a.model_abbr:
        print("[model]   " + write_model_cfg(a))


if __name__ == "__main__":
    main()
