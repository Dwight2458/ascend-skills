---
name: ascend-modelslim-quant
description: "Analyze and run Ascend ModelSlim PTQ for HuggingFace-style models targeting vllm-ascend. Use for ModelSlim support analysis, configuration, execution, and validation, including CPU normalization of supported FP8 checkpoints with floating inverse scales, typed UE8M0 scales, U8-backed E8M0 scales such as MXFP8, or explicitly declared packed E2M1 FP4 experts. Trigger dequantization only on explicit request or proven tensor/scale mappings; skip it for directly quantizable BF16/FP16 inputs."
---

# Ascend ModelSlim Quantization

## Language Policy

- Keep skill documentation and internal references in English.
- Conduct all user-facing questions, confirmations, progress updates, and final reports in Chinese.

## Purpose

Produce a validated, self-contained model for `vllm-ascend` through one of three routes:

1. Quantize an unquantized BF16/FP16 HuggingFace checkpoint directly with ModelSlim PTQ.
2. Normalize a supported FP8 or mixed FP8/packed-FP4 checkpoint to BF16 on CPU, validate it, then run ModelSlim PTQ.
3. When the user explicitly requests only dequantization, stop after validated BF16 output.

Never run quantized-weight normalization merely because this skill was invoked.

## Required Inputs

- `model_path`: source checkpoint directory.
- `output_path`: final quantized output, or BF16 output for an explicit dequant-only task.

For an FP8-to-PTQ pipeline, use a separate `bf16_staging_path`. If it is omitted, derive a new non-existing sibling path and report it before execution.

Optional inputs include `modelslim_src_path`, `modelslim_pkg_path`, `quant_method`, `service_mode`, `device`, `calibration_data`, `dequant_tp_size`, `dequant_block_size`, `dequant_layout_config`, `max_shard_size_gb`, `cpu_threads`, `dry_run`, and `force_adapt`.

## Route Gate

Classify the source from `config.json`, `model.safetensors.index.json`, and every safetensors header before checking phase-specific environments.

This common classification needs a safetensors header reader, but it does not require PyTorch, CANN, `torch_npu`, or an NPU. Require CPU PyTorch only after the FP8 branch is proven necessary.

| Evidence | Route |
|---|---|
| BF16/FP16 floating weights, no supported quantized weights or scale tensors | Direct PTQ; do not load or run dequantization resources |
| Supported FP8 tensor dtype plus one valid `*.weight_scale_inv` per FP8 weight | CPU dequantization required before PTQ |
| E4M3 `*.weight` plus E8M0 `*.scale`, with `scale_fmt=ue8m0` and a proven block grid | CPU UE8M0 dequantization required before PTQ |
| E4M3 `*.weight` plus U8-backed E8M0 scale codes, with explicit `mxfp8` 1x32 metadata or `scale_fmt=ue8m0` and a proven block grid | CPU U8/E8M0 dequantization required before PTQ |
| I8-packed E2M1 `*.weight` plus E8M0 `*.scale`, with `expert_dtype=fp4` and exact 1x32 layout | CPU packed-FP4 dequantization required; may coexist with the preceding FP8 route |
| User explicitly asks for FP8 dequantization | Inspect first; execute only if the checkpoint passes the FP8 gate |
| ModelSlim quantized output or another deployment-ready quantized format | Stop; do not recursively quantize |
| FP8 metadata conflicts with tensor dtypes, orphan scales, missing shards, or unproven scale layout | Block; do not guess or mutate weights |

If the dequantization gate is entered, read `references/dequantization.md` completely before execution. Otherwise, do not run its scripts or perform its CPU, memory, disk, TP-layout, or post-dequant checks.

## Core Principles

1. **Conditional preprocessing**: dequantization is a gated input-normalization phase, not a default step.
2. **No NPU dependency for dequantization**: use CPU PyTorch, host memory, and local storage only. Check NPU and ModelSlim only when entering PTQ.
3. **Fail closed on layout ambiguity**: require a proven one-to-one weight/scale mapping and exact block or verified TP-row layout.
4. **Read-only source**: never edit source weights, source indexes, or source config in place.
5. **Distinct outputs**: source, BF16 staging, and final quantized output must be different paths.
6. **Bounded memory**: stream dequantized tensors into output shards; decode packed FP4 in row chunks; never retain the full BF16 model in RAM.
7. **Self-contained output**: preserve every non-scale tensor and required auxiliary file, including nested non-quantized safetensors, with checksum verification.
8. **Single proven source format**: block mixed FP8 plus non-FP8 quantization metadata and nested quantized assets instead of stripping component metadata.
9. **Structural and numerical validation**: readable files and complete keys are necessary but not sufficient; verify dtype, shape, scale mapping, sampled calculation, and readback.
10. **PTQ first**: default to post-training quantization, not QAT.
11. **vllm-ascend first**: reject MindIE-only modes such as W8A16, W8A8C8, W4A8C8, sparse modes, and unverified PDMIX.
12. **Official practice first**: prefer runtime `lab_practice` configurations and never combine unverified algorithms.
13. **Deployment-group atomicity**: keep fused or packed groups at one verified precision unless the exact mixed mode is supported.
14. **Minimal adaptation**: allow aliases and compatibility shims only after reference-model semantic checks; do not rewrite core implementations.
15. **Evidence-driven script adaptation**: derive tensor names, shapes, shard counts, block sizes, and layouts from the actual checkpoint. If a proven format is not implemented, copy the relevant script into a task workspace, adapt that copy from documented tensor evidence, add a focused validation case, and dry-run it before execution. Never add model-name conditions or mutate source weights.

