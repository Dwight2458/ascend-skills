#!/bin/bash
# 拉起 PD 分离的 P / D 两个引擎（MooncakeConnectorV1 + LoadBalance proxy）
#
# 参数口径见 references/pd-launch-params.md。这里只强调几个"漏了会导致现象对不上"的：
#   --prefix-match-unit 16 / --mamba-cache-mode align : hybrid Mamba 对齐现象所必需，不是可选优化
#   --compilation-config {"cudagraph_mode":"FULL_DECODE_ONLY"} : **默认开图模式（ACLGraph）**。
#       ★ 不要图省事用 --enforce-eager：① 明显更慢（Ascend decode 单步算得少，eager 下算子
#       下发/同步开销占比高）；② 更要紧 —— 若被测问题本身关于**图分发**（如 PR#17128 那类
#       "让被重分类的 decode 批次命中 FULL_DECODE_ONLY 图"），加它会**把被测路径整个抽掉**，
#       测出来的"没问题"没有意义。只有确认图本身有问题时才 ENFORCE_EAGER=1。
#   RECOMPUTE_SCHEDULER=1 : ★ **只有 D 节点（kv_consumer）能开**。开了它 D 才会在收到 KV 后
#       重算最后一个 prompt token。要验 MRv2 + PD + recompute_scheduler 那条路径时必须开
#       （不开，被测代码根本不执行，测了等于没测）。在 P 上设会被平台校验警告并强制关掉。
#   engine_id / kv_buffer_device / kv_parallel_size   : 显式写，便于日志对齐
#   VLLM_VERSION : ★ 不要沿用固定值 —— 先 grep 当前 checkout 实际按哪些版本分流再决定
#                  （见 SKILL.md 阶段 2「版本门控」；main 上实测已无需覆盖）

#
# 起之前先跑 10_gate_mooncake_te.py，确认传输引擎 ret=0。
source "$(dirname "$0")/00_env.sh"

SPEC=()
if [ "$ENABLE_MTP" = "1" ]; then
  SPEC=(--speculative-config "{\"method\":\"qwen3_5_mtp\",\"num_speculative_tokens\":${MTP_TOKENS},\"enforce_eager\":true}")
fi

COMMON=(
  --served-model-name qwen3.6
  --tensor-parallel-size "$TP"
  --trust-remote-code
  --seed 1024
  --max-model-len "${MAX_MODEL_LEN:-32768}"
  --max-num-batched-tokens "${MAX_NUM_BATCHED_TOKENS:-8192}"
  --max-num-seqs "${MAX_NUM_SEQS:-8}"
  --gpu-memory-utilization "${GPU_MEM_UTIL:-0.72}"
  --enable-prefix-caching
  --prefix-match-unit "${PREFIX_MATCH_UNIT:-16}"
  --mamba-cache-mode "${MAMBA_CACHE_MODE:-align}"
)

# 图模式 vs eager（★ 默认图模式；理由见文件头注释）
EAGER=(); COMPILE=()
if [ "${ENFORCE_EAGER:-0}" = "1" ]; then
  EAGER=(--enforce-eager)
else
  COMPILE=(--compilation-config "{\"cudagraph_mode\":\"${CUDAGRAPH_MODE:-FULL_DECODE_ONLY}\"}")
fi

# recompute_scheduler_enable：★ 只允许 D 节点。见文件头注释。
D_EXTRA=()
if [ "${RECOMPUTE_SCHEDULER:-0}" = "1" ]; then
  D_EXTRA=(--additional-config "{\"scheduler_config\":{\"recompute_scheduler_enable\":true}}")
fi

# 供日志/DRY_RUN 打印用（先算成变量，避免把 $( ) 套在带引号的 echo 里）
MODE_DESC="${CUDAGRAPH_MODE:-FULL_DECODE_ONLY}"
[ "${ENFORCE_EAGER:-0}" = "1" ] && MODE_DESC="eager（图关闭）"


kvcfg() {  # $1=role $2=kv_port $3=engine_id
  printf '{"kv_connector":"MooncakeConnectorV1","kv_buffer_device":"npu","kv_role":"%s","kv_parallel_size":1,"kv_port":"%s","engine_id":"%s","kv_connector_extra_config":{"prefill":{"dp_size":1,"tp_size":%s},"decode":{"dp_size":1,"tp_size":%s}}}' \
    "$1" "$2" "$3" "$TP" "$TP"
}

