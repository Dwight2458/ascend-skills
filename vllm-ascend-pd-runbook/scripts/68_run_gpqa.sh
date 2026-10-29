#!/bin/bash
# 阶段 4（容器内）：AISBench GPQA Diamond 精度（198 题，官方 0-shot CoT 模板）
#
# 为什么要给 4096 的输出预算：上个任务同口径（关思考）在 max_tokens=2048 下
# 198 题里 106 题被截断，整体精度主要反映"截断率"。预算给大才让配对比较落在
# 真正的"答对/答错"上。截断情况本脚本会统计并落盘。
#
# 两个口径都落盘：AISBench 官方（GPQA_Simple_Eval_postprocess，取**第一个**显式答案）
# 与 63_score_gpqa.py 重算（先切最后一个 </think> 再取**最后一个**显式答案）。
#
# 用法: TAG=gpqa-mtp0 PORT=18800 bash 51_run_gpqa.sh
set -u
source "$(dirname "$0")/00_env.sh"

TAG=${TAG:?需要 TAG}
MAXOUT=${MAXOUT:-4096}
BATCH=${BATCH:-8}
PORT=${PORT:-$PROXY_PORT}
DS_DIR=${DS_DIR:-/mnt/share/b00934843/qwen36-apc-pd/datasets/gpqa}
DS_CSV=${DS_CSV:-gpqa_diamond_none.csv}

CFG=$WORK_ROOT/aisbench_cfg/$TAG
OUT=$WORK_ROOT/aisbench_runs/$TAG/gpqa
mkdir -p "$CFG" "$OUT"

echo "=== [$TAG] AISBench GPQA Diamond（port=$PORT, max_out=$MAXOUT, batch=$BATCH）==="

echo
echo "=== [1/5] 数据集自证 ==="
CSV=$DS_DIR/$DS_CSV
[ -s "$CSV" ] || { echo "!! 数据集不存在: $CSV"; exit 1; }
echo "  路径 : $CSV"
echo "  题数 : $(( $(wc -l < "$CSV") - 1 ))"
echo "  表头 : $(head -1 "$CSV" | cut -c1-140)"

echo
echo "=== [2/5] 生成配置（注入本次 proxy 端口 $PORT）==="
EV=$(python "$(dirname "$0")/67_make_gpqa_cfg.py" \
      --cfg-dir "$CFG" --proxy-port "$PORT" --model "$MODEL" \
      --dataset-dir "$DS_DIR" --csv-name "$DS_CSV" --max-out-len "$MAXOUT" \
      --batch-size "$BATCH")
echo "$EV"
ABBR_MODEL=$(echo "$EV" | sed -n 's/^  ABBR_MODEL=//p')
ABBR_DS=$(echo "$EV" | sed -n 's/^  ABBR_DATASET=//p')
[ -n "$ABBR_MODEL" ] && [ -n "$ABBR_DS" ] || { echo "!! 配置生成失败"; exit 1; }

echo
echo "=== [3/5] 连通性（经 proxy 一次）==="
curl -s -m 120 "http://127.0.0.1:${PORT}/v1/chat/completions" \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen3.6","messages":[{"role":"user","content":"What is 2+2? Answer: A) 3 B) 4 C) 5 D) 6"}],"max_tokens":64,"temperature":0}' \
  | head -c 300
echo

echo
echo "=== [4/5] 跑 AISBench（infer + eval）==="
T0=$(date +%s)
( cd "$WORK_ROOT" && ais_bench --config-dir "$CFG" \
    --models "$ABBR_MODEL" --datasets "$ABBR_DS" \
    -w "$OUT" --dump-eval-details -m all ) 2>&1 | tee "$LOGDIR/aisbench-gpqa-$TAG.log" | tail -20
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

RES="$RESULTDIR/accuracy-gpqa-$TAG.txt"
{
  echo "# AISBench GPQA Diamond 精度 — TAG=$TAG  时间=$(date '+%F %T')"
  echo "# vllm=$(git -C "$SRC_VLLM" rev-parse --short HEAD)  vllm-ascend=$(git -C "$SRC_ASCEND" rev-parse --short HEAD)"
  echo "# MR_V2=$MR_V2  MTP=$ENABLE_MTP(tokens=$MTP_TOKENS)  recompute_scheduler(D)=$RECOMPUTE_SCHEDULER"
  echo "# cudagraph=$( [ "$ENFORCE_EAGER" = 1 ] && echo eager || echo "$CUDAGRAPH_MODE" )  gpu_mem_util=$GPU_MEM_UTIL"
  echo "# 数据=$CSV  max_out_len=$MAXOUT  batch=$BATCH  proxy=$PORT"
  echo "# ais_bench exit=$RC  耗时=$((T1-T0))s"
  echo
  echo "--- AISBench 官方 summary ---"
  if [ -n "${SUM:-}" ] && [ -f "$SUM" ]; then cat "$SUM"; else echo "  <无 summary>"; fi
  echo
  if [ -n "${PRED:-}" ] && [ -s "$PRED" ]; then
    echo "--- 截断统计（finish_reason / 长度）---"
    python - "$PRED" <<'PY'
import json, sys
recs = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
print(f"  样本数: {len(recs)}")
keys = set()
for r in recs[:1]:
    keys.update(r.keys())
print(f"  记录字段: {sorted(keys)}")
PY
    echo
    echo "--- 重算（63_score_gpqa.py，thinking 感知）---"
    python "$(dirname "$0")/63_score_gpqa.py" "$PRED"
  else
    echo "!! 未找到预测文件，无法重算"
  fi
} | tee "$RES"

echo
echo "=== 结果已写入 $RES ==="
