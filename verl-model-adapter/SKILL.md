---
name: verl-model-adapter
description: "VERL Model Adapter for SFT and GRPO training on Huawei Ascend NPU. Adapt new HuggingFace models for VERL training (SFT + GRPO) on Ascend NPU hardware. Covers environment verification, model compatibility check, data format conversion, training configuration, OOM prevention, and validation."
---

# VERL Model Adapter (SFT + GRPO)

Adapt Hugging Face models to run VERL training (SFT and GRPO) on Huawei Ascend NPU with minimal friction.

## Supported Training Types

| Type | Description | Data Key | Has Response | Has Reward |
|------|-------------|----------|--------------|-----------|
| **SFT** | Supervised Fine-Tuning | `messages` | Yes (ground truth) | No |
| **GRPO** | Group Relative Policy Optimization | `prompt` + `reward_model` | No (generated) | Yes |

## Core Constraints

### Engine & Hardware
- **FSDP engine only** — Use FSDP with vLLM for inference. Do not use Megatron or any other engine.
- **`use_torch_compile` must be `False`** — Ascend NPU does not support `torch.compile()`.
- **Explicitly use NPU** — VERL auto-converts `cuda` to `npu`, but always specify the device explicitly in scripts to avoid ambiguity.

### Modification Boundaries
- **Only modify Python‑level code** — Never change drivers, CANN, or kernel code. Escalate operator incompatibilities immediately; do not patch system components yourself.

### Iteration & Deliverables
- **Start simple** — Short sequences, no LoRA. Get the pipeline running first.
- **Write overview before first training** — Create output directory and draft `overview.md` with known info (environment, model, planned config). Fill in results as training progresses.
- **Record after each attempt** — Update handoff docs immediately after every run (success or failure) before the next attempt. Document what changed, what error occurred (if any), and the outcome. Never run multiple attempts without recording in between.
- **Persist as much as you can** — but if the same issue occurs three times without resolution, log detailed info, show relevant logs, summarize work done, report to the user, and stop. Always update handoff docs before stopping.

### Background Execution (mandatory for long‑running training)
- **Always run training in a `tmux` session** — SSH disconnections will kill foreground processes.  If `tmux` is not installed, install it first


## Prepare Handoff
See [references/deliverables.md](references/deliverables.md) for the complete output directory structure and content guide.

## Model Analysis & Adaptation

Before training, analyse the model architecture to determine if it's a standard LLM or a VL (Vision-Language) model. VL models require additional adaptation code in VERL.

### LLM Models (text-only)
Standard text models work out of the box. No special adaptation needed.

### VL Models (Vision-Language)
VL models require VERL-specific adaptation code. When adapting a new VL model:

1. **Check existing support first** — VERL already includes adaptation for:
   - `qwen2_vl` / `qwen2_5_vl` → `verl/models/transformers/qwen2_vl.py`
   - `qwen3_vl` / `qwen3_vl_moe` → `verl/models/transformers/qwen3_vl.py`
   - `glm4v` → `verl/models/transformers/glm4v.py`
   - `kimi_vl` → `verl/models/transformers/kimi_vl.py`

2. **If the VL model is NOT yet supported**, create a new adaptation file in `verl/models/transformers/` following the existing patterns. Reference:
   - `monkey_patch.py` — Entry point for model patching (Ulysses SP, fused kernels)
   - `qwen3_vl.py` — Example of a complete VL model adapter (forward, RoPE, attention)

3. **VL adaptation typically involves**:
   - Registering model forward functions
   - Patching attention layers for Ulysses sequence parallelism
   - Implementing custom RoPE / position IDs for image tokens
   - Handling image-text mixed data in the forward pass

### Adaptation Checklist for New VL Models
- [ ] Check if model type is already in `verl/models/transformers/`
- [ ] If not, create `{model_name}.py` following existing patterns
- [ ] Register the new model type in `monkey_patch.py` → `apply_monkey_patch()`
- [ ] Implement: base forward, attention forward, RoPE index function
- [ ] Test with `use_remove_padding=True` and Ulysses SP
- [ ] Validate loss decreases (SFT) or reward improves (GRPO)

## Workflow Overview

The adapter follows a linear pipeline. Each step must be completed before moving to the next.

```
Collect Context → Verify Environment → Analyse Model → Prepare Data →
Choose Config → Run Training → Monitor & Debug → Validate → Handoff
```
Remember to update your documentation immediately.
Run five steps and stop by default, but follow the user's instruction if they specify otherwise.
For the detailed step-by-step checklist with all commands and code, see `references/workflow-checklist.md`.


### Key References

| Document | Purpose |
|----------|---------|
| `references/workflow-checklist.md` | Step-by-step operational checklist (this doc replaces SKILL.md for operations) |
| `references/data_handle.md` | SFT/GR data format reference and conversion examples |
| `references/sft_guide.md` | SFT configuration, OOM prevention, and troubleshooting |
| `references/grpo_guide.md` | GRPO configuration, vLLM + FSDP setup, and OOM prevention |
| `references/troubleshooting.md` | Common errors and fixes |

### Scripts

| Script | Purpose |
|--------|---------|
| `scripts/run_sft_template.sh` | SFT training launch script template |
| `scripts/run_grpo_template.sh` | GRPO training launch script template |
| `scripts/convert_data.py` | Data format conversion utility (SFT/GRPO) |

## Data Format Summary

### SFT Data (messages format)
```json
{
  "messages": [
    {"role": "system", "content": "You are a helpful assistant."},
    {"role": "user", "content": "Question?"},
    {"role": "assistant", "content": "Answer."}
  ]
}
```

### GRPO Data (prompt + reward_model format)
```json
{
  "data_source": "dataset_name",
  "prompt": [{"role": "user", "content": "Question?"}],
  "ability": "math",
  "reward_model": {"style": "rule", "ground_truth": "42"},
  "extra_info": {"split": "train", "index": 0}
}
```

## Training Configuration Principles

### SFT Configuration
- **Engine**: FSDP only
- **dtype**: bfloat16 recommended
- **`use_torch_compile`**: must be `False`
- **Gradient checkpointing**: Enable for memory optimization
- **Sequence packing**: Use `use_remove_padding=True` and `pad_mode=no_padding`

### GRPO Configuration
- **Algorithm**: `adv_estimator=grpo`
- **Rollout**: vLLM-based rollout with `gpu_memory_utilility` 0.4–0.8
- **Reference model**: `ref.param_offload=True` is mandatory
- **Gradient checkpointing**: Enable for memory optimization

### Memory Optimization Hierarchy (apply in order)
1. Reduce micro batch size
2. Enable gradient checkpointing
3. Enable activation offload
4. Enable parameter offloading
5. Reduce `gpu_memory_utilization` (GRPO)
6. Reduce max-length / sequence length
7. Increase `tensor_model_parallel_size`

## Monitoring Guidelines

### SFT — Monitor Loss
- Loss should decrease over time
- Loss = 0 or unchanged across steps indicates a problem
- NPU training is slow (~40–60s/step for 9B models) — do NOT assume training is stuck unless >5 min without progress

### GRPO — Monitor Reward
- Reward should improve over iterations
- Reward = 0 or unchanged across steps indicates a problem
- Watch for NaN losses (learning rate too high)
- Watch for policy collapse (entropy → 0)

## Finish Handoff
Polish and organize the content that needs to be handed off.
