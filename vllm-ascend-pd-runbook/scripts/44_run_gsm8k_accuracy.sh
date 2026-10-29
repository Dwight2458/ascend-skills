#!/bin/bash
# 阶段 4（容器内）：AISBench 精度测试（GSM8K 300 条，官方 4-shot CoT 模板）
#
# 为什么要自己带配置（--config-dir）而不是用内置配置：
#   ① 内置 0-shot 模板没有 "#### N" 示例 → 抽不到答案 → 实测只有 1.67%；
#   ② 内置配置的 host_port 是写死的（上一次任务 18400），必须指向本次 proxy 18800。
#   ③ 主打分口径用 31_rescore_gsm8k.py 重算，因为 AISBench 自带 gsm8k_postprocess 会
#      split('Question:')，对"答案里复述题干"的样本抽错。两个口径都落盘，便于对照。
#
# 用法:
#   TAG=mrv2-mtp0 N=300 THINK=off bash 50_run_accuracy.sh
set -u
source "$(dirname "$0")/00_env.sh"

N=${N:-300}
THINK=${THINK:-off}
MAXOUT=${MAXOUT:-1024}
BATCH=${BATCH:-8}
PORT=${PORT:-$PROXY_PORT}
ENFORCE_EAGER=${ENFORCE_EAGER:-0}
DS_SRC=${DS_SRC:-/mnt/share/b00934843/qwen36-apc-pd/datasets/gsm8k/gsm8k_${N}_none}

CFG=$WORK_ROOT/aisbench_cfg
OUT=$WORK_ROOT/aisbench_runs/$TAG/gsm8k
mkdir -p "$CFG" "$OUT"

echo "=== [$TAG] AISBench GSM8K 精度测试（N=$N, think=$THINK, port=$PORT, max_out=$MAXOUT）==="

echo
echo "=== [1/5] 数据集自证 ==="
if [ ! -s "$DS_SRC/test.jsonl" ]; then echo "!! 数据集不存在: $DS_SRC/test.jsonl"; exit 1; fi
echo "  路径 : $DS_SRC/test.jsonl"
echo "  条数 : $(wc -l < "$DS_SRC/test.jsonl")"
echo "  首条 : $(head -c 200 "$DS_SRC/test.jsonl")"

echo
echo "=== [2/5] 生成配置（注入本次 proxy 端口 $PORT）==="
EV=$(python "$(dirname "$0")/45_make_aisbench_cfg.py" \
      --cfg-dir "$CFG" --proxy-port "$PORT" --model "$MODEL" \
      --dataset-dir "$DS_SRC" --think "$THINK" --max-out-len "$MAXOUT" \
      --dataset-abbr "GSM8K_${N}_none" --batch-size "$BATCH")
echo "$EV"
ABBR_MODEL=$(echo "$EV" | sed -n 's/^  ABBR_MODEL=//p')
ABBR_DS=$(echo "$EV" | sed -n 's/^  ABBR_DATASET=//p')
echo "  解析出: model=$ABBR_MODEL dataset=$ABBR_DS"
[ -n "$ABBR_MODEL" ] && [ -n "$ABBR_DS" ] || { echo "!! 配置生成失败"; exit 1; }

echo
echo "=== [3/5] 服务连通性（经 proxy 直连一次）==="
curl -s -m 120 "http://127.0.0.1:${PORT}/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen3.6","messages":[{"role":"user","content":"1+1=? Answer with a number."}],"max_tokens":32,"temperature":0}' \
  | head -c 300
echo

echo
echo "=== [4/5] 跑 AISBench（infer + eval）==="
T0=$(date +%s)
( cd "$WORK_ROOT" && ais_bench --config-dir "$CFG" \
    --models "$ABBR_MODEL" --datasets "$ABBR_DS" \
    -w "$OUT" --dump-eval-details -m all ) 2>&1 | tee "$LOGDIR/aisbench-$TAG.log" | tail -25
RC=${PIPESTATUS[0]}
T1=$(date +%s)
echo "  ais_bench exit=$RC  耗时 $((T1-T0))s"

echo
echo "=== [5/5] 结果收集与重算 ==="
PRED=$(find "$OUT" -path "*predictions*" -name "${ABBR_DS}*.jsonl" -printf '%T@ %p\n' 2>/dev/null \
       | sort -rn | head -1 | cut -d' ' -f2-)
SUM=$(find "$OUT" -name "summary_*.csv" -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)
echo "  预测文件 : ${PRED:-<未找到>}"
echo "  官方汇总 : ${SUM:-<未找到>}"

RES="$RESULTDIR/accuracy-$TAG.txt"
{
  echo "# AISBench GSM8K 精度 — TAG=$TAG  时间=$(date '+%F %T')"
  echo "# 主机=$(hostname) 容器=$CONTAINER"
  echo "# vllm=$(git -C "$SRC_VLLM" rev-parse --short HEAD)  vllm-ascend=$(git -C "$SRC_ASCEND" rev-parse --short HEAD)"
  echo "# MR_V2=$MR_V2  MTP=$ENABLE_MTP(tokens=$MTP_TOKENS)  recompute_scheduler(D)=$RECOMPUTE_SCHEDULER"
  echo "# cudagraph=$( [ "$ENFORCE_EAGER" = 1 ] && echo eager || echo "$CUDAGRAPH_MODE" )  APC=on prefix_match_unit=$PREFIX_MATCH_UNIT mamba_cache_mode=$MAMBA_CACHE_MODE"
  echo "# 数据集=$DS_SRC/test.jsonl  think=$THINK  max_out_len=$MAXOUT  port=$PORT"
  echo "# ais_bench exit=$RC  耗时=$((T1-T0))s"
  echo
  echo "--- AISBench 官方 summary ---"
  if [ -n "${SUM:-}" ] && [ -f "$SUM" ]; then cat "$SUM"; else echo "  <无 summary>"; fi
  echo
  if [ -n "${PRED:-}" ] && [ -s "$PRED" ]; then
    echo "--- 重算（47_canonical_gsm8k.py，单一口径：gold/pred 均归一化千分位逗号）---"
    python "$(dirname "$0")/47_canonical_gsm8k.py" "$PRED"
  else
    echo "!! 未找到预测文件，无法重算"
  fi
} | tee "$RES"

echo
echo "=== 结果已写入 $RES ==="
