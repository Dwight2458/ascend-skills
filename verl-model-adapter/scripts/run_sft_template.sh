#!/usr/bin/env bash
# =============================================================================
# General SFT Training Script Template
# =============================================================================
# This script provides a template for running SFT (Supervised Fine-Tuning)
# on new models. It supports both FSDP and Megatron backends.
#
# Usage:
#   Single node (FSDP):
#     ./run_sft_template.sh <nproc_per_node> <save_path> <model_path> [extra_configs...]
#
#   Multi-node (Megatron):
#     NNODES=<nodes> NODE_RANK=<rank> NUM_GPUS=<gpus> ./run_sft_template.sh ...
#
# Examples:
#   # Basic FSDP training with Qwen2.5-0.5B
#   ./run_sft_template.sh 4 ./checkpoints Qwen/Qwen2.5-0.5B-Instruct
#
#   # FSDP with LoRA
#   ./run_sft_template.sh 4 ./checkpoints Qwen/Qwen2.5-0.5B-Instruct \
#     model.lora_rank=32 model.lora_alpha=16
#
#   # Megatron for large models (8+ GPUs)
#   NNODES=2 NODE_RANK=0 NUM_GPUS=8 ./run_sft_template.sh 8 ./checkpoints \
#     Qwen/Qwen3-32B-Instruct engine=megatron
# =============================================================================

set -xeuo pipefail

# =============================================================================
# Argument Parsing
# =============================================================================
if [ "$#" -lt 3 ]; then
    echo "Usage: $0 <nproc_per_node> <save_path> <model_path> [other_configs...]"
    echo ""
    echo "Arguments:"
    echo "  nproc_per_node   Number of GPUs per node"
    echo "  save_path        Path to save checkpoints"
    echo "  model_path       HuggingFace model path or local model directory"
    echo ""
    echo "Environment Variables:"
    echo "  NNODES           Number of nodes (default: 1)"
    echo "  NODE_RANK        Current node rank (default: 0)"
    echo "  NUM_GPUS         GPUs per node (default: nproc_per_node)"
    echo "  MASTER_ADDR      Master address (default: localhost)"
    echo "  MASTER_PORT      Master port (default: 29500)"
    echo "  ENGINE           Training engine: fsdp or megatron (default: fsdp)"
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
NUM_GPUS=${NUM_GPUS:-$nproc_per_node}
MASTER_ADDR=${MASTER_ADDR:-localhost}
MASTER_PORT=${MASTER_PORT:-29500}

# =============================================================================
# Training Configuration
# =============================================================================
# Data
TRAIN_FILES=${TRAIN_FILES:-~/data/gsm8k/train.parquet}
VAL_FILES=${VAL_FILES:-}
MESSAGES_KEY=${MESSAGES_KEY:-messages}

# Model
ENGINE=${ENGINE:-fsdp}
DTYPE=${DTYPE:-bfloat16}

# Batch settings
MICRO_BATCH_SIZE=${MICRO_BATCH_SIZE:-4}
MAX_LENGTH=${MAX_LENGTH:-4096}
USE_DYNAMIC_BSZ=${USE_DYNAMIC_BSZ:-true}

# Optimization
LR=${LR:-1e-4}
TOTAL_EPOCHS=${TOTAL_EPOCHS:-3}

# Checkpointing
SAVE_FREQ=${SAVE_FREQ:-500}
TEST_FREQ=${TEST_FREQ:-500}
RESUME_MODE=${RESUME_MODE:-auto}

# =============================================================================
# Engine-specific Configuration
# =============================================================================
if [ "$ENGINE" = "megatron" ]; then
    # Megatron parallelism
    TP_SIZE=${TP_SIZE:-1}
    PP_SIZE=${PP_SIZE:-1}
    CP_SIZE=${CP_SIZE:-1}
    EP_SIZE=${EP_SIZE:-1}

    ENGINE_CONFIG="
        engine=megatron
        optim=megatron
        engine.tensor_model_parallel_size=${TP_SIZE}
        engine.pipeline_model_parallel_size=${PP_SIZE}
        engine.context_parallel_size=${CP_SIZE}
        engine.expert_model_parallel_size=${EP_SIZE}
        engine.use_remove_padding=True
        engine.dtype=${DTYPE}
        engine.use_mbridge=True
        engine.vanilla_mbridge=True
    "
else
    # FSDP configuration
    ENGINE_CONFIG="
        engine=fsdp
        engine.dtype=${DTYPE}
        engine.use_remove_padding=True
        engine.use_torch_compile=True
    "
fi

# =============================================================================
# Build the command
# =============================================================================
CMD="torchrun \
    --nproc_per_node=${NUM_GPUS} \
    --nnodes=${NNODES} \
    --node_rank=${NODE_RANK} \
    --master_addr=${MASTER_ADDR} \
    --master_port=${MASTER_PORT} \
    -m verl.trainer.sft_trainer \
    model.path=${model_path} \
    model.trust_remote_code=True \
    data.train_files=${TRAIN_FILES} \
    data.micro_batch_size_per_gpu=${MICRO_BATCH_SIZE} \
    data.max_length=${MAX_LENGTH} \
    data.use_dynamic_bsz=${USE_DYNAMIC_BSZ} \
    data.messages_key=${MESSAGES_KEY} \
    data.pad_mode=no_padding \
    optim.lr=${LR} \
    trainer.default_local_dir=${save_path} \
    trainer.project_name=sft-training \
    trainer.experiment_name=sft-${ENGINE}-$(basename ${model_path}) \
    trainer.total_epochs=${TOTAL_EPOCHS} \
    trainer.save_freq=${SAVE_FREQ} \
    trainer.test_freq=${TEST_FREQ} \
    trainer.resume_mode=${RESUME_MODE} \
    trainer.logger=console \
    ${ENGINE_CONFIG} \
    $@"

# Add val_files if specified
if [ -n "$VAL_FILES" ]; then
    CMD="${CMD} data.val_files=${VAL_FILES}"
fi

echo "Running command:"
echo "$CMD"
echo ""

# Execute
eval $CMD
