#!/bin/bash
# 采集「图模式 / 并行部署」相关的实测数字，供技能文档引用（避免手抄或臆造）。
# 用法: bash 55_collect_timing.sh
set -u
source "$(dirname "$0")/00_env.sh"

TAGS=${TAGS:-"gpqa-mtp0 gpqa-mtp1"}

echo "=== 1. 每套 GPQA 的墙钟耗时 ==="
for t in $TAGS; do
  f="$RESULTDIR/accuracy-gpqa-$t.txt"
  [ -f "$f" ] || f="$RESULTDIR/accuracy-gpqa-gpqa-$t.txt"
  printf '  %-12s %s\n' "$t" "$(grep -oE '耗时=[0-9]+s' "$f" 2>/dev/null | head -1)"
done

echo
echo "=== 2. 生成吞吐（取**峰值**，不要取最后一行——跑完后是 0）==="
for t in $TAGS; do
  f="$RUNDIR/decode-$t.log"
  [ -f "$f" ] || continue
  peak=$(grep -oE 'Avg generation throughput: [0-9.]+ tokens/s' "$f" \
         | grep -oE '[0-9.]+' | sort -rn | head -1)
  printf '  %-12s 峰值 %s tokens/s\n' "$t" "${peak:-?}"
done

echo
echo "=== 3. 起服务耗时（含 torch.compile / ACLGraph 捕获）==="
for t in $TAGS; do
  f="$RUNDIR/prefill-$t.log"
  [ -f "$f" ] || continue
  start=$(grep -m1 -oE 'INFO [0-9-]+ [0-9:]+' "$f" | head -1 | grep -oE '[0-9-]+ [0-9:]+')
  ready=$(grep -m1 'Application startup complete' "$f" | grep -oE '[0-9-]+ [0-9:]+' | head -1)
  printf '  %-12s 首个日志 %s → ready %s\n' "$t" "${start:-?}" "${ready:-?}"
done

echo
echo "=== 4. 图相关证据 ==="
f="$RUNDIR/prefill-${TAGS%% *}.log"
[ -f "$f" ] || f="$RUNDIR/prefill-gpqa-mtp0.log"
echo "  --- cudagraph_mode 生效值 ---"
grep -o "cudagraph_mode[^,]*" "$f" 2>/dev/null | head -1 | sed 's/^/    /'
echo "  --- 编译/图捕获时间戳（取几条）---"
grep -oE 'Dynamo bytecode transform time: [0-9.]+ s' "$f" 2>/dev/null | head -3 | sed 's/^/    /'
grep -oE 'AscendCompiler hash factors: \{[^}]*\}' "$f" 2>/dev/null | head -1 | sed 's/^/    /'
echo "  --- ⚠ 会拖慢图捕获的告警（Triton 算子缺失 → PyTorch 回退）---"
grep -oE 'NPU Triton causal_conv1d_update is unavailable[^)]*\)[^.]*\.' "$f" 2>/dev/null | head -1 | sed 's/^/    /'
echo "  --- npugraph_ex 缓存跳过的说明 ---"
grep -oE 'Skipping npugraph_ex cache[^:]*: .*' "$f" 2>/dev/null | head -1 | cut -c1-160 | sed 's/^/    /'
