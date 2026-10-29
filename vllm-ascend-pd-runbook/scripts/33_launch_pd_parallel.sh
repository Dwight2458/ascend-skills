#!/bin/bash
# 阶段 3（容器内）：**并行**拉起两套 PD，用于 GPQA 的「关 MTP / 开 MTP」两轮同时跑。
#
# 资源划分（本机 16 个 die = 逻辑设备 0..15；每套 PD 需要 8 个：P 4 + D 4）：
#   甲：MTP 关  P=0,1,2,3   D=4,5,6,7    端口 P/D/proxy/kv = 18600/18700/18800/31400,31500
#   乙：MTP 开  P=8,9,10,11 D=12,13,14,15 端口 = 18610/18710/18810/31410,31510
# 两套的设备、端口、engine_id 全部不相交；数据面/HCCL 变量相同（同一台机器）。
#
# ★ GPU_MEM_UTIL 有意从 0.72 降到 0.55：
#   逻辑设备 1（card0 chip1）上有同事 z00940016 的进程占着 ~12.7GB。
#   0.55 × 64GB = 36GB，加上对方的 12.7GB ≈ 49GB，留 ~15GB 余量，
#   避免为了跑我们的测试去挤占同事的显存。精度测试对 KV 容量不敏感。
#
# 用法: bash 29_launch_pd_parallel.sh
set -u
# ★ 必须在 source 00_env.sh **之前**设：00_env.sh 里是 ${GPU_MEM_UTIL:-0.72}，
#   而 `:-` 只在变量未设时才取默认值 —— 放在 source 之后就改不动了（踩过一次）。
export GPU_MEM_UTIL=${GPU_MEM_UTIL:-0.55}
source "$(dirname "$0")/00_env.sh"

echo "=== 并行拉起两套 PD（$(date '+%F %T')）==="
echo "  GPU_MEM_UTIL=$GPU_MEM_UTIL（按同机他人进程的占用留余量）"

# ★ 全部参数化，不硬编码本次任务的设备号/端口/tag（技能的执行约定）
A_DEV=${A_DEV:-0,1,2,3};   A_DDEV=${A_DDEV:-4,5,6,7}
B_DEV=${B_DEV:-8,9,10,11}; B_DDEV=${B_DDEV:-12,13,14,15}
A_P=${A_P:-18600}; A_D=${A_D:-18700}; A_X=${A_X:-18800}; A_KP=${A_KP:-31400}; A_KD=${A_KD:-31500}
B_P=${B_P:-18610}; B_D=${B_D:-18710}; B_X=${B_X:-18810}; B_KP=${B_KP:-31410}; B_KD=${B_KD:-31510}
TAG_A=${TAG_A:-mtp0}; TAG_B=${TAG_B:-mtp1}
echo "  甲: P=$A_DEV D=$A_DDEV ports=$A_P/$A_D/$A_X kv=$A_KP/$A_KD tag=$TAG_A (MTP 关)"
echo "  乙: P=$B_DEV D=$B_DDEV ports=$B_P/$B_D/$B_X kv=$B_KP/$B_KD tag=$TAG_B (MTP 开)"
echo

echo "--- [甲] MTP 关 ---"
P_DEV=$A_DEV D_DEV=$A_DDEV \
P_PORT=$A_P D_PORT=$A_D PROXY_PORT=$A_X P_KV=$A_KP D_KV=$A_KD \
ENABLE_MTP=0 TAG=$TAG_A \
bash "$(dirname "$0")/30_launch_pd.sh"

echo
echo "--- [乙] MTP 开 ---"
P_DEV=$B_DEV D_DEV=$B_DDEV \
P_PORT=$B_P D_PORT=$B_D PROXY_PORT=$B_X P_KV=$B_KP D_KV=$B_KD \
ENABLE_MTP=1 MTP_TOKENS=1 TAG=$TAG_B \
bash "$(dirname "$0")/30_launch_pd.sh"

echo
echo "=== 两套都已启动。等就绪请跑："
echo "    TAGS_A=$TAG_A TAGS_B=$TAG_B \\"
echo "      PORTS_A=$A_P,$A_D,$A_X PORTS_B=$B_P,$B_D,$B_X bash 34_wait_ready_parallel.sh ==="
