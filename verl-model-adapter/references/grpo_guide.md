# GRPO Quick Start Guide with vLLM and FSDP

This guide provides a general script template for running Group Relative Policy Optimization (GRPO) training with vLLM (for inference/rollout) and FSDP (for training) in the verl framework.

## Overview

GRPO eliminates the need for a separate critic model by:
1. Generating multiple responses (group) per prompt
2. Using group average as baseline
3. Reinforcing responses better than average, discouraging worse ones

## General Script Template

### Basic FSDP + vLLM Script

```bash
#!/bin/bash
set -x

# ============================================================
# Data Configuration
# ============================================================
# Replace with your actual data paths
train_data_path=$HOME/data/gsm8k/train.parquet
val_data_path=$HOME/data/gsm8k/test.parquet

# ============================================================
# Model Configuration
# ============================================================
# Replace with your model path (HuggingFace model ID or local path)
model_path="Qwen/Qwen3-8B"  # Example: Qwen/Qwen2-7B-Instruct, deepseek-ai/deepseek-llm-7b-chat

# ============================================================
# Training Configuration
# ============================================================
train_batch_size=1024        # Global batch size (number of prompts per iteration)
max_prompt_length=512       # Maximum prompt length in tokens
max_response_length=1024   # Maximum response length in tokens
n_rollouts=5               # Number of responses per prompt (GRPO group size)
learning_rate=1e-6
total_epochs=15

# ============================================================
# Memory & Performance Configuration (CRITICAL FOR OOM)
# ============================================================
gpu_memory_utilization=0.6  # vLLM GPU memory for KV cache (0.4-0.8 recommended)
tensor_parallel_size=8      # vLLM tensor parallelism (TP size)
micro_batch_size=32         # Per-GPU micro batch size for training
ppo_mini_batch_size=256     # Global mini-batch size for PPO updates

# Offloading (set to True if OOM)
param_offload=False         # Offload model params to CPU (saves GPU memory, slower training)
optimizer_offload=False    # Offload optimizer state to CPU

# Gradient checkpointing (saves memory, slightly slower)
enable_gradient_checkpointing=True

# ============================================================
# Other Configuration
# ============================================================
n_gpus_per_node=8           # Number of GPUs per node
nnodes=1                    # Number of nodes
save_freq=20                # Checkpoint save frequency
test_freq=5                 # Validation frequency

# ============================================================
# Launch Training
# ============================================================
python3 -m verl.trainer.main_ppo \
    algorithm.adv_estimator=grpo \
    data.train_files="$train_data_path" \
    data.val_files="$val_data_path" \
    data.train_batch_size=$train_batch_size \
    data.max_prompt_length=$max_prompt_length \
    data.max_response_length=$max_response_length \
    data.filter_overlong_prompts=True \
    data.truncation='error' \
    actor_rollout_ref.model.path=$model_path \
    actor_rollout_ref.actor.optim.lr=$learning_rate \
    actor_rollout_ref.model.use_remove_padding=True \
    actor_rollout_ref.actor.ppo_mini_batch_size=$ppo_mini_batch_size \
    actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=$micro_batch_size \
    actor_rollout_ref.actor.use_kl_loss=True \
    actor_rollout_ref.actor.kl_loss_coef=0.001 \
    actor_rollout_ref.actor.kl_loss_type=low_var_kl \
    actor_rollout_ref.actor.entropy_coeff=0 \
    actor_rollout_ref.model.enable_gradient_checkpointing=$enable_gradient_checkpointing \
    actor_rollout_ref.actor.fsdp_config.param_offload=$param_offload \
    actor_rollout_ref.actor.fsdp_config.optimizer_offload=$optimizer_offload \
    actor_rollout_ref.rollout.log_prob_micro_batch_size_per_gpu=$micro_batch_size \
    actor_rollout_ref.rollout.tensor_model_parallel_size=$tensor_parallel_size \
    actor_rollout_ref.rollout.name=vllm \
    actor_rollout_ref.rollout.gpu_memory_utilization=$gpu_memory_utilization \
    actor_rollout_ref.rollout.n=$n_rollouts \
    actor_rollout_ref.ref.log_prob_micro_batch_size_per_gpu=$micro_batch_size \
    actor_rollout_ref.ref.fsdp_config.param_offload=True \
    algorithm.use_kl_in_reward=False \
    trainer.critic_warmup=0 \
    trainer.logger='["console","wandb"]' \
    trainer.project_name='verl_grpo' \
    trainer.experiment_name='grpo_training' \
    trainer.n_gpus_per_node=$n_gpus_per_node \
    trainer.nnodes=$nnodes \
    trainer.save_freq=$save_freq \
    trainer.test_freq=$test_freq \
    trainer.total_epochs=$total_epochs $@
```