echo "=== PD 启动配置 (TAG=$TAG) ==="
echo "  归属(OWNER)=$OWNER  ← 服务进程会带这个工号（npu-smi / ps 可见）"
echo "  P: dev=$P_DEV TP=$TP port=$P_PORT kv=$P_KV role=kv_producer engine_id=0"
echo "  D: dev=$D_DEV TP=$TP port=$D_PORT kv=$D_KV role=kv_consumer engine_id=1"
echo "  proxy=$PROXY_PORT   MTP=$ENABLE_MTP(tokens=$MTP_TOKENS)   ModelRunner=$([ "$MR_V2" = 1 ] && echo V2 || echo V1)"
echo "  APC=on prefix_match_unit=${PREFIX_MATCH_UNIT:-16} mamba=${MAMBA_CACHE_MODE:-align}  cudagraph=${MODE_DESC}"

echo "  数据面: $VLLM_HOST_IP / $NIC    mooncake lib=$MOONCAKE_LIB"

P_LOG="$RUNDIR/prefill-$TAG.log"
D_LOG="$RUNDIR/decode-$TAG.log"

# ---------------------------------------------------------------------------
# 主 serve 进程的归属标记：进程内 setproctitle（不改命令行）
#
# 为什么不用 `exec -a`：vllm 是 shebang 脚本，`exec -a NAME vllm ...` 的名字会被内核重写掉；
# 换成 `exec -a NAME python <vllm 脚本> serve ...` 能让 argv0 生效，但实测在本环境
# **稳定导致 EngineCore 原生崩溃**（exit 255 + glibc `corrupted size vs. prev_size`），
# 连续三次复现，故不作为默认。改为在解释器启动时用 sitecustomize 调 setproctitle：
# 它同时改写 comm 与 cmdline，既能在 `ps -eo args` 看到，也不影响启动方式。
# ---------------------------------------------------------------------------
MAIN_MARK=${MAIN_MARK:-1}
SITE_DIR=$WORK_ROOT/.skill_site
if [ "$MAIN_MARK" = "1" ]; then
  mkdir -p "$SITE_DIR"
  cat > "$SITE_DIR/sitecustomize.py" <<'PY'
import os

_owner = os.environ.get("VLLM_OWNER")
_role = os.environ.get("VLLM_SERVE_ROLE")
if _owner and _role:
    try:
        import setproctitle

        setproctitle.setproctitle(f"{_owner}:{_role}")
    except Exception:
        pass
PY
  export PYTHONPATH="$SITE_DIR:${PYTHONPATH:-}"
fi

# 启动一个引擎。归属标记分两层（互补）：
#   * VLLM_PROCESS_NAME_PREFIX（在 00_env.sh 里导出）→ vLLM 自己命名的
#     EngineCore / Worker_TP* 进程名带工号。这两个进程持有显存，
#     所以**同事在 `npu-smi info` 的 "Process name" 列就能直接看到是谁**（最关键的一层）。
#   * MAIN_MARK=1（默认）→ 主 serve 进程用上面的 sitecustomize 打标，`ps -eo args` 可见。
#   * 参数用数组经 "$@" 传递，避免 --speculative-config / --kv-transfer-config 里的
#     引号与空格被拆开。
launch_engine() {  # $1=role(p/d) $2=devices $3=port $4=kv_config $5=log [extra args...]
  local role="$1" devs="$2" port="$3" kvcfg="$4" log="$5"
  shift 5                       # 其余参数是该引擎的额外 flag（如 D 的 --additional-config）
  local extra=( "$@" )

  local title="$OWNER:vllm-serve-$role"
  local args=( "$MODEL" "${COMMON[@]}" "${SPEC[@]}" "${EAGER[@]}" "${COMPILE[@]}" \
               ${extra[@]+"${extra[@]}"} \
               --host 0.0.0.0 --port "$port" --kv-transfer-config "$kvcfg" )

  if [ "${ARGV0_MARK:-0}" = "1" ]; then
    # 可选：让 argv0 也带工号（本环境实测会崩，仅保留给其它环境重测）
    local pybin vllmbin
    pybin=$(command -v python || command -v python3)
    vllmbin=$(command -v vllm)
    TITLE="$title" PY="$pybin" VB="$vllmbin" VLLM_SERVE_ROLE="vllm-serve-$role" \
      ASCEND_RT_VISIBLE_DEVICES="$devs" \
      nohup bash -c 'exec -a "$TITLE" "$PY" "$VB" serve "$@"' _ "${args[@]}" \
      > "$log" 2>&1 &
  else
    # ★ 默认分支**不用 exec -a**：`exec -a NAME vllm` 对 shebang 脚本无效（名字被内核重写），
    #   而 `exec -a NAME python <vllm 脚本>` 在本环境稳定崩溃。argv0 标记交给上面的 sitecustomize
    #   （PYTHONPATH 上的 sitecustomize.py 在解释器启动时改 comm/cmdline）。
    #   setsid + nohup：让进程脱离 docker exec 的会话，SSH/exec 断了引擎也不退。
    TITLE="$title" VLLM_SERVE_ROLE="vllm-serve-$role" \
      ASCEND_RT_VISIBLE_DEVICES="$devs" \
      setsid nohup vllm serve "${args[@]}" > "$log" 2>&1 &

  fi
  echo "  $role  pid=$!  title=$title  log=$log"
}

