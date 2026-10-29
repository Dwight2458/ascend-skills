#!/bin/bash
# 门禁 4（并行版）：两套 PD **并发**等就绪 → 各起自己的 proxy → 各冒烟**并断言内容** →
# 自检传输错误为 0。硬性失败会 exit 非 0。
#
# 为什么要有这一版：串行等两轮会把"并行起服务"省下的时间还回去（本次实测：并行时
# 两套 launch → ready ≤ 5 分钟；串行就是 2 倍）。见 SKILL.md 阶段 3「同机并行跑两套 PD」。
#
# ★ 断言纪律（对应 pitfalls H2）：**只断言"有返回"会漏掉真 bug**。
#   本次实测有一套配置 HTTP 200、启动完成、传输已装、network port is down=0，
#   但输出是乱码（`The capital of France is` → 一段不相关的英文），
#   现有行为判据全部通过。所以这里必须断言**内容**，并断言传输错误计数为 0。
#
# 用法（默认值对应 33_launch_pd_parallel.sh 的两套划分，可覆盖）:
#   bash 34_wait_ready_parallel.sh
#   TAGS_A=myA TAGS_B=myB PORTS_A=18600,18700,18800 PORTS_B=... bash 34_wait_ready_parallel.sh
set -u
source "$(dirname "$0")/00_env.sh"

TAGS_A=${TAGS_A:-gpqa-mtp0}
TAGS_B=${TAGS_B:-gpqa-mtp1}
PORTS_A=${PORTS_A:-18600,18700,18800}      # P,D,proxy
PORTS_B=${PORTS_B:-18610,18710,18810}
EXPECT_SUBSTR=${EXPECT_SUBSTR:-Paris}      # 冒烟断言：这条 prompt 的正确答案应含它
SMOKE_PROMPT=${SMOKE_PROMPT:-The capital of France is}

wait_one() {   # $1=TAG $2=P_PORT $3=D_PORT $4=PROXY_PORT
  local tag=$1 p=$2 d=$3 x=$4
  echo "=== [$tag] 等就绪（P=$p D=$d proxy=$x）==="
  P_PORT=$p D_PORT=$d PROXY_PORT=$x TAG=$tag bash "$(dirname "$0")/31_wait_ready_pd.sh" \
    > "$LOGDIR/waitready-$tag.log" 2>&1
  local rc=$?
  echo "  [$tag] 门禁退出码=$rc   详情: $LOGDIR/waitready-$tag.log"
  grep -E "\[OK\]|\[FAIL\]" "$LOGDIR/waitready-$tag.log" | sed 's/^/    /'
}

IFS=, read -r A_P A_D A_X <<< "$PORTS_A"
IFS=, read -r B_P B_D B_X <<< "$PORTS_B"

echo "★ 两套**并发**等待（串行等两轮就把并行省的时间还回去了）"
wait_one "$TAGS_A" "$A_P" "$A_D" "$A_X" &
WA=$!
wait_one "$TAGS_B" "$B_P" "$B_D" "$B_X" &
WB=$!
wait $WA; RA=$?
wait $WB; RB=$?
echo
echo "=== 就绪结果：[$TAGS_A]=$RA  [$TAGS_B]=$RB （0 为通过）==="

FAIL=0
[ "$RA" -eq 0 ] || FAIL=1
[ "$RB" -eq 0 ] || FAIL=1

echo
echo "=== ★ 冒烟内容断言（期望每套的输出都含 '$EXPECT_SUBSTR'；prompt: $SMOKE_PROMPT）==="
for tag in "$TAGS_A" "$TAGS_B"; do
  txt=$(grep -o '"text": "[^"]*"' "$LOGDIR/waitready-$tag.log" 2>/dev/null | head -1)
  printf '  [%-14s] %s\n' "$tag" "${txt:-<没抓到冒烟输出>}"
  if ! printf '%s' "$txt" | grep -q "$EXPECT_SUBSTR"; then
    echo "    !! 内容不对：不含 '$EXPECT_SUBSTR' —— 别往下测（历史上这对应「KV 没传过去、D 在缺 state 解码」）"
    FAIL=1
  fi
done

echo
echo "=== ★ 传输错误自检（两套的 D 日志都必须为 0）==="
for t in decode-"$TAGS_A" decode-"$TAGS_B"; do
  # ★ 不要写 `u=$(grep -c PAT "$f" || echo 0)`：grep -c 无命中时会打印 0 并以 1 退出，
  #   `|| echo 0` 会再追加一个 0 → 变量变成两行的 "0\n0"，`[ "$u" = 0 ]` 永不成立 → 假失败。
  u=$(grep -c 'not enough values to unpack' "$RUNDIR/$t.log" 2>/dev/null) || u=0
  f=$(grep -c 'Failed to transfer KV cache' "$RUNDIR/$t.log" 2>/dev/null) || f=0
  printf '  %-24s unpack=%s  failed=%s\n' "$t" "$u" "$f"
  [ "$u" = 0 ] && [ "$f" = 0 ] || { echo "    !! KV 传输有失败记录"; FAIL=1; }
done

echo
if [ "$FAIL" -eq 0 ]; then
  echo "=== 门禁 4（并行）通过：两套都可测 ==="
else
  echo "=== 门禁 4（并行）**未**通过：见上面 !! 行；先解决再测 ==="
fi
exit "$FAIL"
