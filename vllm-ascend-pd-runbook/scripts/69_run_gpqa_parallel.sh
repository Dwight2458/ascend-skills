#!/bin/bash
# 阶段 4（并行版）：两套 PD 同时跑 GPQA Diamond，跑完后做配对对照。
#
# 用法: bash 52_run_gpqa_parallel.sh
set -u
source "$(dirname "$0")/00_env.sh"

MAXOUT=${MAXOUT:-4096}
BATCH=${BATCH:-8}

echo "=== 两套并行跑 GPQA（max_out=$MAXOUT, batch=$BATCH, $(date '+%F %T')）==="

TAG=gpqa-mtp0 PORT=18800 MAXOUT=$MAXOUT BATCH=$BATCH \
  bash "$(dirname "$0")/68_run_gpqa.sh" > "$LOGDIR/gpqa-driver-gpqa-mtp0.log" 2>&1 &
A=$!
TAG=gpqa-mtp1 PORT=18810 MAXOUT=$MAXOUT BATCH=$BATCH \
  bash "$(dirname "$0")/68_run_gpqa.sh" > "$LOGDIR/gpqa-driver-gpqa-mtp1.log" 2>&1 &
B=$!

echo "  甲(MTP关) pid=$A  乙(MTP开) pid=$B"
echo "  驱动日志: $LOGDIR/gpqa-driver-gpqa-mtp0.log / $LOGDIR/gpqa-driver-gpqa-mtp1.log"
echo "  （GPQA 198 题、每题最多 $MAXOUT token，预计 40~90 分钟，等两个都结束）"
wait $A; RA=$?
wait $B; RB=$?
echo
echo "=== 完成：甲=$RA  乙=$RB ==="

echo
echo "=== 两边摘要 ==="
for t in gpqa-mtp0 gpqa-mtp1; do
  echo "--- $t"
  grep -E "accuracy,gen|Answer|Answer:|整体|正确|acc" "$RESULTDIR/accuracy-gpqa-$t.txt" 2>/dev/null | head -8 | sed 's/^/    /'
done

echo
echo "=== 配对对照（MTP 开 vs 关，逐题）==="
PRE=$(find "$WORK_ROOT/aisbench_runs/gpqa-mtp0" -path "*predictions*" -name "*.jsonl" -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)
POST=$(find "$WORK_ROOT/aisbench_runs/gpqa-mtp1" -path "*predictions*" -name "*.jsonl" -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)
echo "  关(MTP=0): $PRE"
echo "  开(MTP=1): $POST"
if [ -n "${PRE:-}" ] && [ -n "${POST:-}" ]; then
  python "$(dirname "$0")/63_score_gpqa.py" "$PRE" > "$RESULTDIR/gpqa-pair-mtp0.txt" 2>&1
  python "$(dirname "$0")/63_score_gpqa.py" "$POST" > "$RESULTDIR/gpqa-pair-mtp1.txt" 2>&1
  echo "  逐题打分已存 $RESULTDIR/gpqa-pair-mtp0.txt / -mtp1.txt"
  echo "  --- 两侧口径 ---"
  for t in mtp0 mtp1; do
    printf '    %-5s ' "$t"; grep -E "RESCORE_JSON|acc" "$RESULTDIR/gpqa-pair-$t.txt" | tail -1
  done
fi
echo
echo "=== GPQA 完成 ==="
