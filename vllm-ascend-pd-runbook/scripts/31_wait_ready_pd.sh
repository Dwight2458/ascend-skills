#!/bin/bash
# 等 P/D 就绪 → 起 proxy → 冒烟 → 打印关键证据计数
#
# 「就绪」不等于「配置生效」：/health 返回 200 只说明 API 起来了。
# 这里额外核验四件事，避免"服务起来了但被测特性没打开"这种白跑：
#   dense checkpointing / AscendDirectTransport / network port is down / startup complete
source "$(dirname "$0")/00_env.sh"

PROXY_SRC=${PROXY_SRC:-$ASCEND_WORKDIR/examples/disaggregated_prefill_v1/load_balance_proxy_server_example.py}
WAIT_TIMEOUT=${WAIT_TIMEOUT:-2400}

wait_health() {
  local port=$1 name=$2 t=0
  while [ $t -lt "$WAIT_TIMEOUT" ]; do
    if curl -sf "http://127.0.0.1:${port}/health" >/dev/null 2>&1; then
      echo "  [OK]   ${name} (:${port}) ready after ${t}s"; return 0
    fi
    sleep 10; t=$((t+10))
  done
  echo "  [FAIL] ${name} (:${port}) 未在 ${WAIT_TIMEOUT}s 内就绪"; return 1
}

echo "=== 等待 P/D 就绪 ==="
for pair in "$P_PORT:Prefill:$RUNDIR/prefill-$TAG.log" "$D_PORT:Decode:$RUNDIR/decode-$TAG.log"; do
  IFS=: read -r port name log <<< "$pair"
  if ! wait_health "$port" "$name"; then
    echo "!! last 25 lines of $log:"; tail -25 "$log"; exit 1
  fi
done

echo
echo "=== 关键证据自检（配置是否真的生效）==="
for role in prefill decode; do
  f="$RUNDIR/$role-$TAG.log"
  [ -f "$f" ] || continue
  printf -- '--- %s\n' "$role"
  printf '    dense checkpointing (上游 hybrid+EAGLE 修复生效) : %s\n' "$(grep -c 'dense checkpointing' "$f")"
  printf '    install AscendDirectTransport (KV 传输装上)      : %s\n' "$(grep -c 'install AscendDirectTransport' "$f")"
  printf '    network port is down (应为 0)                    : %s\n' "$(grep -c 'network port is down' "$f")"
  printf '    Application startup complete                     : %s\n' "$(grep -c 'Application startup complete' "$f")"
  printf '    copy_kv_cache_blocks_inplace (MRv2 CoW 路径)     : %s\n' "$(grep -c 'copy_kv_cache_blocks_inplace' "$f")"
  printf '    not enough values to unpack (KV 传输解包失败, 应为 0) : %s\n' "$(grep -c 'not enough values to unpack' "$f")"
  printf '    Failed to transfer KV cache (KV 传输失败, 应为 0)     : %s\n' "$(grep -c 'Failed to transfer KV cache' "$f")"
done
echo "  （若 dense checkpointing 为 0，检查是否开了 MTP；该分支只在 hybrid+EAGLE 下走到）"

# ★ 断言（不是只打印）：传输层"静默失败"必须为 0。
#   本次实测过一套坏配置：HTTP 200、startup complete、AscendDirectTransport 已装、
#   network port is down=0 —— 上面所有判据都过，但输出是乱码（D 侧缺 Mamba state 解码）。
TRANSFER_FAIL=0
for role in prefill decode; do
  f="$RUNDIR/$role-$TAG.log"
  [ -f "$f" ] || continue
  # ★ 不要写 `u=$(grep -c PAT "$f" || echo 0)`：grep -c 无命中时会**打印 0 并以 1 退出**，
  #   `|| echo 0` 于是又追加一个 0 → u 变成两行的 "0\n0"，后面 `[ "$u" = 0 ]` 永远不成立，
  #   报出假失败（本次实测踩到）。正确写法是先赋值、再按退出码兜底。
  u=$(grep -c 'not enough values to unpack' "$f" 2>/dev/null) || u=0
  t=$(grep -c 'Failed to transfer KV cache' "$f" 2>/dev/null) || t=0
  [ "$u" = 0 ] && [ "$t" = 0 ] || { echo "  !! [$role] KV 传输有失败记录（unpack=$u transfer=$t）→ 先解决再测"; TRANSFER_FAIL=1; }
done

