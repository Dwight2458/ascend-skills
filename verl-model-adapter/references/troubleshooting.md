# VERL SFT/GRPO Troubleshooting Guide

Complete reference for common problems encountered during VERL SFT (Supervised Fine-Tuning) and GRPO (Group Relative Policy Optimization) training on Ascend NPU.

---

## Table of Contents

1. [Environment Issues](#1-environment-issues)
2. [Model Compatibility](#2-model-compatibility)
3. [VERL Import Errors](#3-verl-import-errors)
4. [Dataset Format Issues](#4-dataset-format-issues)
5. [Training Configuration](#5-training-configuration)
6. [Memory Issues](#6-memory-issues)
7. [Runtime Errors](#7-runtime-errors)
8. [Monitoring Issues](#8-monitoring-issues)

---

## 1. Environment Issues

### Problem 1.1: pyarrow Version Conflict

**Error Message:**
```
ImportError: cannot import name 'read_table' from 'pyarrow'
```

**Root Cause:** VERL's parquet dataset loader requires a specific pyarrow version.

**Solution:**
```bash
pip install pyarrow==24.0.0
```

**Verification:**
```bash
pip show pyarrow | grep Version
# Expected: Version: 24.0.0
```

---

### Problem 1.2: Missing tensordict

**Error Message:**
```
ModuleNotFoundError: No module named 'tensordict'
```

**Root Cause:** tensordict is a required VERL dependency.

**Solution:**
```bash
pip install tensordict==0.8.0
```

---

### Problem 1.3: transformers Version Too Old

**Error Message:**
```
KeyError: 'qwen3_5' is not a valid model type
```

**Root Cause:** New models (Qwen3, Qwen3.5) require transformers 5.x.

**Solution:**
```bash
pip install transformers==5.4.0 --ignore-installed
```

---

## 2. Model Compatibility

### Problem 2.1: Model Type Not in VERL Supported List

**Warning Message:**
```
Only support config type of dict_keys([...]), but got qwen3_5. MFU will always be zero.
```

**Root Cause:** VERL's MFU (Model FLOPs Utilization) calculator doesn't recognize the model type.

**Impact:** Training works fine, just no MFU metrics.

**Solution Options:**
1. **Ignore** - Training still works, just skip MFU monitoring
2. **Add support** - Extend VERL's model type list (advanced)

**Files to modify** (if adding support):
- `/workspace/verl/verl/workers/config.py` - Add model type to supported list

---

### Problem 2.2: Model Architecture Not Loading

**Error Message:**
```
AutoModel.from_pretrained() failed for model_type 'xxx'
```

**Root Cause:** transformers version doesn't support the architecture.

**Solution:**
1. Check latest transformers release for model support
2. Try `trust_remote_code=True` if model has custom code
3. Add `model.trust_remote_code=True` to VERL config

---

## 3. VERL Import Errors

### Problem 3.1: flash_attn Import Missing

**Error Message:**
```
ImportError: cannot import name 'is_flash_attn_greater_or_equal_2_10' from 'transformers.integrations'
```

**Root Cause:** VERL expects flash_attention integration API that changed in transformers 5.x.

**Solution:** Patch VERL model files with fallback lambda:

**Step 1: Find affected files:**
```bash
grep -r "is_flash_attn_greater_or_equal_2_10" /workspace/verl/verl/models/
```

**Step 2: Add fallback import:**
```python
# At the top of each affected file, modify the import:
try:
    from transformers.integrations import is_flash_attn_greater_or_equal_2_10
except ImportError:
    is_flash_attn_greater_or_equal_2_10 = lambda: False
```

**Known affected files:**
- `verl/models/transformers/qwen2_vl.py`
- `verl/models/transformers/glm4v.py`

---

### Problem 3.2: Other Import Errors

**Pattern:** Any `ImportError` from VERL imports.

**Debug steps:**
1. Check the import path is correct
2. Verify the module exists in VERL installation
3. Check for version mismatches
4. Try reinstalling VERL

---

## 4. Dataset Format Issues

### Problem 4.1: Missing 'messages' Column

**Error Message:**
```
KeyError: 'messages' column not found in dataset
```

**Root Cause:** VERL SFT trainer expects `messages` column with specific format.

**Required Format:**
```json
{
  "messages": [
    {"role": "user", "content": "question"},
    {"role": "assistant", "content": "answer"}
  ]
}
```

**Solution:** Convert dataset to messages format.

**Common conversions:**

**From RL format (prompt/response):**
```python
import pandas as pd

df = pd.read_parquet("rl_data.parquet")

def to_messages(row):
    return {
        "messages": [
            {"role": "user", "content": row["prompt"]},
            {"role": "assistant", "content": row["response"]}
        ]
    }

converted = df.apply(to_messages, axis=1).tolist()
pd.DataFrame(converted).to_parquet("sft_data.parquet")
```

**From Alpaca format (instruction/output):**
```python
def to_messages(row):
    instruction = row["instruction"]
    if row.get("input"):
        instruction += "\n" + row["input"]
    return {
        "messages": [
            {"role": "user", "content": instruction},
            {"role": "assistant", "content": row["output"]}
        ]
    }
```

---

### Problem 4.2: Invalid Message Structure

**Error Message:**
```
ValueError: messages must be a list of dicts with 'role' and 'content'
```

**Root Cause:** Message format doesn't match expected structure.

**Solution:** Validate and fix:
```python
# Validate dataset
for row in df['messages']:
    for msg in row:
        assert 'role' in msg, f"Missing 'role' in {msg}"
        assert 'content' in msg, f"Missing 'content' in {msg}"
        assert msg['role'] in ['user', 'assistant', 'system'], f"Invalid role: {msg['role']}"
```

---

## 5. Training Configuration

### Problem 5.1: torch.compile Not Supported

**Error Message:**
```
RuntimeError: FX tracing error - symbolic trace failed
[rankX]:W... is_ fx_ tracing will return true...
```

**Root Cause:** Ascend NPU doesn't support torch.compile. FSDP with torch.compile causes FX tracing issues.

**Solution:**
```bash
# Set in training config
engine.use_torch_compile=False
```

**Note:** This must be `False` for all NPU training.

---

### Problem 5.2: Wrong Device Configuration

**Warning Message:**
```
Detect setting config.trainer.device to cuda for Ascend NPU...
```

**Root Cause:** Default config uses 'cuda', but VERL auto-corrects to 'npu'.

**Solution:** Either:
1. Ignore - VERL auto-corrects
2. Set explicitly: `trainer.device=npu`

---

### Problem 5.3: Invalid Engine Type

**Error Message:**
```
ValueError: Unknown engine type 'xxx'
```

**Root Cause:** VERL supports specific engine types.

**Supported engines:**
- `fsdp` - Fully Sharded Data Parallel (recommended for NPU)
- `ddp` - Distributed Data Parallel

**Solution:** Use `engine=fsdp`

---

## 6. Memory Issues

### Problem 6.1: NPU Out of Memory (OOM)

**Error Message:**
```
RuntimeError: NPU out of memory. Allocated: X GB
```

**Root Cause:** Model + batch size + sequence length exceeds NPU memory.

**Memory formula:**
```
Memory ≈ Model_params × 2 (FP16) × batch × seq_len / num_gpus
```

**Solution:** Reduce memory usage:

**Option 1: Reduce max_length:**
```bash
data.max_length=512  # or lower
```

**Option 2: Reduce batch size:**
```bash
data.micro_batch_size_per_gpu=1
```

**Option 3: Enable memory optimizations:**
```bash
model.enable_gradient_checkpointing=True
model.enable_activation_offload=True  # if available
```

**Option 4: Reduce precision** (if supported):
```bash
engine.dtype=bfloat16  # or fp16
```

**Option 5: Increase tensor_model_parallel_size** (if supported):
```bash
actor_rollout_ref.rollout.tensor_model_parallel_size=8
```

---

### Problem 6.2: Host Memory (RAM) Full

**Error Message:**
```
perf/cpu_memory_used_gb: > 100GB
```

**Root Cause:** Large dataset loading or many workers.

**Solution:**
```bash
# Reduce data workers
data.num_workers=4

# Use smaller dataset chunks
data.train_max_samples=10000  # for testing
```

---

## 7. Runtime Errors

### Problem 7.1: Sequence Length Exceeds max_length

**Error Message:**
```
ValueError: sequence_length=565 larger than max_length=512
```

**Root Cause:** Dataset contains sequences longer than configured max_length.

**Solution:**
```bash
# Increase max_length with margin
data.max_length=640  # dataset_max + 64 margin

# Add truncation
data.truncation=right
```

**How to check dataset max length:**
```python
from transformers import AutoTokenizer
import pandas as pd

tokenizer = AutoTokenizer.from_pretrained("/path/to/model")
df = pd.read_parquet("/path/to/train.parquet")

max_len = max(
    len(tokenizer.apply_chat_template(m['messages']))
    for m in df['messages']
)
print(f"Max sequence length: {max_len}")
print(f"Recommended max_length: {max_len + 64}")
```

---

### Problem 7.2: Gradient Overflow/Underflow

**Error Message:**
```
train/grad_norm: NaN or inf
```

**Root Cause:** Numerical instability during training.

**Solution:**
```bash
# Enable gradient clipping
optim.clip_grad=1.0

# Check learning rate
optim.lr=1e-5  # start small
```

---

### Problem 7.3: Training Process Killed

**Observation:** Process disappears, no error in log.

**Root Cause:** Usually OOM killer or system limit.

**Debug steps:**
```bash
# Check system messages
dmesg | tail -50 | grep -i kill

# Check process status
ps aux | grep python

# Check NPU status
npu-smi info
```

---

## 8. Monitoring Issues

### Problem 8.1: Training Appears Stopped

**Observation:** No new output in log, but no error messages.

**Root Cause:** Ascend NPU training is slow (~40-60 seconds per step for 9B models).

**Verification:**
```bash
# Check process is still running
ps aux | grep verl | grep -v grep

# Check log for recent progress
grep "step:" train.log | tail -5

# Wait and check again (NPU is slow)
```

**Do NOT assume stopped** until:
1. Process is not running
2. Error message found
3. No progress for > 5 minutes

---

### Problem 8.2: Missing Metrics File

**Observation:** No JSONL metrics file created.

**Root Cause:** File logger may not be configured correctly.

**Solution:**
```bash
trainer.logger='["console","file"]'
```

**Check metrics location:**
```bash
# Default location
ls ${SAVE_PATH}/${project_name}/${experiment_name}.jsonl
```

---

### Problem 8.3: Loss Not Decreasing

**Observation:** `train/loss` stays high or increases.

**Root Cause:** Learning rate too high, or wrong data format.

**Solution:**
1. Lower learning rate: `optim.lr=1e-6`
2. Check dataset format is correct
3. Verify model is loading correctly

---

## GRPO-Specific Considerations

> **Note:** The GRPO-specific troubleshooting file was not found in the references directory. The following are general considerations for GRPO training based on VERL's architecture.

### GRPO Environment Setup

GRPO (Group Relative Policy Optimization) requires additional setup beyond SFT:

1. **Reward Model**: Ensure you have a trained reward model or use rule-based rewards
2. **Reference Model**: GRPO typically requires a reference model for KL divergence
3. **Actor-Critic Setup**: GRPO uses an actor-critic architecture

### Common GRPO Issues

1. **Reward NaN**: Check reward function for numerical issues
2. **KL Divergence Explosion**: Ensure reference model is properly initialized
3. **Policy Collapse**: Use appropriate entropy regularization

---

## Quick Diagnostic Script

Run this to diagnose common issues:

```bash
#!/bin/bash
# VERL SFT Diagnostic

echo "=== Environment ==="
pip show transformers | grep Version
pip show pyarrow | grep Version
pip show tensordict | grep Version

echo "=== NPU Status ==="
npu-smi info | head -20

echo "=== Training Process ==="
ps aux | grep verl | grep -v grep | wc -l

echo "=== Log Errors ===
grep -iE "(error|exception|oom|failed)" /path/to/train.log | tail -10

echo "=== Recent Progress ===
grep "step:" /path/to/train.log | tail -5
```

---

## Problem Documentation Template

When encountering new problems, document them:

```markdown
## Problem #N: [Title]

### Error Message
```
[exact error]
```

### Root Cause
[explanation]

### Solution
```bash
[fix commands]
```

### Files Modified
- [list of changed files]

### Status
- [ ] SOLVED / [ ] UNSOLVED
```

Save to: `PROBLEMS.md` in your project directory.

---

