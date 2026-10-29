#!/bin/bash
# pmu 扫描编排：对 PMU_LIST 里每个值，重启一次 PD 引擎（→ 缓存为空 → 真 cold），
# 然后跑 71_run_arms.sh 里的全部 arm。
#
# 为什么每个 pmu 都要重启：`--prefix-match-unit` 是**启动参数**，改它只能重启；
# 而且重启顺带给出"缓存为空"的冷启动口径，不需要 /reset_prefix_cache（引擎上是 404）。
#
# 断点续跑：某轮的全部 arm 结果文件都已存在则整轮跳过（FORCE=1 强制重跑）。
# 某轮失败不中断整个扫描，记录 FAILED 后继续下一个 pmu（长跑要能扛住单点失败）。
#
# 用法（在 A3-3 宿主上跑）:
#   nohup bash 70_sweep_pmu.sh > /mnt/share/b00934843/qwen36-apc-pd/logs/sweep.out 2>&1 &
#   PMU_LIST="16 512" ARMS=prep,gpqa_shared bash 70_sweep_pmu.sh   # 只跑部分
set -u

ROOT=${ROOT:-/mnt/share/b00934843/qwen36-apc-pd}
SK=$ROOT/skillrun            # skill 脚本：00_env.sh / 30_launch_pd.sh / 31_wait_ready_pd.sh
PJ=$ROOT/scripts
RES=$ROOT/results/sweep
LOGS=$ROOT/logs
ENV_TMPL=${ENV_TMPL:-$ROOT/skillrun/run-pmu512.env}
ENG=${ENG:-dev-vllm-qwen-b00934843}   # 引擎容器（带工号标记）
AIS=${AIS:-dev-b00934843}             # AISBench 容器（同时有 vllm CLI）
OWNER=${OWNER:-b00934843}
PMU_LIST=${PMU_LIST:-"16 64 256 512 1024"}
ARMS=${ARMS:-prep,gpqa_shared,gpqa_unique,gsm8k_shared,gsm8k_unique}
FORCE=${FORCE:-}
STOP_TIMEOUT=${STOP_TIMEOUT:-300}
KILL_AFTER=${KILL_AFTER:-60}   # SIGTERM 超过这么久还没退，就升级 SIGKILL

mkdir -p "$RES" "$LOGS"

log() { echo "[$(date '+%m-%d %H:%M:%S')] $*"; }

# ---------- 仅停自己的进程（按工号标记），绝不动别人的容器/进程 ----------
stop_mine() {
  log "停止本轮引擎（只杀带 $OWNER 标记的进程）"
  # 用 [x] 包住首字符，避免 pkill 的 pattern 命中自己的 shell 命令行（踩过）
  # 括号技巧：pattern 的首字符用 [x] 包住，这样 pattern 本身不会命中
  # "正在执行 pkill 的那个 shell"（它的命令行里含有这段 pattern 文本）。
  # ★ 踩过：写成 "[b]$OWNER" 会展开成 "[b]b00934843"（多了一个 b），
  #   正则变成匹配 "bb00934843" → 一个进程都杀不掉，还误判成"已无残留"。
  local pat="[${OWNER:0:1}]${OWNER:1}"
  docker exec "$ENG" bash -lc \
    "pkill -f '${pat}:vllm-serve' 2>/dev/null; pkill -f '${pat}::' 2>/dev/null; \
     pkill -f '[l]oad_balance_proxy_server_example.py' 2>/dev/null; true"
  # ★ 残留判定必须用**带冒号**的窄 pattern（`b00934843:` / `b00934843::`）：
  #   工作目录是 /mnt/share/<工号>/...，用宽 pattern 会把"命令行里含工号路径"的
  #   docker exec 包装进程也数进来 —— 那些包装进程会一直活着，于是永远判"有残留"，
  #   整轮被误判失败。踩过：精度轮就是这么被拦下来的。
  local npat="[${OWNER:0:1}]${OWNER:1}:"
  local t=0 n="?"
  while [ $t -lt "$STOP_TIMEOUT" ]; do
    n=$(docker exec "$ENG" bash -lc "pgrep -f '$npat' | wc -l" 2>/dev/null | tr -d " \r")
    [ "${n:-0}" = "0" ] && break
    # ★ SIGTERM 收不干净就升级为 SIGKILL。踩过：PD 的 D 引擎在 EngineCore 变成
    #   僵尸（defunct）后，API server 会卡在 shutdown 路径、对 SIGTERM 无反应，
    #   于是"等残留"永远等不到 0，整轮被误判失败。
    if [ $t -ge "$KILL_AFTER" ]; then
      docker exec "$ENG" bash -lc "pkill -9 -f '$npat' 2>/dev/null; true"
    fi
    sleep 5; t=$((t + 5))
  done
  log "  等待 ${t}s 后剩余带标记进程=${n:-?}"
  local npun
  npun=$(docker exec "$ENG" bash -lc \
    "npu-smi info 2>/dev/null | sed -n '/Process name/,\$p' | grep -c $OWNER" \
    2>/dev/null | tr -d " \r")
  log "  npu-smi 中带工号的行数: ${npun:-?}"
  if [ "${n:-1}" != "0" ]; then
    log "!! 仍有 ${n} 个带标记进程未退出，本轮放弃（避免两个引擎抢同一批卡）"
    return 1
  fi
  return 0
}