# ★ 兜底读法：启动日志的 `non-default args` 会把**解析后的生效值**整份打出来，
#   不依赖措辞（文案判据会随版本失效 —— `dense checkpointing` 那句就是例子）。
for role in prefill decode; do
  f="$RUNDIR/$role-$TAG.log"
  [ -f "$f" ] || continue
  echo "  --- $role 的生效值（from non-default args）---"
  grep -o "mamba_cache_mode[^,]*" "$f" 2>/dev/null | head -1 | sed 's/^/      /'
  grep -o "prefix_match_unit[^,]*" "$f" 2>/dev/null | head -1 | sed 's/^/      /'
  grep -o "cudagraph_mode[^,]*" "$f" 2>/dev/null | head -1 | sed 's/^/      /'
  grep -o "recompute_scheduler_enable[^,}]*" "$f" 2>/dev/null | head -2 | sed 's/^/      /'
done

echo
echo "=== 归属标记是否生效（同事侧可见性）==="
echo "  Owner=$OWNER  （应由 00_env.sh 导出 VLLM_PROCESS_NAME_PREFIX）"
printf '  主进程 argv0 带工号的个数 : %s\n' \
  "$(ps -eo args | grep -c "^${OWNER}:vllm-serve")"
printf '  进程名(comm)带工号的个数 : %s\n' \
  "$(ps -eo comm | grep -c "^${OWNER}")"
echo "  若上面为 0，检查 VLLM_PROCESS_NAME_PREFIX 是否真的导出到了引擎进程环境："
echo "    for p in \$(pgrep -f '[v]llm serve'); do tr '\\0' '\\n' < /proc/\$p/environ | grep VLLM_PROCESS_NAME_PREFIX; done"
echo "  （本机 npu-smi info 的 Process name 列即取自 comm，会被截断到 15 字符）"
[ -n "${LEDGER:-}" ] && { echo "  服务台账: $LEDGER"; tail -2 "$LEDGER" 2>/dev/null | sed 's/^/    /'; }

echo
echo "=== 起 proxy (:$PROXY_PORT) ==="
if [ ! -f "$PROXY_SRC" ]; then
  echo "  ! 找不到官方 proxy：$PROXY_SRC"
  echo "    改用内置最小 proxy：python $(dirname "$0")/32_min_pd_proxy.py --port $PROXY_PORT --p http://$VLLM_HOST_IP:$P_PORT --d http://$VLLM_HOST_IP:$D_PORT"
else
  nohup python "$PROXY_SRC" \
    --host 0.0.0.0 --port "$PROXY_PORT" \
    --prefiller-hosts "$VLLM_HOST_IP" --prefiller-ports "$P_PORT" \
    --decoder-hosts "$VLLM_HOST_IP" --decoder-ports "$D_PORT" \
    > "$RUNDIR/proxy-$TAG.log" 2>&1 &
  echo "  proxy pid=$!  log=$RUNDIR/proxy-$TAG.log"
  sleep 10
fi

echo
echo "=== 冒烟（经 proxy，验证 P→D 数据面真的通）==="
SMOKE_PROMPT=${SMOKE_PROMPT:-The capital of France is}
EXPECT_SUBSTR=${EXPECT_SUBSTR:-Paris}
SMOKE_OUT=$(curl -s --max-time 120 "http://127.0.0.1:${PROXY_PORT}/v1/completions" -H "Content-Type: application/json" -d "{\"model\":\"qwen3.6\",\"prompt\":\"${SMOKE_PROMPT}\",\"max_tokens\":16,\"temperature\":0}")
printf '%s\n' "$SMOKE_OUT" | head -c 400
echo
# ★ 内容判据（对应 pitfalls H2）：**只断言"有返回"会漏掉真 bug**。
printf '%s' "$SMOKE_OUT" | grep -q "$EXPECT_SUBSTR" || {
  echo "!! 冒烟内容不对：返回里不含 '$EXPECT_SUBSTR'（prompt: $SMOKE_PROMPT）"
  echo "   历史上这对应「KV 没传过去、D 在缺 state 解码」。**先别往下测精度。**" >&2
  exit 1
}
echo "  [OK] 冒烟内容正确（含 '$EXPECT_SUBSTR'）"

echo
echo
echo "提示：proxy 只是控制面，KV 数据不经过它。"
echo "      /reset_prefix_cache 在 vLLM 引擎上是 404，proxy 会回 500，属正常，可忽略。"

[ "${TRANSFER_FAIL:-0}" = 0 ] || { echo; echo "!! 上面的传输错误计数非 0 → 门禁未通过"; exit 1; }
