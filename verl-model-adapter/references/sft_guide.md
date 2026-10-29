# SFT Training Guide

This guide provides a comprehensive overview of running SFT (Supervised Fine-Tuning) in verl, including common configurations, OOM prevention strategies, and troubleshooting tips.

## Quick Start

Use the template script to run SFT training:

```bash
cd examples/sft
chmod +x run_sft_template.sh

# Basic FSDP training (1-8 GPUs)
./run_sft_template.sh 4 ./checkpoints Qwen/Qwen2.5-0.5B-Instruct

# With LoRA
./run_sft_template.sh 4 ./checkpoints Qwen/Qwen2.5-0.5B-Instruct \
    model.lora_rank=32 model.lora_alpha=16

# Multi-node Megatron (8+ GPUs)
NNODES=2 NODE_RANK=0 NUM_GPUS=8 ./run_sft_template.sh 8 ./checkpoints \
    Qwen/Qwen3-32B-Instruct engine=megatron
```

## Data Format

Your training data should be in Parquet format with a `messages` column containing a list of message dictionaries:

```python
# Example data structure
{
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is 2+2?"},
        {"role": "assistant", "content": "2+2 equals 4."}
    ]
}
```

### Data Configuration Options

| Parameter | Description | Default |
|-----------|-------------|---------|
| `data.train_files` | Path to training parquet file | Required |
| `data.val_files` | Path to validation parquet file | null |
| `data.messages_key` | Key for messages in dataset | "messages" |
| `data.max_length` | Maximum sequence length | 4096 |
| `data.micro_batch_size_per_gpu` | Batch size per GPU | 4 |
| `data.train_batch_size` | Global batch size | 256 |
| `data.use_dynamic_bsz` | Use dynamic batching | true |
| `data.max_token_len_per_gpu` | Max tokens per GPU for dynamic batching | 8192 |
| `data.pad_mode` | Padding mode: "no_padding" or "right_padding" | "no_padding" |

---

## Engine Options

### FSDP (Recommended for Small to Medium Models)

Best for: 1-8 GPUs, models up to ~70B parameters

```bash
engine=fsdp \
engine.dtype=bfloat16 \
engine.use_remove_padding=True \
engine.use_torch_compile=True
```

**Key FSDP Options:**

| Parameter | Description | Default |
|-----------|-------------|---------|
| `engine.strategy` | FSDP version: "fsdp" or "fsdp2" | "fsdp" |
| `engine.dtype` | Data type: "bfloat16" or "float16" | "bfloat16" |
| `engine.param_offload` | Offload params to CPU | false |
| `engine.optimizer_offload` | Offload optimizer to CPU | false |
| `engine.reshard_after_forward` | Reshard after forward | true |
| `engine.use_ulysses_sp` | Enable Ulysses sequence parallel | false |
| `engine.ulysses_sequence_parallel_size` | Ulysses SP size | 1 |

### Megatron (Recommended for Large Models)

Best for: 8+ GPUs, models 30B+ parameters

```bash
engine=megatron \
engine.tensor_model_parallel_size=2 \
engine.pipeline_model_parallel_size=4 \
engine.expert_model_parallel_size=32
```

**Key Megatron Options:**

| Parameter | Description | Default |
|-----------|-------------|---------|
| `engine.tensor_model_parallel_size` | Tensor parallelism (TP) | 1 |
| `engine.pipeline_model_parallel_size` | Pipeline parallelism (PP) | 1 |
| `engine.virtual_pipeline_model_parallel_size` | Virtual PP (VPP) | null |
| `engine.context_parallel_size` | Context parallelism (CP) | 1 |
| `engine.expert_model_parallel_size` | Expert parallelism (EP) | 1 |
| `engine.use_removed_padding` | Use sequence packing (THD) | true |
| `engine.param_offload` | Offload params to CPU | false |
| `engine.optimizer_offload` | Offload optimizer to CPU | false |
| `engine.use_distributed_optimizer` | Use distributed optimizer | true |

---

## LoRA Configuration

For parameter-efficient fine-tuning:

```bash
model.lora_rank=32 \
model.lora_alpha=16 \
model.target_modules=all-linear
```