## Unified Workflow

| Step | Action |
|---|---|
| 1 | Validate source and destination paths; reject overlapping or non-empty outputs |
| 2 | Classify source checkpoint and choose direct PTQ, FP8/FP4 normalization, dequant-only, or blocked route |
| 3 | Run only the environment checks needed by the chosen route |
| 4 | For quantized input only, validate source index, shard headers, tensor set, format consistency, auxiliary assets, weight/scale pairing, layouts, memory, and complete output disk budget |
| 5 | For quantized input only, run CPU streaming dequantization with calculation-time matching checks |
| 6 | For quantized input only, validate BF16 index, shards, keys, shapes, dtypes, logical byte count, sampled values, normalized config, and auxiliary-file SHA-256 checksums |
| 7 | Read normalized model architecture and determine text/multimodal plus dense/MoE topology |
| 8 | Scan runtime `lab_practice` and source registrations for the exact model, algorithm, service mode, engine, and hardware tuple |
| 9 | Decide support level: native, alias, similar, or not recommended |
| 10 | Select the algorithm and calibration data; estimate output size, devices, time, memory, and disk |
| 11 | Generate configuration and simulate layer coverage plus fused/packed group consistency |
| 12 | Execute ModelSlim PTQ unless `dry_run` or dequant-only |
| 13 | Validate quantized files, tensor coverage, realized precision, group integrity, and size |
| 14 | Run a `vllm-ascend` smoke test when the inference environment is available |
| 15 | Produce the Chinese final report with explicit passed, failed, and unverified items |

Read `references/workflow.md` for the route-aware workflow and validation rules.

## Dequantization Commands

Run the analyzer before the converter. Both tools recompute the same plan; the converter never trusts a stale analysis report.

```bash
python3 scripts/analyze_checkpoint.py \
  --model-path "${MODEL_PATH}" \
  --output-path "${BF16_STAGING_PATH}" \
  --json-output "${ANALYSIS_JSON}"

python3 scripts/dequant_fp8_to_bf16.py \
  --input-dir "${MODEL_PATH}" \
  --output-dir "${BF16_STAGING_PATH}" \
  --max-shard-size-gb 5
```

Only add `--tp-size`, `--block-size`, metadata override flags, or `--layout-config` after verifying why checkpoint metadata is insufficient or wrong. See `references/dequantization.md`.

## Default PTQ Policy

| Scenario | Default |
|---|---|
| Text service mode | `modelslim_v1` |
| Multimodal service mode | `multimodal_vlm_modelslim_v1` |
| Dense INT8 | Runtime verified W8A8 practice, per-channel symmetric weights |
| INT4 | Follow the matching runtime `lab_practice` configuration, usually SSZ-based |
| Multimodal scope | Quantize the verified text tower; preserve unsupported vision/audio towers |
| MoE router/gate/control path | Preserve original precision unless explicitly verified |
| Fused/packed groups | Assign one verified precision to the complete group |

Read `references/policy.md` for support sorting, calibration, grouping, and tuning rules.

## User Interaction Rules

Proceed without asking when paths are safe, the source route is proven, the model is natively supported, and the algorithm is unique or specified.

Ask in Chinese before execution when any of these applies:

- The output or staging directory is non-empty.
- Multiple materially different PTQ algorithms remain.
- Adaptation, a metadata override, or an explicit TP layout file is required.
- A task-local converter change is required for a proven but not yet implemented format.
- The requested mode is experimental or conflicts with `vllm-ascend`.
- Resource checks fail and the user must select another path or machine.

Do not ask about dequantization for a checkpoint classified as direct PTQ input; skip the branch.

## Validation Gates

- Do not pass FP8 output to ModelSlim until every dequantization preflight and post-write check passes.
- Do not call file completeness a semantic or accuracy pass.
- Do not deploy quantized output until all original model tensors are accounted for as quantized tensors or intentionally preserved tensors.
- Mark smoke or benchmark validation as `unverified` when the required environment or dataset is unavailable.
- Clean and rerun the complete affected phase after changing layout rules, block size, TP size, adapters, YAML, include/exclude rules, or quantization algorithms. Never patch generated weights to simulate a rerun.

## Final Report

Write the report in Chinese. Include task input, chosen route, only the environment checks actually triggered, source integrity, optional dequantization plan/result/validation, model and support analysis, size and resource estimates, PTQ plan and command, execution result, output integrity, deployment check, and risks.

For direct PTQ inputs, omit dequantization sections entirely. For `dry_run`, label commands as suggested commands and omit post-execution claims.

## References

- `references/workflow.md`: route selection, environment separation, architecture analysis, PTQ coverage, output validation, and deployment checks.
- `references/dequantization.md`: FP8 gate, CPU resource planning, generic matching rules, streaming execution, and pre/post validation. Read only when the gate triggers.
- `references/policy.md`: ModelSlim defaults, runtime practice selection, YAML parsing, calibration, and group-aware fallback.
- `references/execution.md`: command templates, dependency handling, failure recovery, and cleanup rules.
- `references/tp_cross_file_fp8_case.md`: an anonymous TP-aware and cross-file FP8 example; never treat its dimensions as generic defaults.
