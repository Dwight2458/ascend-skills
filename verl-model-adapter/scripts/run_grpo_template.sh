#!/usr/bin/env bash
# =============================================================================
# General GRPO Training Script Template
# =============================================================================
# This script provides a template for running GRPO (Group Relative Policy Optimization)
# training with vLLM (for inference/rollout) and FSDP (for training) on Ascend NPU.
#
# Usage:
#   ./run_grpo_template.sh <nproc_per_node> <save_path> <model_path> [extra_configs...]
#
# Examples:
#   # Basic GRPO training with Qwen3-8B
#   ./run_grpo_template.sh 8 ./checkpoints Qwen/Qwen3-8B
#
#   # With custom data paths
#   TRAIN_FILES=~/data/gsm8k/train.parquet \
#   VAL_FILES=~/data/gsm8k/test.parquet \
#   ./run_grpo_template.sh 8 ./checkpoints Qwen/Qwen3-8B
#
#   # Multi-node training
#   NNODES=2 NODE_RANK=0 MASTER_ADDR=192.168.1.1 \
#   ./run_grpo_template.sh 8 ./checkpoints Qwen/Qwen3-32B
# =============================================================================

set -xeuo pipefail

# =============================================================================
# Argument Parsing
# =============================================================================
if [ "$#" -lt 3 ]; then
    echo "Usage: $0 <nproc_per_node> <save_path> <model_path> [other_configs...]"
    echo ""
    echo "Arguments:"
    echo "  nproc_per_node   Number of GPUs/NPUs per node"
    echo "  save_path        Path to save checkpoints"
    echo "  model_path       HuggingFace model path or local model directory"
    echo ""
    echo "Environment Variables:"
    echo "  NNODES           Number of nodes (default: 1)"
    echo "  NODE_RANK        Current node rank (default: 0)"
    echo "  MASTER_ADDR      Master address (default: localhost)"
    echo "  MASTER_PORT      Master port (default: 29500)"
    echo "  TRAIN_FILES      Training data path (default: ~/data/gsm8k/train.parquet)"
    echo "  VAL_FILES        Validation data path (default: none)"
    echo "  GPU_MEM_UTIL     vLLM GPU memory utilization (default: 0.6)"
    echo "  TP_SIZE          Tensor parallelism for inference (default: 2)"
    echo "  N_ROLLOUTS       Number of responses per prompt (default: 5)"
    echo "  MICRO_BATCH      Micro batch size (default: 32)"
    echo "  TRAIN_BATCH      Global batch size (default: 1024)"
    exit 1
fi

nproc_per_node=$1
save_path=$2
model_path=$3

# Shift arguments so $@ contains extra configs
shift 3

# =============================================================================
# Distributed Configuration
# =============================================================================
NNODES=${NNODES:-1}
NODE_RANK=${NODE_RANK:-0}
MASTER_ADDR=${MASTER_ADDR:-localhost}
MASTER_PORT=${MASTER_PORT:-29500}

# =============================================================================
# Data Configuration
# =============================================================================
TRAIN_FILES=${TRAIN_FILES:-~/data/gsm8k/train.parquet}
VAL_FILES=${VAL_FILES:-}
MAX_PROMPT_LENGTH=${MAX_PROMPT_LENGTH:-512}
MAX_RESPONSE_LENGTH=${MAX_RESPONSE_LENGTH:-1024}

# =============================================================================
# Training Configuration
# =============================================================================
TRAIN_BATCH_SIZE=${TRAIN_BATCH_SIZE:-1024}
LEARNING_RATE=${LEARNING_RATE:-1e-6}
TOTAL_EPOCHS=${TOTAL_EPOCHS:-15}
PPO_MINI_BATCH_SIZE=${PPO_MINI_BATCH_SIZE:-256}
MICRO_BATCH_SIZE=${MICRO_BATCH_SIZE:-32}

