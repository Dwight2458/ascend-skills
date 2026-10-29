# Deliverables Specification

This document defines the output structure and content requirements for the VERL Model Adapter.

## Output Directory Structure

Each adaptation run creates a self-contained folder under `outputs/`. A top-level overview summarizes the run; detailed artefacts go into subdirectories.

```
outputs/
├── {model_name}_{date}/
│   ├── overview.md                    # Run overview: environment, model analysis, training summary (in Chinese)
│   ├── logs/                          # Full training logs (train.log, worker.log, vllm.log, etc.)
│   ├── checkpoints/                   # Model checkpoints (global_step_*, best, etc.)
│   ├── converted_data/                # Converted data files (if needed)
│   ├── run_scripts/                   # Launch scripts used (run_v1.sh, run_v2.sh, ...)
│   └── reports/
│       ├── 1_solved_issues.md         # Core document: every attempt, problem encountered, and solution (in Chinese)
│       ├── 2_validation.md            # Validation: loss/reward curves, metrics, checkpoint locations (in Chinese)
│       └── 3_final_config.md          # Final configuration summary and optimization advice (in Chinese)
```

## Content Guide (handoff documents are in Chinese)

### overview.md
- **Environment**: NPU model, CANN version, key Python packages
- **Model architecture**: tokenizer analysis
- **Training task**: SFT/GRPO
- **Overall result**: success/failure, final metrics
- **Key commands**: necessary launch commands

### logs/
- Full training logs for complete traceability

### checkpoints/
- Saved weights organized by step or validation run

### converted_data/
- Transformed training/validation data and the conversion script (if data was originally in another format)

### run_scripts/
- Exact shell scripts that were executed, including environment variables and launch flags. If multiple attempts were made, keep the different versions and label them.

### reports/1_solved_issues.md
- A chronological log of every attempt: what was changed, error messages, root cause, and the fix. This is the core document for reproduction and handoff.

### reports/2_validation.md
- Final training results: loss trend (or reward trend), key hyperparameters, checkpoint path used, and brief analysis.

### reports/3_final_config.md
- Complete working configuration (SFT/GRPO parameters), memory optimization notes, and suggestions for further tuning.

## Output Organization Principles

1. **Create a separate folder for each run** — named with model name and date.
2. **Place all generated artefacts in that folder** — do not scatter them elsewhere.
3. **Keep VERL source code modifications inside the VERL repository** — only record the changes in the outputs.
4. **All handoff documents must be in Chinese** — in line with project conventions.