---

## Key Features to Prevent OOM

### 1. vLLM GPU Memory Utilization

```bash
actor_rollout_ref.rollout.gpu_memory_utilization=0.6
```

- **Purpose**: Controls how much GPU memory vLLM uses for KV cache during inference
- **Recommendation**: Start with 0.6, adjust based on available memory
- **Lower values** (e.g., 0.4): More memory for training, but slower inference
- **Higher values** (e.g., 0.8): Faster inference, but may cause OOM during training

### 2. Tensor Parallelism

```bash
actor_rollout_ref.rollout.tensor_model_parallel_size=2
```

- **Purpose**: Splits the model across multiple GPUs for inference
- **Formula**: `TP * DP <= total_gpus`
- **Larger models**: Increase TP (e.g., 4 or 8 for 70B+ models)
- **Trade-off**: Higher TP = more communication overhead, but enables larger models

### 3. Offloading

```bash
actor_rollout_ref.actor.fsdp_config.param_offload=False
actor_rollout_ref.actor.fsdp_config.optimizer_offload=False
actor_rollout_ref.ref.fsdp_config.param_offload=True
```

| Parameter | Description | Memory Savings | Speed Impact |
|-----------|-------------|----------------|--------------|
| `param_offload` | Offload model params to CPU | High | Slow |
| `optimizer_offload` | Offload optimizer state to CPU | High | Slow |
| `ref.param_offload` | Offload reference model params | Medium | Slow |

**When to use**:
- Enable offloading when GPU memory is insufficient
- Reference model should always be offloaded (`param_offload=True`)
- Actor offloading is a last resort due to significant speed impact

### 4. Gradient Checkpointing

```bash
actor_rollout_ref.model.enable_gradient_checkpointing=True
```

- **Purpose**: Trades compute for memory by recomputing activations during backward pass
- **Memory savings**: ~30-50% memory reduction
- **Speed impact**: ~20-30% slower training
- **Recommendation**: Always enable for large models

### 5. Micro Batch Size

```bash
actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=32
```

- **Purpose**: Controls per-GPU batch size for forward/backward pass
- **Smaller values**: More memory efficient, but may be slower
- **Larger values**: Faster but requires more memory
- **Tuning**: Start small and increase until OOM, then back off

### 6. Sequence Packing (Dynamic Batch Size)

```bash
actor_rollout_ref.actor.use_dynamic_bsz=True
actor_rollout_ref.actor.ppo_max_token_len_per_gpu=16384
```

- **Purpose**: Packs sequences of varying lengths together to maximize GPU utilization
- **Benefit**: More efficient memory usage, especially with variable-length prompts
- **Trade-off**: Slightly more complex debugging

---

## Common OOM Scenarios and Solutions

### Scenario 1: OOM During Rollout (Inference)

**Symptoms**: Training starts but crashes during generation phase

**Solutions**:
1. Reduce `gpu_memory_utilization` (e.g., 0.6 or 0.7)
2. Increase `tensor_model_parallel_size`
3. Reduce `max_num_batched_tokens` in rollout config
4. Enable `enforce_eager=True` to disable CUDA graphs (saves memory)

### Scenario 2: OOM During Training (Actor Update)

**Symptoms**: Crashes during gradient computation