if [ "${DRY_RUN:-0}" = "1" ]; then
  echo
  echo "--- DRY_RUN: 将要执行的进程 A（Prefill）---"
  echo "TITLE=$OWNER:vllm-serve-p ASCEND_RT_VISIBLE_DEVICES=$P_DEV vllm serve $MODEL --host 0.0.0.0 --port $P_PORT ${COMMON[*]} ${SPEC[*]} ${EAGER[*]} ${COMPILE[*]} --kv-transfer-config $(kvcfg kv_producer "$P_KV" 0)"
  echo
  echo "--- DRY_RUN: 将要执行的进程 B（Decode）---"
  echo "TITLE=$OWNER:vllm-serve-d ASCEND_RT_VISIBLE_DEVICES=$D_DEV vllm serve $MODEL --host 0.0.0.0 --port $D_PORT ${COMMON[*]} ${SPEC[*]} ${EAGER[*]} ${COMPILE[*]} ${D_EXTRA[*]} --kv-transfer-config $(kvcfg kv_consumer "$D_KV" 1)"
  echo
  echo "  图模式: ${MODE_DESC}   recompute_scheduler(D)=${RECOMPUTE_SCHEDULER:-0}"

  echo
  echo "（去掉 DRY_RUN 即真正启动）"
  exit 0
fi

launch_engine p "$P_DEV" "$P_PORT" "$(kvcfg kv_producer "$P_KV" 0)" "$P_LOG"
sleep 8   # 错开启动，避免两个引擎同时抢设备初始化
# ★ D 节点才带 --additional-config（recompute scheduler）
launch_engine d "$D_DEV" "$D_PORT" "$(kvcfg kv_consumer "$D_KV" 1)" "$D_LOG" \
  ${D_EXTRA[@]+"${D_EXTRA[@]}"}


# 服务台账：追加一行，方便同事 `cat` 一下就知道谁在跑什么（约定，不是锁）
if [ -n "${LEDGER:-}" ]; then
  printf '%s\towner=%s\ttag=%s\tP(dev=%s,port=%s)\tD(dev=%s,port=%s)\tmodel=%s\tproxy=%s\tlog_dir=%s\n' \
    "$(date '+%F %T')" "$OWNER" "$TAG" "$P_DEV" "$P_PORT" "$D_DEV" "$D_PORT" "$MODEL" "$PROXY_PORT" "$RUNDIR" \
    >> "$LEDGER"
  echo "  已记入服务台账: $LEDGER"
fi

echo
echo "=== 同事侧如何确认归属 ==="
echo "  npu-smi info                 → Process name 列形如 ${OWNER}Owne / ${OWNER}Work"
echo "  ps -eo pid,comm,args         → 主进程 argv0 形如 ${OWNER}:vllm-serve-p|d（sitecustomize 打的）"

echo "  cat ${LEDGER:-<LEDGER>}       → 台账（谁、何时、哪些卡与端口）"
echo
echo "=== 就绪检查请用 31_wait_ready_pd.sh（会起 proxy 并冒烟）==="
