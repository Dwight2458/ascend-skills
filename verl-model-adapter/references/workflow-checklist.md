# VERL Model Adaptation Workflow Checklist

Complete operational checklist for adapting new models with VERL for SFT/GRPO training on Ascend NPU.

---

## 1. Collect Context

- [ ] Confirm model path (HuggingFace ID or local path)
- [ ] Confirm training type: SFT or GRPO
- [ ] Confirm dataset path and format requirements
- [ ] Confirm checkpoint save path
- [ ] Confirm GPU/NPU count and memory constraints
- [ ] Verify model weights and data exist and are not corrupted
- [ ] If no data provided: default to GSM8K (LLM) or Geo3K (multimodal) dataset

## 2. Verify Environment

- [ ] Check CANN version: `cat /usr/local/Ascend/ascend-toolkit/latest/version.cfg`
- [ ] Check vllm-ascend version: `pip show vllm-ascend`
- [ ] Check VERL version: `pip show verl`
- [ ] If VERL not installed:
  ```bash
  cd /workspace && git clone https://github.com/volcengine/verl && cd verl
  pip3 install -e .
  ```
- [ ] Check NPU status: `npu-smi info`
- [ ] If pip is slow, switch mirror:
  ```bash
  pip config set global.index-url https://repo.huaweicloud.com/repository/pypi/simple/
  ```

## 3. Analyze Model

- [ ] Read `config.json` (architecture, attention type, max_length)
- [ ] Check tokenizer files (chat template, special tokens)
- [ ] Verify model compatibility with transformers version
- [ ] Identify if model is multimodal (VL models need extra handling)
- [ ] Check if model needs `trust_remote_code=True`
- [ ] Note model size (parameters) for memory planning

If model uses custom architecture:
```bash
model.trust_remote_code=True
model.override_config.architectures=[YourModelArchitecture]
```

### VL Model Adaptation (if applicable)

If the model is a VL (Vision-Language) model, additional adaptation code may be needed:

1. **Check existing support** — VERL already includes adaptation for:
   - `qwen2_vl` / `qwen2_5_vl` → `verl/models/transformers/qwen2_vl.py`
   - `qwen3_vl` / `qwen3_vl_moe` → `verl/models/transformers/qwen3_vl.py`
   - `glm4v` → `verl/models/transformers/glm4v.py`
   - `kimi_vl` → `verl/models/transformers/kimi_vl.py`

2. **If the VL model is NOT yet supported**, create a new adaptation file:
   - Create `{model_name}.py` in `verl/models/transformers/`
   - Reference `monkey_patch.py` for model patching (Ulysses SP, fused kernels)
   - Reference `qwen3_vl.py` as a complete VL adapter example
   - Register the new model type in `monkey_patch.py` → `apply_monkey_patch()`

3. **VL adaptation typically involves**:
   - Registering model forward functions
   - Patching attention layers for Ulysses sequence parallelism
   - Implementing custom RoPE / position IDs for image tokens
   - Handling image-text mixed data in the forward pass

4. **Validate**:
   - [ ] Test with `use_remove_padding=True` and Ulysses SP
   - [ ] Verify loss decreases (SFT) or reward improves (GRPO)

## 4. Prepare Data

If data does not match training requirements, convert it:

### SFT Data Conversion
```bash
python scripts/convert_data.py \
  --input raw_data.json \
  --output train.parquet \
  --format sft \
  --prompt-col question \
  --response-col answer
```

### GRPO Data Conversion
```bash
python scripts/convert_data.py \
  --input raw_data.json \
  --output train.parquet \
  --format grpo \
  --ground-truth-col answer \
  --data-source gsm8k
```

### Validate Data
```python
import pandas as pd
from transformers import AutoTokenizer

tokenizer = AutoTokenizer.from_from_pretrained("/path/to/model")
df = pd.read_parquet("train.parquet")

# Check max sequence length
max_len = max(len(tokenizer.apply_chat_template(m)) for m in df['messages'])
print(f"Max sequence length: {max_len}")
```

## 5. Choose Training Configuration

### SFT Configuration

**Small models (< 10B), 1-8 GPUs:**
```bash
engine=fsdp
engine.dtype=bfloat16
engine.use_remove_padding=True
engine.use_torch_compile=False   # MUST be False on NPU
data.micro_batch_size_per_gpu=4
data.max_length=4096
```

**Large models (> 30B), 8+ GPUs:**
```bash
engine=fsdp  # FSDP only, no Megatron
engine.tensor_model_parallel_size=8
engine.use_remove_padding=True
```

**Memory optimizations (apply in order):**
1. Reduce micro batch size
2. Enable gradient checkpointing: `model.enable_gradient_checkpointing=True`
3. Enable activation offload: `model.enable_activation_offload=True`
4. Enable parameter offload: `engine.param_offload=True`
5. Reduce `gpu_memory_utilization` (GRPO)
6. Reduce max-length / sequence length
7. **Layer Reduction Validation** — Quick training pipeline verification

   If OOM persists or you need to quickly verify if the target hardware supports the model configuration, use layer reduction validation:

   ```bash
   # Locate parameters: find in model config.json or code __init__:
   # - num_hidden_layers (decoder layers)
   # - num_experts (MoE)
   # - num_encoder_layers

   # Aggressive reduction:
   # - Dense models: num_hidden_layers = 2~4
   # - MoE models: num_experts = 2, with num_experts_per_tok <= num_experts

   # Keep structure unchanged:
   # - Do not change attention heads, intermediate layer size, etc.
   # - Only modify layer count and expert count

   # Random weight run:
   # - Use randomly initialized model, skip weight loading
   # - Only verify training pipeline: data loading → forward → backward → distributed communication → checkpoint save
   ```

   **Summary**: By reducing layers and experts to extremely low values, generate a shallow random model to quickly verify the entire training pipeline runs without errors on the target hardware. After verification passes, restore parameters to original values for real training.

