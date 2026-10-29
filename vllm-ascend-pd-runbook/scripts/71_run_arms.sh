#!/bin/bash
# 一个 pmu 轮次内的全部 arm（在装了 ais_bench 的容器里跑；该容器同时有 vllm CLI）
#
# 顺序（先跑与历史 pmu 表同口径的 prefix_repetition，再跑真实数据集）：
#   prep         : vllm bench serve prefix_repetition 3200/128/32req —— 与历史表直接可比
#   gpqa_shared  : GPQA Diamond + 共享 3200 前缀（2 pass：cold→warm）
#   gpqa_unique  : GPQA Diamond + 每请求不同 3200 前缀（低命中对照）
#   gsm8k_shared : GSM8K 100 + 共享 3200 前缀（2 pass；N=100 与 300 同形状，命中率与 N 无关）
#   gsm8k_unique : GSM8K 100 + 每请求不同 3200 前缀（低命中对照）
#
# 各 arm 之间**不重启服务**；每个 pmu 轮次开工前由 70_sweep_pmu.sh 重启引擎，
# 所以每轮的第一个 pass 是真正的"缓存为空"，冷启动口径不依赖 /reset_prefix_cache
# （vLLM 引擎上该端点是 404）。每个 arm 的 pass1/pass2 也顺带给出 cold/warm 对照。
#
# 断点续跑：结果文件已存在且非空则跳过该 arm（FORCE=1 强制重跑）。
#
# 用法: TAG=pmu16 PMU=16 bash 71_run_arms.sh
#       TAG=pmu16 PMU=16 ARMS=prep,gpqa_shared bash 71_run_arms.sh
set -u

ROOT=${ROOT:-/mnt/share/b00934843/qwen36-apc-pd}
PJ=$ROOT/scripts
CFG=$ROOT/aisbench_cfg
RES=$ROOT/results/sweep
RUNS=$ROOT/aisbench_runs
TAG=${TAG:?需要 TAG}
PMU=${PMU:?需要 PMU}
P_PORT=${P_PORT:-18100}
D_PORT=${D_PORT:-18200}
PROXY_PORT=${PROXY_PORT:-18400}
TOKENIZER=${TOKENIZER:-/mnt/weight/Qwen3.6-35B-A3B}
ARMS=${ARMS:-prep,gpqa_shared,gpqa_unique,gsm8k_shared,gsm8k_unique}
FORCE=${FORCE:-}
PY=${PY:-python}

mkdir -p "$RES" "$RUNS"

has() { case ",$ARMS," in *",$1,"*) return 0;; *) return 1;; esac; }
done_ok() { [ -s "$1" ] && [ -z "$FORCE" ]; }

arm_prep() {
  local out=$RES/$TAG-prep/summary.json
  if done_ok "$out"; then echo "  跳过 prep（已有结果）"; return 0; fi
  echo "  -> prep (prefix_repetition 3200/128/32req conc8, 3200 前缀)"
  RESULT_DIR=$RES HF_HUB_OFFLINE=1 $PY $PJ/21_prefix_bench.py \
    --tag "$TAG-prep" --port "$PROXY_PORT" --p-port "$P_PORT" --d-port "$D_PORT" \
    --tokenizer-path "$TOKENIZER" --num-prompts 32 --prefix-len 3200 --suffix-len 128 \
    --num-prefixes 1 --output-len 32 --max-concurrency 8 2>&1 | tail -25 | sed 's/^/     /'
}

arm_ais() {  # $1=arm名 $2=model-abbr $3=dataset-abbr $4=passes $5=rescore $6=n-req
  local arm=$1 m=$2 d=$3 p=$4 rs=$5 nq=$6
  local out=$RES/$TAG/$arm.json
  if done_ok "$out"; then echo "  跳过 $arm（已有结果）"; return 0; fi
  echo "  -> $arm  (model=$m dataset=$d passes=$p n=$nq)"
  $PY $PJ/62_run_arm.py \
    --tag "$TAG" --arm "$arm" --model-abbr "$m" --dataset-abbr "$d" \
    --config-dir "$CFG" --work-dir "$RUNS/$TAG/$arm" \
    --out-root "$RES" --passes "$p" --p-port "$P_PORT" --d-port "$D_PORT" \
    --cwd "$ROOT" --rescore "$rs" --n-req "$nq" 2>&1 \
    | grep -E ">>>|local=|错误样例|精度|样本数|RESCORE|记录已写入" | sed 's/^/     /'
}

# 扫描轮的 GPQA 用哪套模型预算：默认关思考+cap256（命中量化与输出长度无关，省时）。
GM=${GPQA_MODEL:-vllm-acc-nothink}

echo "=== [$TAG] arm 序列（ARMS=$ARMS, GPQA模型=$GM）==="
if has prep;        then arm_prep; fi
if has gpqa_shared; then arm_ais gpqa_n32_shared3200 "$GM" GPQA_n32_shared 2 "$PJ/63_score_gpqa.py" 32; fi
if has gpqa_unique; then arm_ais gpqa_n32_unique3200 "$GM" GPQA_n32_unique 1 "$PJ/63_score_gpqa.py" 32; fi
if has gpqa_none;   then arm_ais gpqa_n32_none       "$GM" GPQA_n32_none   1 "$PJ/63_score_gpqa.py" 32; fi
# 正式精度（全量 198）：单独一轮跑，TAG=acc ARMS=gpqaacc_shared,gpqaacc_unique,gpqaacc_none
#   GPQA_MODEL=vllm-acc-not1024 ← 实测关思考时也要 ~1024 输出预算才写得完推导
#   （cap256 时 5/12 抽不到答案、精度 16.67%，不可用）
if has gpqaacc_shared; then arm_ais gpqa_acc_shared3200 "$GM" GPQA_diamond_shared3200 1 "$PJ/63_score_gpqa.py" 198; fi
if has gpqaacc_unique; then arm_ais gpqa_acc_unique3200 "$GM" GPQA_diamond_unique3200 1 "$PJ/63_score_gpqa.py" 198; fi
if has gpqaacc_none;   then arm_ais gpqa_acc_none       "$GM" GPQA_diamond_none       1 "$PJ/63_score_gpqa.py" 198; fi
if has gsm8k_shared; then arm_ais gsm8k_shared3200 vllm-acc-gsm8k GSM8K_100_shared3200 2 "$PJ/31_rescore_gsm8k.py" 100; fi
if has gsm8k_unique; then arm_ais gsm8k_unique3200 vllm-acc-gsm8k GSM8K_100_unique3200 1 "$PJ/31_rescore_gsm8k.py" 100; fi
echo "=== [$TAG] arm 序列完成 ==="