# ---------- 生成本轮 env 文件（其余变量与已验证的 pmu512 完全一致）----------
write_env() {  # $1=pmu
  local pmu=$1 dst=$ROOT/run-pmu$1.env
  sed -e "s/^export PREFIX_MATCH_UNIT=.*/export PREFIX_MATCH_UNIT=$pmu/" \
      -e "s/^export TAG=.*/export TAG=pmu$pmu/" \
      "$ENV_TMPL" > "$dst"
  # 自检：只有这两行不同
  if [ "$(diff <(grep -v -e '^export PREFIX_MATCH_UNIT' -e '^export TAG' "$ENV_TMPL") \
             <(grep -v -e '^export PREFIX_MATCH_UNIT' -e '^export TAG' "$dst") | wc -l)" != "0" ]; then
    log "!! env 模板替换越界，请检查 $dst"; return 1
  fi
  grep -E "^export (PREFIX_MATCH_UNIT|TAG|MR_V2|ENABLE_MTP)=" "$dst" | while read -r l; do log "  $l"; done
  return 0
}

launch_engine() {  # $1=pmu
  local pmu=$1 tag=pmu$1
  log "启动 P/D（pmu=$pmu, TAG=$tag）"
  docker exec -d "$ENG" bash -lc \
    "set -a; . $ROOT/run-$tag.env; set +a; bash $SK/30_launch_pd.sh > $LOGS/launch-$tag.out 2>&1 </dev/null"
  sleep 5
  tail -12 "$LOGS/launch-$tag.out" 2>/dev/null | sed 's/^/     /' || true
}

wait_and_proxy() {  # $1=pmu
  local pmu=$1 tag=pmu$1
  log "等待就绪 + 起 proxy + 冒烟"
  docker exec "$ENG" bash -lc \
    "set -a; . $ROOT/run-$tag.env; set +a; bash $SK/31_wait_ready_pd.sh" \
    > "$LOGS/ready-$tag.out" 2>&1
  local rc=$?
  grep -E "\[OK\]|\[FAIL\]|冒烟|归属|台账|错误|Error" "$LOGS/ready-$tag.out" | head -20 | sed 's/^/     /'
  return $rc
}

