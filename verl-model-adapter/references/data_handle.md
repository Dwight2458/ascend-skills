# VERL Data Format Guide

This document explains the data formats required for running SFT (Supervised Fine-Tuning) and GRPO (Group Relative Policy Optimization) training in VERL. It covers math and non-math datasets, LLM and multimodal models, and single-turn and multi-turn scenarios.

---

## Table of Contents

1. [Overview](#overview)
2. [SFT Data Format](#sft-data-format)
3. [GRPO Data Format](#grpo-data-format)
4. [Data Fields Explained](#data-fields-explained)
5. [Math vs Non-Math Datasets](#math-vs-non-math-datasets)
6. [LLM vs Multimodal Datasets](#llm-vs-multimodal-datasets)
7. [Single-Turn vs Multi-Turn](#single-turn-vs-multi-turn)
8. [Data Processing Examples](#data-processing-examples)
9. [Quick Reference](#quick-reference)

---

## Overview

VERL uses **parquet files** for training data. The key difference between SFT and GRPO is:

| Aspect | SFT | GRPO |
|--------|-----|------|
| **Purpose** | Supervised fine-tuning | Reinforcement learning |
| **Data Key** | `messages` | `prompt` + `reward_model` |
| **Response** | Contains ground truth response | Model generates response |
| **Reward** | Not required | Required for evaluation |

---

## SFT Data Format

### Basic Structure

SFT data uses the `messages` format (similar to OpenAI API):

```python
{
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is the capital of France?"},
        {"role": "assistant", "content": "The capital of France is Paris."}
    ]
}
```

### Required Configuration

When running SFT training, specify:

```bash
data.messages_key=messages
```

### Example: GSM8K SFT

See [gsm8k_multiturn_sft.py](gsm8k_multiturn_sft.py):

```python
data = {
    "messages": [
        {
            "role": "user",
            "content": question,
        },
        {
            "role": "assistant",
            "content": answer_raw,  # Ground truth answer
        },
    ],
}
```

### Example: Multi-turn SFT

See [multiturn.py](multiturn.py):

```python
{
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is the capital of France?"},
        {"role": "assistant", "content": "The capital of France is Paris."},
        {"role": "user", "content": "And what about Germany?"},
        {"role": "assistant", "content": "The capital of Germany is Berlin."},
    ]
}
```

### Example: Multimodal SFT

See [pokemon.py](pokemon.py):

```python
{
    "messages": [
        {"role": "user", "content": "Describe this image..."},
        {"role": "assistant", "content": "This is a Pokemon character..."}
    ]
}
# Images are stored in the original dataset structure
```

---

## GRPO Data Format

### Basic Structure

GRPO data uses the `prompt` format with reward information:

```python
{
    "data_ource": "dataset_name",
    "prompt": [
        {"role": "system", "content": "You are a math expert..."},
        {"role": "user", "content": "Solve this problem..."}
    ],
    "ability": "math",
    "reward_model": {
        "style": "rule",  # or "model"
        "ground_truth": "42"
    },
    "extra_info": {
        "split": "train",
        "index": 0,
        "question": "...",
        "answer": "..."
    }
}
```

### Required Configuration

When running GRPO training, the data should NOT have `messages` key (only `prompt`):

```bash
# GRPO uses prompt, not messages
data.train_files=$HOME/data/gsm8k/train.parquet
```

### Example: GSM8K GRPO

See [gsm8k.py](gsm8k.py):

```python
data = {
    "data_source": "openai/gsm8k",
    "prompt": [
        {
            "role": "user",
            "content": question,
        }
    ],
    "ability": "math",
    "reward_model": {"style": "rule", "ground_truth": solution},
    "extra_info": {
        "split": split,
        "index": idx,
        "answer": answer_raw,
        "question": question_raw,
    },
}
```

### Example: MATH Dataset GRPO

See [math_dataset.py](math_dataset.py):

```python
data = {
    "data_source": "DigitalLearningGmbH/MATH-lighteval",
    "prompt": [{"role": "user", "content": question}],
    "ability": "math",
    "reward_model": {"style": "rule", "ground_truth": solution},
    "extra_info": {"split": split, "index": idx},
}
```

---

## Data Fields Explained

### Core Fields

| Field | Required | Description |
|-------|----------|-------------|
| `messages` | For SFT | List of message objects with role and content |
| `prompt` | For GRPO | List of message objects (input to model) |
| `data_source` | For GRPO | Name of the dataset source |
| `ability` | For GRPO | Capability being trained (e.g., "math", "nlp", "alignment") |

### Reward Model Fields

| Field | Description |
|-------|-------------|
| `reward_model.style` | "rule" (rule-based) or "model" (model-based) |
| `reward_model.ground_truth` | The correct answer |
| `reward_model.eval` | Evaluation type (e.g., "multiple_choice") |
| `reward_model.choices` | Multiple choice options |

### Extra Info Fields

| Field | Description |
|-------|-------------|
| `extra_info.split` | Dataset split (train/test/validation) |
| `extra_info.index` | Unique identifier |
| `extra_info.question` | Original question |
| `extra_info.answer` | Original answer |

### Tool-Related Fields (for multi-turn with tools)

| Field | Description |
|-------|-------------|
| `extra_info.need_tools_kwargs` | Whether tools are needed |
| `extra_info.tools_kwargs` | Tool configuration |
| `extra_info.interaction_kwargs` | Interaction parameters |

### Multimodal Fields

| Field | Description |
|-------|-------------|
| `images` | List of image data (for VLM training) |

---

## Math vs Non-Math Datasets

### Math Datasets

Math datasets typically use **rule-based rewards** with exact answer matching:

```python
"ability": "math",
"reward_model": {
    "style": "rule",
    "ground_truth": "42"  # Exact answer
}
```

**Example datasets:**
- GSM8K: Grade school math problems
- MATH: Competition-level math problems
- AIME: American Invitational Mathematics Examination

**Processing:** Extract final answer using patterns like `#### 42` or `\boxed{42}`

### Non-Math Datasets

Non-math datasets can use either **rule-based** or **model-based** rewards:

#### Rule-based (for exact answers)

```python
"ability": "alignment",
"reward_model": {
    "style": "rule",
    "ground_truth": "Paris"
}
```

#### Model-based (for subjective tasks)

```python
"ability": "nlp",
"reward_model": {
    "style": "model",
    "ground_truth": "chosen_response",  # Reference response
    "eval": "multiple_choice",
    "choices": ["option_a", "option_b", "option_c", "option_d"],
}
```

**Example datasets:**
- HellaSwag: Sentence completion
- HH-RLHF: Helpfulness and harmlessness

**Processing:** See [hellaswag.py](hellaswag.py) and [full_hh_rlhf.py](full_hh_rlhf.py)

---

## LLM vs Multimodal Datasets

### LLM (Text-Only) Datasets

LLM datasets contain only text:

```python
{
    "messages": [  # SFT
        {"role": "user", "content": "What is AI?"},
        {"role": "assistant", "content": "AI is..."}
    ]
}
```

**Example files:**
- [gsm8k_*.py](gsm8k_*.py) - Math problems
- [math_dataset.py](math_dataset.py) - MATH dataset
- [full_hh_rlhf.py](full_hh_rlhf.py) - HH-RLHF

### Multimodal (VLM) Datasets

Multimodal datasets include images:

```python
{
    "messages": [  # SFT
        {"role": "user", "content": "What do you see?"},
        {"role": "assistant", "content": "I see a cat..."}
    ],
    "images": [...]  # Image data
}
```

**Example files:**
- [geo3k.py](geo3k.py) - Geometry problems with images
- [pokemon.py](pokemon.py) - Pokemon images with captions

**Processing:** Images are extracted from the original dataset and stored alongside text.

---

## Single-Turn vs Multi-Turn

### Single-Turn

Single-turn has one user message and one assistant response:

```python
# SFT
{
    "messages": [
        {"role": "user", "content": "What is 2+2?"},
        {"role": "assistant", "content": "2+2 equals 4."}
    ]
}

# GRPO
{
    "prompt": [
        {"role": "user", "content": "What is 2+2?"}
    ],
    "reward_model": {"style": "rule", "ground_truth": "4"}
}
```

### Multi-Turn

Multi-turn has multiple rounds of conversation:

```python
{
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is the capital of France?"},
        {"role": "assistant", "content": "The capital of France is Paris."},
        {"role": "user", "content": "And Germany?"},
        {"role": "assistant", "content": "The capital of Germany is Berlin."}
    ]
}
```

### Multi-Turn with Tools

Multi-turn with tools includes tool definitions and calls:

```python
{
    "data_source": "openai/gsm8k",
    "prompt": [
        {
            "role": "system",
            "content": "You are a math expert. You should use the calc_gsm8k_reward tool..."
        },
        {
            "role": "user",
            "content": "Solve this problem..."
        }
    ],
    "ability": "math",
    "reward_model": {"style": "rule", "ground_truth": "42"},
    "extra_info": {
        "need_tools_kwargs": True,
        "tools_kwargs": {
            "calc_gsm8k_reward": {
                "create_kwargs": {"ground_truth": "42"}
            }
        },
        "interaction_kwargs": {
            "query": "Solve this problem...",
            "ground_truth": "42"
        }
    }
}
```

**Example files:**
- [gsm8k_multiturn_w_tool.py](gsm8k_multiturn_w_tool.py)
- [aime2024_multiturn_w_tool.py](aime2024_multiturn_w_tool.py)
- [geo3k_multiturn_w_tool.py](geo3k_multiturn_w_tool.py)

---

## Data Processing Examples

### 1. Process GSM8K for SFT

```bash
python examples/data_preprocess/gsm8k_multiturn_sft.py \
    --local_save_dir ~/data/gsm8k_sft
```

Output format:
```python
{
    "messages": [
        {"role": "user", "content": "Question..."},
        {"role": "assistant", "content": "Answer with reasoning... #### 42"}
    ]
}
```

### 2. Process GSM8K for GRPO

```bash
python examples/data_preprocess/gsm8k.py \
    --local_save_dir ~/data/gsm8k
```

Output format:
```python
{
    "data_source": "openai/gsm8k",
    "prompt": [{"role": "user", "content": "Question..."}],
    "ability": "math",
    "reward_model": {"style": "rule", "ground_truth": "42"},
    "extra_info": {...}
}
```

### 3. Process MATH Dataset for GRPO

```bash
python examples/data_preprocess/math_dataset.py \
    --local_save_dir ~/data/math
```

### 4. Process HH-RLHF for SFT/GRPO

```bash
# SFT
python examples/data_preprocess/full_hh_rlhf.py \
    --split sft \
    --local_save_dir ~/data/full_hh_rlhf/sft

# GRPO
python examples/data_preprocess/full_hh_rlhf.py \
    --split rl \
    --local_save_dir ~/data/full_hh_rlhf/rl
```

### 5. Process Multimodal Dataset (Geo3K)

```bash
python examples/data_preprocess/geo3k.py \
    --local_save_dir ~/data/geo3k
```

### 6. Process Multi-turn with Tools

```bash
python examples/data_preprocess/gsm8k_multiturn_w_tool.py \
    --local_save_dir ~/data/gsm8k_multiturn
```

---

## Quick Reference

### Training Commands

#### SFT Training

```bash
# LLM SFT
torchrun --standalone --nnodes=1 --nproc_per_node=8 \
    -m verl.trainer.sft_trainer \
    data.train_files=$HOME/data/gsm8k_sft/train.parquet \
    data.val_files=$HOME/data/gsm8k_sft/test.parquet \
    data.messages_key=messages \
    model.path=Qwen/Qwen2.5-7B-Instruct

# Multimodal SFT
torchrun --standalone --nnodes=1 --nproc_per_node=8 \
    -m verl.trainer.sft_trainer \
    data.train_files=$HOME/data/pokemon-gt4o-captions/train.parquet \
    data.messages_key=messages \
    model.path=Qwen/Qwen2.5-VL-7B-Instruct
```

#### GRPO Training

```bash
# Math GRPO
python -m verl.trainer.main_poo \
    algorithm.adv_estimator=grpo \
    data.train_files=$HOME/data/gsm8k/train.parquet \
    actor_rollout_ref.rollout.n=5 \
    actor_rollout_ref.model.path=Qwen/Qwen2.5-7B-Instruct
```

### Data Format Summary

| Training Type | Key Field | Has Response | Has Reward |
|--------------|-----------|--------------|------------|
| SFT | `messages` | Yes (ground truth) | No |
| GRPO | `prompt` | No (generated) | Yes |

### File Naming Convention

- Training data: `train.parquet`
- Validation data: `test.parquet` or `validation.parquet`
- SFT data: `<dataset>_sft/`
- GRPO data: `<dataset>/`

---

## Additional Resources

- SFT examples: [examples/sft/](examples/sft/)
- GRPO examples: [examples/grpo_trainer/](examples/grpo_trainer/)
- Data preprocessing: [examples/data_preprocess/](examples/data_preprocess/)
