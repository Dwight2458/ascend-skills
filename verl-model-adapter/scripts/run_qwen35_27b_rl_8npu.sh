#!/bin/bash
set -x

# Cleanup any leftover processes from previous runs
echo "Cleaning up leftover processes..."
pkill -9 -f "main_ppo" 2>/dev/null || true
pkill -9 -f "vllm" 2>/dev/null || true
pkill -9 -f "ray.*worker" 2>/dev/null || true
echo "Waiting for ports to be released..."
sleep 5

ENGINE=vllm
export VLLM_USE_V1=1
export HCCL_CONNECT_TIMEOUT=5400
export USE_OPTIMIZED_MODEL=0
# export ASCEND_RT_VISIBLE_DEVICES=4,5,6,7



# REDUCED: sequence lengths to fit NPU FlashAttention limits
max_prompt_length=1024
max_response_length=1024
max_num_batched_tokens=1024

# vllm related params
free_cache_engine=True
gpu_memory_utilization=0.8
tensor_model_parallel_size=8
enable_chunked_prefill=True
enforce_eager=False

# batch sizes - reduced for stability
train_batch_size=16
ppo_mini_batch_size=8
ppo_micro_batch_size_per_gpu=1
log_prob_micro_batch_size_per_gpu=1
use_remove_padding=True
ignore_eos=False

# training params
enable_gradient_checkpointing=True
nnodes=1
n_gpus_per_node=8

# Model and data paths
MODEL_PATH="/home/models/Qwen3.5-27B"
TRAIN_FILE="/home/kuangrong/dataset/geo3k/train.parquet"
TEST_FILE="/home/kuangrong/dataset/geo3k/test.parquet"

start_time=$(date +%Y%m%d)_$(date +%H%M%S)

python3 -m verl.trainer.main_ppo \
    algorithm.adv_estimator=grpo \
    data.train_files="${TRAIN_FILE}" \
    data.val_files="${TEST_FILE}" \
    data.train_batch_size=${train_batch_size} \
    data.max_prompt_length=${max_prompt_length} \
    data.max_response_length=${max_response_length} \
    data.filter_overlong_prompts=True \
    data.truncation='left' \
    data.image_key=images \
    data.shuffle=False \
    actor_rollout_ref.model.path=${MODEL_PATH} \
    actor_rollout_ref.actor.optim.lr=1e-6 \
    actor_rollout_ref.model.use_remove_padding=${use_remove_padding} \
    actor_rollout_ref.actor.ppo_mini_batch_size=${ppo_mini_batch_size} \
    actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu} \
    actor_rollout_ref.actor.use_kl_loss=True \
    actor_rollout_ref.actor.kl_loss_coef=0.01 \
    actor_rollout_ref.actor.kl_loss_type=low_var_kl \
    actor_rollout_ref.actor.entropy_coeff=0 \
    actor_rollout_ref.actor.use_torch_compile=False \
    actor_rollout_ref.model.enable_gradient_checkpointing=${enable_gradient_checkpointing} \
    critic.strategy=fsdp2 \
    actor_rollout_ref.actor.strategy=fsdp2 \
    actor_rollout_ref.actor.fsdp_config.fsdp_size=8 \
    actor_rollout_ref.ref.fsdp_config.param_offload=True \
    actor_rollout_ref.actor.fsdp_config.param_offload=True \
    actor_rollout_ref.actor.fsdp_config.optimizer_offload=True \
    actor_rollout_ref.actor.fsdp_config.forward_prefetch=False \
    actor_rollout_ref.ref.fsdp_config.forward_prefetch=False \
    actor_rollout_ref.rollout.log_prob_micro_batch_size_per_gpu=${log_prob_micro_batch_size_per_gpu} \
    actor_rollout_ref.rollout.checkpoint_engine.update_weights_bucket_megabytes=4096 \
    actor_rollout_ref.rollout.tensor_model_parallel_size=${tensor_model_parallel_size} \
    actor_rollout_ref.rollout.name=${ENGINE} \
    actor_rollout_ref.rollout.ignore_eos=${ignore_eos} \
    actor_rollout_ref.rollout.gpu_memory_utilization=${gpu_memory_utilization} \
    actor_rollout_ref.rollout.enforce_eager=${enforce_eager} \
    actor_rollout_ref.rollout.free_cache_engine=${free_cache_engine} \
    actor_rollout_ref.rollout.n=4 \
    actor_rollout_ref.rollout.enable_prefix_caching=False \
    actor_rollout_ref.ref.log_prob_micro_batch_size_per_gpu=${log_prob_micro_batch_size_per_gpu} \
    algorithm.use_kl_in_reward=False \
    actor_rollout_ref.actor.fsdp_config.model_dtype=bfloat16 \
    +actor_rollout_ref.actor.fsdp_config.mixed_precision.param_dtype=bfloat16 \
    +actor_rollout_ref.actor.fsdp_config.mixed_precision.reduce_dtype=bfloat16 \
    actor_rollout_ref.ref.fsdp_config.model_dtype=bfloat16 \
    trainer.critic_warmup=0 \
    trainer.logger=console \
    trainer.project_name='verl_grpo_qwen3_5_27b' \
    trainer.experiment_name='qwen3_5_27b_geo3k_v3' \
    trainer.n_gpus_per_node=${n_gpus_per_node} \
    trainer.nnodes=${nnodes} \
    trainer.save_freq=-1 \
    trainer.test_freq=5 \
    trainer.total_epochs=10 \
    trainer.total_training_steps=100 \
    trainer.device=npu \
    trainer.val_before_train=False \
    actor_rollout_ref.rollout.enable_chunked_prefill=${enable_chunked_prefill} \
    actor_rollout_ref.actor.entropy_from_logits_with_chunking=True \
    actor_rollout_ref.ref.entropy_from_logits_with_chunking=True \
    actor_rollout_ref.rollout.max_num_batched_tokens=${max_num_batched_tokens} 2>&1 | tee run_qwen3_5_27b_8ka_${start_time}.log

wait

echo "Training completed!"