round_done() {  # $1=pmu：该轮所有 arm 结果都在则跳过
  [ -n "$FORCE" ] && return 1
  local tag=pmu$1
  case ",$ARMS," in *",prep,"*)        [ -s "$RES/$tag-prep/summary.json" ] || return 1;; esac
  case ",$ARMS," in *",gpqa_shared,"*) [ -s "$RES/$tag/gpqa_n32_shared3200.json" ] || return 1;; esac
  case ",$ARMS," in *",gpqa_unique,"*) [ -s "$RES/$tag/gpqa_n32_unique3200.json" ] || return 1;; esac
  case ",$ARMS," in *",gpqa_none,"*)   [ -s "$RES/$tag/gpqa_n32_none.json" ] || return 1;; esac
  case ",$ARMS," in *",gsm8k_shared,"*) [ -s "$RES/$tag/gsm8k_shared3200.json" ] || return 1;; esac
  case ",$ARMS," in *",gsm8k_unique,"*) [ -s "$RES/$tag/gsm8k_unique3200.json" ] || return 1;; esac
  return 0
}

res_file_for_arm() {  # $1=arm key → 该 arm 的结果文件（用于断点续跑的"是否已完成"判断）
  case "$1" in
    prep)             echo "$RES/$TAGNAME-prep/summary.json";;
    gpqa_shared)      echo "$RES/$TAGNAME/gpqa_n32_shared3200.json";;
    gpqa_unique)      echo "$RES/$TAGNAME/gpqa_n32_unique3200.json";;
    gpqa_none)        echo "$RES/$TAGNAME/gpqa_n32_none.json";;
    gpqaacc_shared)   echo "$RES/$TAGNAME/gpqa_acc_shared3200.json";;
    gpqaacc_unique)   echo "$RES/$TAGNAME/gpqa_acc_unique3200.json";;
    gpqaacc_none)     echo "$RES/$TAGNAME/gpqa_acc_none.json";;
    gsm8k_shared)     echo "$RES/$TAGNAME/gsm8k_shared3200.json";;
    gsm8k_unique)     echo "$RES/$TAGNAME/gsm8k_unique3200.json";;
    *)                echo "$RES/$TAGNAME/$1.json";;
  esac
}

round_done() {  # 本轮所有请求的 arm 结果都在则跳过
  [ -n "$FORCE" ] && return 1
  local a f
  for a in ${ARMS//,/ }; do
    f=$(res_file_for_arm "$a")
    [ -s "$f" ] || return 1
  done
  return 0
}

run_round() {  # $1=pmu
  local pmu=$1 tag=$TAGNAME
  log "=========== 轮次 $tag（pmu=$pmu）开始 ==========="
  if round_done; then log "本轮结果齐全，跳过（FORCE=1 可强制重跑）"; return 0; fi
  stop_mine        || { log "!! 停止失败，跳过本轮"; return 1; }
  write_env "$pmu" || return 1
  launch_engine "$pmu" || return 1
  if ! wait_and_proxy "$pmu"; then
    log "!! $tag 引擎未就绪，跳过本轮（日志 $LOGS/ready-$tag.out）"
    return 1
  fi
  docker exec "$AIS" bash -lc \
    "cd $ROOT && TAG=$tag PMU=$pmu ARMS=$ARMS FORCE=$FORCE GPQA_MODEL=${GPQA_MODEL:-} \
     bash $PJ/71_run_arms.sh" \
    2>&1 | tee "$LOGS/arms-$tag.out" | sed 's/^/     /'
  log "=========== 轮次 $tag 结束 ==========="
}

for pmu in $PMU_LIST; do
  # TAG_NAME 不指定时按 pmu 命名；正式精度轮用 TAG_NAME=acc16 之类，避免覆盖扫描结果
  TAGNAME=${TAG_NAME:-pmu$pmu}
  if ! run_round "$pmu"; then
    echo "FAILED tag=$TAGNAME pmu=$pmu $(date '+%F %T')" >> "$LOGS/sweep-failures.txt"
  fi
done

log "扫描结束。失败记录："; cat "$LOGS/sweep-failures.txt" 2>/dev/null || echo "  （无）"
log "结果目录：$RES"
