#!/bin/bash
# ============================================================================
# 统一参数文件：其余脚本 source 它。所有值都来自「本次任务」，不要沿用上一次的。
#
# 用法（推荐：把值写进一个 env 文件，用 set -a 让它自动导出）：
#   set -a; . run.env; set +a
#   bash 30_launch_pd.sh
#
# ★ 重要约定：文件末尾有一整块 `export`，凡是"vllm/worker 运行时要读"的变量
#   都必须 export。只做 shell 赋值子进程看不到，症状往往很隐蔽——例如
#   VLLM_VERSION 没导出会表现为 worker 抛
#     AttributeError: type object 'EagleModelMixin' has no attribute 'AUX_HIDDEN_STATE_KEY'
#   而 VLLM_USE_V2_MODEL_RUNNER 没导出则表现为"换了 runner 却看不出区别"。
#   只有纯用于拼命令的变量（端口号、设备号、TAG 等）才允许不导出。
# ============================================================================

# ---- 容器与路径 ----
: "${CONTAINER:?需要设置 CONTAINER（already-running 容器名）}"
: "${WORK_ROOT:?需要设置 WORK_ROOT（如 /mnt/share/<user>/qwen-pd）}"
: "${MODEL:?需要设置 MODEL（容器内权重目录）}"
: "${SRC_VLLM:?需要设置 SRC_VLLM（vLLM 源码目录）}"
: "${SRC_ASCEND:?需要设置 SRC_ASCEND（vLLM-Ascend 源码目录）}"
: "${ASCEND_WORKDIR:?需要设置 ASCEND_WORKDIR（容器内构建/运行目录）}"

# ---- 数据面网络（★ 不要用管理网；见 references/pd-launch-params.md）----
: "${VLLM_HOST_IP:?需要设置 VLLM_HOST_IP（数据面 IP，如 172.27.x.y）}"
: "${NIC:?需要设置 NIC（数据面网卡，如 data0.172）}"

# ---- 并行与设备（★ 本次任务的值，不要照抄）----
TP=${TP:-4}
P_DEV=${P_DEV:-0,1,2,3}
D_DEV=${D_DEV:-4,5,6,7}

# ---- 端口（起服务前用 ss -ltn 确认未被占用；--net=host 下全机共享）----
P_PORT=${P_PORT:-18100}
D_PORT=${D_PORT:-18200}
PROXY_PORT=${PROXY_PORT:-18400}
P_KV=${P_KV:-31000}
D_KV=${D_KV:-31100}

# ---- 开关 ----
MR_V2=${MR_V2:-1}              # 1=ModelRunner V2, 0=ModelRunner V1（换 runner 是有效对照）
ENABLE_MTP=${ENABLE_MTP:-1}
MTP_TOKENS=${MTP_TOKENS:-1}
PREFIX_MATCH_UNIT=${PREFIX_MATCH_UNIT:-16}   # hybrid Mamba 对齐现象所必需
MAMBA_CACHE_MODE=${MAMBA_CACHE_MODE:-align}
MAX_MODEL_LEN=${MAX_MODEL_LEN:-32768}
MAX_NUM_BATCHED_TOKENS=${MAX_NUM_BATCHED_TOKENS:-8192}
MAX_NUM_SEQS=${MAX_NUM_SEQS:-8}
GPU_MEM_UTIL=${GPU_MEM_UTIL:-0.72}
TAG=${TAG:-pd}                 # 本次运行的标签，决定日志/结果文件名

# ---- 归属标记（★ 规则：服务进程必须能看出是谁在用机器）----
# 同机多人的场景下，光把工号写进容器名不够——同事更常看的是 ps 和 npu-smi。
# 三层一起打，覆盖不同观察面（详见 references/process-ownership.md）：
#   1) 容器名          → docker ps
#   2) VLLM_PROCESS_NAME_PREFIX → vLLM 的 EngineCore/Worker 进程名 → **npu-smi info** 的进程名列
#   3) 解释器启动时 setproctitle（在 30_launch_pd.sh 里做，走 PYTHONPATH 上的
#      sitecustomize）→ 主 serve 进程的 argv[0] → ps -eo args
#      ★ 不要用 exec -a：`vllm` 是 shebang 脚本，名字会被内核重写（无效）；改成
#        `exec -a NAME python <vllm 脚本>` 虽能让 argv0 生效，但本环境实测**稳定崩溃**
#        （exit 255 + glibc 堆损坏，三次复现）。见 SKILL.md 阶段 3 / references/process-ownership.md。

: "${OWNER:?需要设置 OWNER（你的工号，如 b00934843）——服务进程要能看出归属}"

# ---- 常用派生量（纯 shell，不导出）----
RUNDIR=$WORK_ROOT/run
LOGDIR=$WORK_ROOT/logs
RESULTDIR=$WORK_ROOT/results
mkdir -p "$RUNDIR" "$LOGDIR" "$RESULTDIR" "$WORK_ROOT/wheels"