**Options:**

| Parameter | Description | Default |
|-----------|-------------|---------|
| `model.lora_rank` | LoRA rank (0 = full training) | 0 |
| `model.lora_alpha` | LoRA scaling factor | 16 |
| `model.target_modules` | Modules to apply LoRA | "all-linear" |
| `model.lora_adapter_path` | Load existing LoRA adapter | null |

---

## OOM Prevention Strategies

### 1. Reduce Batch Size

The most straightforward approach:

```bash
# Reduce micro batch size
data.micro_batch_size_per_gpu=2  # or 1

# Or reduce global batch size
data.train_batch_size=64
```

### 2. Enable Gradient Checkpointing

Reduces memory by recomputing activations during backward pass:

```bash
model.enable_gradient_checkpointing=True
```

### 3. Enable Activation Offload

Offloads activations to CPU during training:

```bash
model.enable_activation_offload=True
```

### 4. Use Mixed Precision Training

Use bfloat16 for better memory efficiency:

```bash
engine.dtype=bfloat16  # Recommended (more stable than float16)
```

### 5. Enable Model/Optimizer Offloading

For FSDP:

```bash
engine.param_offload=True
engine.optimizer_offload=True
```

For Megatron:

```bash
engine.param_offload=True
engine.optimizer_offload=True
```

### 6. Use Sequence Packing (Remove Padding)

Reduces memory by packing sequences:

```bash
data.pad_mode=no_padding
model.use_remove_padding=True
engine.use_remove_padding=True  # for Megatron
```

### 7. Reduce Max Length

If your data doesn't require long sequences:

```bash
data.max_length=2048  # or even 1024
```

### 8. Use LoRA Instead of Full Training

Dramatically reduces memory usage:

```bash
model.lora_rank=32
model.lora_alpha=16
model.target_modules=all-linear
```

### 9. Enable TiledMLP

Memory-efficient MLP computation:

```bash
model.tiled_mlp.enabled=True
model.tiled_mlp.num_shards=4
```

### 10. Use Gradient Accumulation

Achieve larger effective batch size with smaller memory:

```bash
# With smaller micro batch but same effective batch
data.micro_batch_size_per_gpu=1
data.train_batch_size=256  # Effective batch = 256 via accumulation
```

---

## Memory Estimation

A rough formula for estimating GPU memory requirements:

```
# For FSDP (full training):
Memory ≈ (Model Parameters × 4 bytes) + (Optimizer States × 8 bytes) + (Gradients × 4 bytes) + (Activations)

# For FSDP with LoRA:
Memory ≈ (Base Model × 4 bytes) + (LoRA Params × 8 bytes) + (Activations)

# Example: 7B model with bf16 + AdamW optimizer
~7B × 4 + 7B × 8 + 7B × 4 + activations ≈ 56GB + overhead
```

---

## Common Issues and Solutions

### CUDA Out of Memory

1. **Reduce batch size**: Start with `micro_batch_size_per_gpu=1`
2. **Enable offloading**: `engine.param_offload=True`
3. **Use LoRA**: `model.lora_rank=32`
4. **Reduce sequence length**: `data.max_length=2048`

### Model Loading Fails

1. **Check model path**: Ensure the model exists on HuggingFace or local path
2. **Trust remote code**: `model.trust_remote_code=True`
3. **Check tokenizer**: Some models require specific tokenizers

### Training is Very Slow

1. **Enable torch compile**: `engine.use_torch_compile=True`
2. **Use sequence packing**: `data.pad_mode=no_padding`
3. **Check GPU utilization**: Use `nvidia-smi` to monitor
4. **Reduce validation frequency**: `trainer.test_freq=1000`

### Validation Loss is NaN

1. **Use bfloat16**: `engine.dtype=bfloat16` (more stable than float16)
2. **Reduce learning rate**: `optim.lr=5e-5`
3. **Check data quality**: Ensure no corrupted samples

### Checkpoint Saving Fails

1. **Check disk space**: Ensure enough space in save directory
2. **Check permissions**: Ensure write access to save path
3. **Reduce save frequency**: `trainer.save_freq=1000`