# =============================================================================
# Memory & Performance Configuration
# =============================================================================
GPU_MEM_UTIL=${GPU_MEM_UTIL:-0.6}
TP_SIZE=${TP_SIZE:-2}
N_ROLLOUTS=${N_ROLLOUTS:-5}
PARAM_OFFLOAD=${PARAM_OFFLOAD:-False}
OPTIMIZER_OFFLOAD=${OPTIMIZER_OFFLOAD:-False}
ENABLE_GRADIENT_CHECKPOINTING=${ENABLE_GRADIENT_CHECKPOINTING:-True}

# =============================================================================
# Other Configuration
# =============================================================================
SAVE_FREQ=${SAVE_FREQ:-20}
TEST_FREQ=${TEST_FREQ:-5}

# =============================================================================
# Build the command
# =============================================================================
CMD="python3 -m verl.trainer.main_ppo \
    algorithm.adv_estimator=grpo \
    data.train_files=\"${TRAIN_FILES}\" \
    data.train_batch_size=${TRAIN_BATCH_SIZE} \
    data.max_prompt_length=${MAX_PROMPT_LENGTH} \
    data.max_response_length=${MAX_RESPONSE_LENGTH} \
    data.filter_overlong_prompts=True \
    data.truncation='error' \
    actor_rollout_ref.model.path=${model_path} \
    actor_rollout_ref.model.trust_remote_code=True \
    actor_rollout_ref.actor.optim.lr=${LEARNING_RATE} \
    actor_rollout_ref.model.use_remove_padding=True \
    actor_rollout_ref.actor.ppo_mini_batch_size=${PPO_MINI_BATCH_SIZE} \
    actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=${MICRO_BATCH_SIZE} \
    actor_rollout_ref.actor.use_kl_loss=True \
    actor_rollout_ref.actor.kl_loss_coef=0.001 \
    actor_rollout_ref.actor.kl_loss_type=low_var_kl \
    actor_rollout_ref.actor.entropy_coeff=0 \
    actor_rollout_ref.model.enable_gradient_checkpointing=${ENABLE_GRADIENT_CHECKPOINTING} \
    actor_rollout_ref.actor.fsdp_config.param_offload=${PARAM_OFFLOAD} \
    actor_rollout_ref.actor.fsdp_config.optimizer_offload=${OPTIMIZER_OFFLOAD} \
    actor_rollout_ref.rollout.log_prob_micro_batch_size_per_gpu=${MICRO_BATCH_SIZE} \
    actor_rollout_ref.rollout.tensor_model_parallel_size=${TP_SIZE} \
    actor_rollout_ref.rollout.name=vllm \
    actor_rollout_ref.rollout.gpu_memory_utilization=${GPU_MEM_UTIL} \
    actor_rollout_ref.rollout.n=${N_ROLLOUTS} \
    actor_rollout_ref.ref.log_prob_micro_batch_size_per_gpu=${MICRO_BATCH_SIZE} \
    actor_rollout_ref.ref.fsdp_config.param_offload=True \
    algorithm.use_kl_in_reward=False \
    trainer.critic_warmup=0 \
    trainer.logger='[\"console\",\"wandb\"]' \
    trainer.project_name='verl_grpo' \
    trainer.experiment_name='grpo-$(basename ${model_path})' \
    trainer.n_gpus_per_node=${nproc_per_node} \
    trainer.nnodes=${NNODES} \
    trainer.save_freq=${SAVE_FREQ} \
    trainer.test_freq=${TEST_FREQ} \
    trainer.total_epochs=${TOTAL_EPOCHS} \
    trainer.default_local_dir=${save_path} \
    $@"

# Add val_files if specified
if [ -n "$VAL_FILES" ]; then
    CMD="${CMD} data.val_files=\"${VAL_FILES}\""
fi

echo "Running command:"
echo "$CMD"
echo ""

# =============================================================================
# Execute
# =============================================================================
eval $CMD