# ---- CANN 环境（docker exec 不走 entrypoint，需手动 source）----
# 注意：CANN/ATB 的 set_env.sh 会引用未定义变量，必须临时关掉 set -u
set +u
for f in /usr/local/Ascend/ascend-toolkit/set_env.sh \
         /usr/local/Ascend/cann-*/share/info/ascendnpu-ir/bin/set_env.sh; do
  [ -f "$f" ] && source "$f"
done
[ -f /usr/local/Ascend/nnal/atb/set_env.sh ] && \
  source /usr/local/Ascend/nnal/atb/set_env.sh --cxx_abi="${ATB_CXX_ABI:-1}"
set -u

# ============================================================================
# 以下全部 export —— 这些是 vllm/worker 运行时要读的环境
# ============================================================================

# ---- 通信/数据面（★ 不要指向管理网）----
export VLLM_HOST_IP
export HCCL_IF_IP=$VLLM_HOST_IP
export HCCL_SOCKET_IFNAME=$NIC
export GLOO_SOCKET_IFNAME=$NIC
export TP_SOCKET_IFNAME=$NIC
# ★ 不要设 true：会让 HCCL 放弃超节点 UB，回退到可能已 DOWN 的 NPU RoCE 口
export HCCL_INTER_HCCS_DISABLE=${HCCL_INTER_HCCS_DISABLE:-false}
export HCCL_OP_EXPANSION_MODE=AIV
export HCCL_BUFFSIZE=${HCCL_BUFFSIZE:-1024}
export HCCL_CONNECT_TIMEOUT=${HCCL_CONNECT_TIMEOUT:-1200}
export HCCL_EXEC_TIMEOUT=${HCCL_EXEC_TIMEOUT:-1200}
export PYTORCH_NPU_ALLOC_CONF=${PYTORCH_NPU_ALLOC_CONF:-expandable_segments:True}

# ---- vLLM ----
export VLLM_USE_V2_MODEL_RUNNER=$MR_V2
# ★ VLLM_VERSION：**不要沿用固定值**。ascend 用 vllm_version_is("x.y.z") 做严格相等比较，
#   要不要覆盖取决于「当前 checkout 实际按哪些版本分流」+「构建出来的 public 段」：
#     grep -rho 'vllm_version_is("[^"]*"' <ascend>/vllm_ascend --include=*.py | sort | uniq -c
#     python -c "import vllm;from packaging.version import Version;print(Version(vllm.__version__).public)"
#   2026-09-24 实测：vllm-ascend main 里的 0.29.0 门控已被上游删除（只剩测试里的 3 处），
#   构建出的 public 段正好是 0.30.0 —— **根本不需要覆盖**；盲目设 0.29.0 会在真有门控时
#   把代码带进错误的 release 分支。见 SKILL.md 阶段 2「版本门控」。只有用户显式设了才导出：
if [ -n "${VLLM_VERSION:-}" ]; then export VLLM_VERSION; fi

export VLLM_ENGINE_READY_TIMEOUT_S=${VLLM_ENGINE_READY_TIMEOUT_S:-3600}
export VLLM_EXECUTE_MODEL_TIMEOUT_SECONDS=${VLLM_EXECUTE_MODEL_TIMEOUT_SECONDS:-30000}
export OMP_PROC_BIND=false
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-10}
export PYTHONHASHSEED=0
# ★ 不要 LD_PRELOAD jemalloc（PD 场景与 mooncake 可能冲突）

# ---- 进程归属标记（工号）----
# vLLM 的 set_process_title() 会写成 "<prefix>::<name>"，而 prefix 取自这个环境变量
# （vllm/utils/system_utils.py: prefix = envs.VLLM_PROCESS_NAME_PREFIX，默认 "VLLM"）。
# 改了它，EngineCore / Worker_TP* 的进程名就带工号 —— 这两个进程持有 NPU 显存，
# 所以同事在 `npu-smi info` 的 "Process name" 列就能直接看到是谁。
# 注意 comm 会被截断到 15 字符（实测显示为 b00934843Owne），工号在前所以不受影响。
export VLLM_PROCESS_NAME_PREFIX=$OWNER
# 兜底标记：没改名成功的辅助进程（resource_tracker 等）也能靠它被识别。
export VLLM_OWNER=$OWNER
# 服务台账：同事 `cat` 一下就知道当前谁在跑什么（追加式，不是锁，只是约定）
export LEDGER=${LEDGER:-$WORK_ROOT/running-services.txt}

# ---- Mooncake 动态库路径（TE 在 initialize 时 dlopen，缺了只会得到无细节的 ret=-1）----
MOONCAKE_LIB=$(python -c "import mooncake,os;print(os.path.dirname(mooncake.__file__))" 2>/dev/null | tail -1)
if [ -n "${MOONCAKE_LIB:-}" ]; then
  export LD_LIBRARY_PATH="$MOONCAKE_LIB:${LD_LIBRARY_PATH:-}"
else
  echo "[00_env] 警告：未找到 mooncake 包（PD 场景必需）" >&2
fi