### Multi-Node Training Fails

1. **Check network connectivity**: Ensure nodes can communicate
2. **Use correct NODE_RANK**: Each node needs unique rank
3. **Check MASTER_ADDR**: Use a reachable IP address
4. **Use different MASTER_PORT**: Avoid port conflicts

### Model-Specific Issues

#### Qwen3.5 with Megatron

Qwen3.5 uses Gated Delta Net (GDN) which doesn't support packed sequences:

```bash
engine=megatron
engine.use_remove_padding=False
data.use_dynamic_bsz=False
```

#### Models with Custom Architectures

Always set:

```bash
model.trust_remote_code=True
model.override_config.architectures=[YourModelArchitecture]
```

---

## Advanced Configuration

### Learning Rate Scheduling

```bash
optim.lr=1e-4
optim.min_lr=1e-6
optim.lr_warmup_steps=100
optim.lr_decay_style=cosine
optim.weight_decay=0.1
optim.betas=[0.9, 0.95]
```

### Gradient Clipping

```bash
optim.clip_grad=1.0
```

### Custom Dataset

For custom dataset classes:

```bash
data.custom_cls.path=your.dataset.module
data.custom_cls.name=YourDatasetClass
```

### Resume Training

```bash
trainer.resume_mode=auto  # Auto-resume from latest checkpoint
# Or
trainer.resume_mode=resume_path
trainer.resume_from_path=/path/to/checkpoint
```

### Logging

```bash
trainer.logger=console  # Console only
# Or
trainer.logger="['console', 'wandb']"  # Console + W&B
```

---

## Performance Tips

1. **Use bfloat16**: More stable and faster than float16
2. **Enable torch.compile**: Significant speedup for most models
3. **Use sequence packing**: Reduces padding overhead
4. **Use dynamic batching**: `data.use_dynamic_bsz=True`
5. **Match batch size to GPU memory**: Profile to find optimal size
6. **Use appropriate parallelism**: TP/PP/EP for large models

---

## Example Configurations

### Single GPU (7B model)

```bash
torchrun --standalone --nproc_per_node=1 \
    -m verl.trainer.sft_trainer \
    model.path=Qwen/Qwen2.5-7B-Instruct \
    model.trust_remote_code=True \
    data.train_files=~/data/train.parquet \
    data.micro_batch_size_per_gpu=2 \
    data.max_length=4096 \
    engine=fsdp \
    engine.dtype=bfloat16 \
    optim.lr=1e-4 \
    trainer.default_local_dir=./checkpoints \
    trainer.total_epochs=3
```

### 8-GPU Node (70B model)

```bash
torchrun --nproc_per_node=8 \
    -m verl.trainer.sft_trainer \
    model.path=Qwen/Qwen2.5-72B-Instruct \
    model.trust_remote_code=True \
    data.train_files=~/data/train.parquet \
    data.micro_batch_size_per_gpu=1 \
    data.max_length=4096 \
    engine=fsdp \
    engine.dtype=bfloat16 \
    engine.ulysses_sequence_parallel_size=2 \
    optim.lr=5e-5 \
    trainer.default_local_dir=./checkpoints \
    trainer.total_epochs=3
```

### Multi-Node (Large Model)

```bash
# On each node, run with appropriate NODE_RANK
NNODES=4 NODE_RANK=0 NUM_GPUS=8 MASTER_ADDR=192.168.1.1 \
torchrun --nproc_per_node=8 --nnodes=4 --node_rank=0 \
    -m verl.trainer.sft_trainer \
    model.path=Qwen/Qwen3.5-397B-A17B \
    model.trust_remote_code=True \
    data.train_files=~/data/train.parquet \
    data.micro_batch_size_per_gpu=1 \
    data.max_length=2048 \
    engine=megatron \
    engine.tensor_model_parallel_size=2 \
    engine.pipeline_model_parallel_size=4 \
    engine.expert_model_parallel_size=32 \
    engine.dtype=bfloat16 \
    optim.lr=2e-5 \
    trainer.default_local_dir=./checkpoints \
    trainer.total_epochs=3
```