### GRPO Configuration

```bash
algorithm.adv_estimator=grpo
actor_rollout_ref.rollout.n=5   # responses per prompt
actor_rollout_ref.rollout.gpu_memory_utilization=0.6
actor_rollout_ref.rollout.tensor_model_parallel_size=8
actor_rollout_ref.model.enable_gradient_checkpointing=True
actor_rollout_ref.ref.fsdp_config.param_offload=True  # MANDATORY
```

**Reference Configuration (Qwen3.5-27B 8-NPU Verified Working):**

For models of similar size (20-30B), refer to `scripts/run_qwen35_27b_rl_8npu.sh` script configuration to avoid OOM:

| Parameter | Recommended Value | Description |
|-----------|-------------------|-------------|
| `max_prompt_length` | 1024 | Reduce prompt length |
| `max_response_length` | 1024 | Reduce response length |
| `gpu_memory_utilization` | 0.85 | vLLM GPU memory usage |
| `tensor_model_parallel_size` | 8 | vLLM tensor parallelism |
| `train_batch_size` | 16 | Training batch size |
| `ppo_mini_batch_size` | 8 | PPO mini batch |
| `ppo_micro_batch_size_per_gpu` | 1 | Micro batch per GPU |
| `enable_gradient_checkpointing` | True | Gradient checkpoint |
| `ref.param_offload` | True | Reference model offload (mandatory) |
| `actor.param_offload` | True | Actor model offload |
| `actor.optimizer_offload` | True | Optimizer offload |

## 6. Run Training

### SFT Training
```bash
./scripts/run_sft_template.sh <nproc> <save_path> <model_path>
```

### GRPO Training
```bash
./scripts/run_grpo_template.sh <nproc> <save_path> <model_path>
```

### Monitor Training

```bash
# Check process
ps aux | grep verl

# Check NPU usage
npu-smi info

# Check progress
grep "step:" train.log | tail -5
```

**Important**: NPU training is slow (~40-60s/step for 9B models). Do NOT assume training is stuck unless:
- Process is not running
- Error message found
- No progress for > 5 minutes

## 7. Validate Results

### SFT Validation
- [ ] Loss decreases over time
- [ ] Checkpoint files saved correctly
- [ ] Model generates coherent responses
- [ ] No NaN losses

### GRPO Validation
- [ ] Reward improves over iterations
- [ ] No NaN losses
- [ ] Policy doesn't collapse (entropy maintained)
- [ ] KL divergence stays reasonable

## 8. Prepare and Finish Handoff

### Documentation Checklist
- [ ] Create output directory `outputs/{model_name}_{date}/` and its subdirectories (`logs`, `checkpoints`, `converted_data`, `run_scripts`, `reports`)
- [ ] Write `overview.md` (in Chinese): environment (NPU model, CANN version, key Python packages), model architecture and tokenizer analysis, training task (SFT/GRPO), overall result (success/failure and final metrics), key commands
- [ ] Write `reports/1_solved_issues.md` (in Chinese): chronologically record every attempt — what was changed, error messages, root cause, solution. **Update immediately after each attempt to avoid context forgetting**
- [ ] Write `reports/2_validation.md` (in Chinese): final training results — loss/reward trend, key hyperparameters, checkpoint path used, brief analysis
- [ ] Write `reports/3_final_config.md` (in Chinese): complete working configuration (all SFT/GRPO parameters), memory optimization notes, further tuning suggestions
- [ ] If VERL source code was modified, record which files were changed and the nature of the changes in the corresponding reports (modifications stay in the VERL repository; outputs only describe them)
- [ ] Update output files immediately whenever new content is available, and record details as thoroughly as possible

### Deliverables
- [ ] `overview.md` (run overview, in Chinese)
- [ ] `reports/1_solved_issues.md` (issue resolution log, in Chinese)
- [ ] `reports/2_validation.md` (validation results, in Chinese)
- [ ] `reports/3_final_config.md` (final configuration summary, in Chinese)
- [ ] `logs/` folder containing complete training logs (e.g., `train.log`, `worker.log`, `vllm.log`)
- [ ] `checkpoints/` folder containing saved model weights
- [ ] `converted_data/` folder containing converted data files and the conversion script (if data format conversion was performed)
- [ ] `run_scripts/` folder containing the actual launch scripts used (e.g., `run_v1.sh`, `run_v2.sh`; keep all versions and label them)

### Quality Gate
- [ ] Training completed successfully for at least a few steps (no persistent errors)
- [ ] Checkpoints saved correctly
- [ ] All report files are in Chinese and content is complete
- [ ] Output folder is self-contained and ready for handoff

## Troubleshooting Quick Reference

| Issue | Check | Solution |
|-------|-------|----------|
| Import errors | `pip show verl transformers` | Reinstall VERL with `-e` |
| OOM | NPU memory usage | Reduce batch size, enable gradient checkpointing |
| Loss = 0 | Data format | Check `messages` key exists and is valid |
| NaN loss | Learning rate | Reduce LR, check data quality |
| Training stuck | Process status | Wait longer (NPU is slow) |
| Model not found | `config.json` | Set `trust_remote_code=True` |

For detailed troubleshooting, see `references/troubleshooting.md`.