**Solutions**:
1. Enable gradient checkpointing
2. Reduce `ppo_micro_batch_size_per_gpu`
3. Enable `param_offload=True` and `optimizer_offload=True`
4. Reduce `train_batch_size`

### Scenario 3: OOM During Reference Model Forward

**Symptoms**: Crashes when computing KL loss

**Solutions**:
1. Ensure `actor_rollout_ref.ref.fsdp_config.param_offload=True`
2. Reduce `ref.log_prob_micro_batch_size_per_gpu`

### Scenario 4: Multi-GPU OOM

**Symptoms**: Works on fewer GPUs but fails with more GPUs

**Solutions**:
1. This is often a per-GPU memory issue, not total memory
2. Reduce micro batch size
3. Check for memory fragmentation - try smaller batch sizes

---

## Advanced Configuration Options

### Using Megatron Instead of FSDP

For larger models (30B+), consider using Megatron:

```bash
export CUDA_DEVICE_MAX_CONNECTIONS=1

python3 -m verl.trainer.main_ppo --config-path=config \
    --config-name='ppo_megatron_trainer.yaml' \
    actor_rollout_ref.model.path=$model_path \
    actor_rollout_ref.actor.megatron.pipeline_model_parallel_size=2 \
    actor_rollout_ref.actor.megatron.tensor_model_parallel_size=2 \
    actor_rollout_ref.rollout.tensor_model_parallel_size=2 \
    actor_rollout_ref.rollout.mode=async \
    ...
```

### Multi-Node Training

```bash
trainer.nnodes=2
trainer.n_gpus_per_node=8
# Ensure NCCL is properly configured
export NCCL_DEBUG=INFO
```

### LoRA Fine-Tuning

```bash
# Add LoRA configuration
actor_rollout_ref.actor.lora_config.enable=True
actor_rollout_ref.actor.lora_config.rank=16
actor_rollout_ref.actor.lora_config.alpha=32
```

### Mixed Precision Training

```bash
actor_rollout_ref.actor.fsdp_config.dtype=bfloat16  # or float16
actor_rollout_ref.rollout.dtype=bfloat16
```

---

## Troubleshooting Guide

### Issue: CUDA Out of Memory

1. Check GPU memory usage: `nvidia-smi`
2. Reduce batch sizes
3. Enable offloading
4. Use gradient checkpointing

### Issue: NCCL Timeout

```bash
# Increase NCCL timeout
actor_rollout_ref.nccl_timeout=1800
```

### Issue: vLLM Server Connection Failed

1. Check if vLLM is properly initialized
2. Verify GPU compatibility
3. Try setting `actor_rollout_ref.rollout.enforce_eager=True`

### Issue: Training is Too Slow

1. Increase `gpu_memory_utilization` (up to 0.8)
2. Disable offloading
3. Increase micro batch size
4. Enable `use_torch_compile=True`
5. Use `use_fused_kernels=True`

### Issue: NaN Losses

1. Reduce learning rate
2. Check reward function implementation
3. Adjust KL loss coefficient
4. Try different `kl_loss_type` (e.g., `low_var_kl`)

---

## Key Parameters Summary

| Parameter | Typical Values | Notes |
|-----------|----------------|-------|
| `gpu_memory_utilization` | 0.4 - 0.8 | vLLM KV cache |
| `tensor_model_parallel_size` | 1 - 8 | Inference parallelism |
| `ppo_micro_batch_size_per_gpu` | 4 - 64 | Training batch size |
| `param_offload` | False/True | CPU offloading |
| `optimizer_offload` | False/True | CPU offloading |
| `enable_gradient_checkpointing` | True | Memory saving |
| `n_rollouts` | 3 - 10 | GRPO group size |
| `kl_loss_coef` | 0.001 - 0.01 | KL regularization |

---

## References

- [GRPO Algorithm Documentation](algo/grpo.md)
- [verl GitHub](https://github.com/volcengine/verl)
- [DeepSeekMath Paper](https://arxiv.org/pdf/2402.03300)
