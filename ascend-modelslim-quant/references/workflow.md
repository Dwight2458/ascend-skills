# Route-Aware Workflow Reference

## Contents

1. Master workflow
2. Source route and environment separation
3. Model architecture determination
4. ModelSlim support decision
5. PTQ coverage and group-consistency analysis
6. Quantized output validation
7. vllm-ascend deployment checks
8. Final report rules

## 1. Master Workflow

### Step 1: Validate Paths

Require a readable source directory with `config.json` and model weights. Source, BF16 staging, and final quantized output must resolve to different paths. Reject a non-empty output path until the user chooses cleanup, a new path, or cancellation.

### Step 2: Classify the Source

Inspect config, index, and safetensors headers before phase-specific environment checks.

| Classification | Evidence | Action |
|---|---|---|
| Direct PTQ | BF16/FP16 source, no supported quantized weights or scales | Skip all dequantization checks and continue with ModelSlim |
| Quantized normalization | Supported FP8 inverse scales, UE8M0 FP8 blocks, or explicitly declared UE8M0 packed FP4 with complete mappings | Read `dequantization.md`, normalize on CPU, then continue |
| Dequant-only | Explicit user request plus valid FP8 checkpoint | Normalize and validate, then stop before ModelSlim |
| Already quantized | ModelSlim deployment output or another final quantized format | Stop; do not recursively quantize |
| Blocked | Metadata/header conflict, incomplete files, unsupported format, ambiguous layout | Report exact failures and stop |

Do not infer the route only from `config.json`; tensor headers and file integrity are authoritative for actual storage.

### Step 3: Run Route-Specific Environment Checks

Run common checks first, then only the checks required by the chosen route.

### Step 4-6: Normalize Quantized Weights Only When Required

Run preflight, CPU streaming conversion, and post-write validation from `dequantization.md`. A failed or partially validated BF16 staging checkpoint cannot enter ModelSlim.

### Step 7: Determine Model Architecture

Use the direct source or validated BF16 staging path as the normalized model input.

### Step 8-10: Decide Support and Plan PTQ

Scan the installed ModelSlim source and runtime `lab_practice`, select a supported tuple, estimate resources, and validate calibration data.

### Step 11: Simulate Coverage and Groups

Resolve include/exclude rules against the actual tensor set and model deployment grouping before execution.

### Step 12: Execute PTQ

Run the generated ModelSlim command unless `dry_run` or dequant-only.

### Step 13-14: Validate and Smoke Test

Validate the quantized model structurally and by realized precision. Run a `vllm-ascend` smoke test when the environment is available.

### Step 15: Report

Report the selected route and only the checks that actually ran.

## 2. Source Route and Environment Separation

### Common Checks

| Check | Method | Pass condition |
|---|---|---|
| Python | `which python3` and `python3 --version` | Supported interpreter is available |
| Safetensors header reader | Import `safetensors` without loading tensor data | Header inspection is available; PyTorch is not required yet |
| Source path | Resolve and list source directory | Readable and not an output path |
| Config | Parse `config.json` as structured JSON | Valid object |
| Weight storage | Inspect index and every safetensors header | Readable and internally consistent |
| Output paths | Resolve without creating or deleting | Distinct and safely writable |

The common classification check may inspect safetensors headers on CPU. It must not probe NPU availability.

### Dequantization Checks: Triggered Only for Supported Quantized Input

| Check | Pass condition |
|---|---|
| CPU PyTorch | Supports the stored FP8 dtype, E8M0 when present, and BF16 output |
| safetensors | Supports header slices, CPU reads, and writes |
| Host RAM | Meets the streaming peak estimate with safety margin |
| BF16 staging disk | Expected logical BF16 bytes plus copied auxiliary assets, metadata allowance, and at least 5% or 1 MiB safety slack |
| File integrity | Index, shards, keys, mappings, runtime dtypes, and auxiliary-file checksums agree |
| Format consistency | No mixed non-FP8 quantization metadata or nested quantized assets remain unhandled |
| Layout integrity | Every FP8 or packed FP4 weight has an exact scale and output-shape plan |

CANN, `torch_npu`, NPU devices, ModelSlim, and vLLM are not prerequisites for this phase.

### ModelSlim PTQ Checks: Triggered Only When PTQ Follows

| Check | Method | Pass condition |
|---|---|---|
| Python | Use the ModelSlim-compatible interpreter | Required version is satisfied |
| ModelSlim import | Import and print module location | Import succeeds from a real installation |
| ModelSlim source | Locate registrations and `lab_practice` | Source and YAML files are readable |
| CANN/torch_npu | Inspect installed versions | Compatible with the selected ModelSlim runtime |
| NPU devices | `npu-smi` and device visibility | Required devices are healthy and free enough |
| Calibration data | Parse selected dataset/input format | Required samples are readable |
| Quant output disk | Estimate from normalized input and algorithm | Sufficient free space |

If ModelSlim is unavailable but the normalized model is readable, analysis and command generation may continue. Mark execution as unavailable.

### Deployment Checks: Triggered Only for Smoke Test or Deployment

Check `vllm-ascend`, CANN, `torch_npu`, model code, and devices only when starting or validating inference.

## 3. Model Architecture Determination

### Modality Detection

| Priority | Condition | Result |
|---|---|---|
| 1 | `vision_config`, `visual_config`, or audio/omni sub-config exists | Multimodal |
| 2 | `architectures` contains VL, Vision, Multimodal, Audio, or Omni | Multimodal |
| 3 | Processor/preprocessor config exists and model code consumes it | Multimodal |
| 4 | None of the above | Text |

Do not classify solely from a processor file copied into an unrelated checkpoint; confirm config or model code when evidence conflicts.

### Topology Detection

| Priority | Condition | Result |
|---|---|---|
| 1 | `num_experts`, `num_local_experts`, or `n_routed_experts` is greater than 1 | MoE |
| 2 | `model_type` or architecture identifies MoE | MoE |
| 3 | Weight keys contain routed expert projections | MoE |
| 4 | None of the above | Dense |

Record shared experts, routed experts, router/gate tensors, MTP layers, hybrid attention, and separate modality towers. They affect coverage and deployment grouping.

### Model Family Normalization

Extract from `model_type`, architecture class, and repository name. Lowercase, remove size/instruction suffixes, normalize version punctuation, and append meaningful topology/modality qualifiers.

| Original | Normalized candidate |
|---|---|
| Qwen2ForCausalLM | `qwen2` |
| Qwen2.5 | `qwen2_5` |
| Qwen3 dense | `qwen3` |
| Qwen3 MoE | `qwen3_moe` |
| Qwen3.5 MoE | `qwen3_5_moe` |
| Qwen3-VL | `qwen3_vl` |
| DeepSeek-V3/R1 | `deepseek_v3` |
| DeepSeek-V3.2 | `deepseek_v3_2` |
| Kimi-K2.5 | `kimi_k2_5` |
| GLM-4.7 MoE | `glm4_moe` |
| GLM-5 | `glm_5` |

Search actual runtime directories and registrations after normalization. A static name mapping is a search aid, not proof of support.

## 4. ModelSlim Support Decision

Evaluate the full tuple:

```text
(model family, exact architecture, algorithm, service mode, deployment engine, hardware tag)
```

### Levels

| Level | Evidence | Action |
|---|---|---|
| Native | Exact registration and verified practice match | Proceed |
| Alias | Architecture is identical and only a recognized name alias differs | Explain alias and proceed after checks |
| Similar | Closest adapter requires compatibility work or semantic proof | Ask before adapting |
| Not recommended | Unsupported structure, engine conflict, or unverified algorithm | Stop or offer analysis-only experimental path |

The same model can be native for W8A8 and unsupported for W4A8. State support per algorithm and service mode.

### Runtime Practice Scan

1. Locate the installed ModelSlim source, not only the import path.
2. Enumerate matching `lab_practice` YAML files.
3. Parse `apiversion`, label bits, sparse/KV flags, verified tags, and ordered processes.
4. Inspect model registrations and adapter implementation.
5. Confirm the saver format and `vllm-ascend` compatibility.
6. Sort multiple matches using `policy.md`.

Do not rely solely on the static catalog in `policy.md`; it is a search snapshot.

## 5. PTQ Coverage and Group-Consistency Analysis

Before execution:

1. Extract every normalized source weight key.
2. Parse YAML with a structured parser.
3. Simulate ordered include/exclude matching.
4. Identify every tensor that remains in original precision.
5. Confirm the saver preserves those tensors.
6. Build candidate deployment groups from topology and vLLM packing behavior.
7. Assign one verified realized precision to each group.

### Candidate Groups

| Group | Typical members | Default rule |
|---|---|---|
| Attention QKV | Separate or fused Q/K/V projections | Protect or quantize consistently when deployment packs them |
| Routed experts | Expert gate/up/down or w1/w2/w3 projections | Treat the packed expert unit atomically |
| Shared experts | Shared expert projections | Evaluate separately from routed experts |
| Dense MLP | Gate/up/down projections | Check engine fusion before single-projection fallback |
| Router/control path | Gate, router, routing bias, indices | Preserve unless officially verified |
| Vision/audio tower | Modality-specific encoders | Quantize only through a verified multimodal practice |
| Projector/merger | Cross-modal projections and mergers | Preserve unless explicitly covered |
| MTP/speculative layers | MTP heads and blocks | Follow exact runtime support; do not assume main-model rules |

### Required Failures

Block execution on:

- An original tensor with no proven output representation.
- Unverified mixed precision inside a fused/packed group.
- A router or control tensor unintentionally matched by a broad rule.
- A layer fallback that protects only part of an engine-packed unit.
- YAML rule ambiguity whose ordering cannot be reproduced.
- A saver path that does not preserve excluded tensors.

## 6. Quantized Output Validation

### Self-Contained Directory

Require the final directory to contain quantized weights, quantization description, model config, tokenizer/model code, modality processors, and every intentionally unquantized weight.

### Tensor Coverage

Map every normalized input tensor to one of:

- Quantized weight plus required scale/offset metadata.
- Preserved floating tensor.
- Documented, verified transformation into a packed output tensor.

Any unmapped source tensor fails validation.

### Realized Precision and Group Integrity

Use `quant_model_description*.json`, output indexes, and safetensors headers to:

1. Count realized precision labels such as `FLOAT`, `W8A8_DYNAMIC`, or `W4A8`.
2. Confirm required scale and offset tensors for each quantized format.
3. Confirm preserved tensors have no unexpected quant metadata.
4. Re-check every group from pre-analysis against realized output precision.
5. Fail unverified mixed precision inside a fused or packed group.
6. Confirm router/gate/control tensors followed the plan.
7. Open every output safetensors header.

### Structural Versus Semantic Result

| Result | Meaning |
|---|---|
| Structural pass | Files, keys, dtypes, metadata, and groups are consistent |
| Smoke pass | Model loads and produces finite, non-empty output |
| Accuracy pass | Pre/post metrics meet target thresholds on relevant datasets |

Never promote a structural pass to an accuracy pass.

## 7. vllm-ascend Deployment Checks

### Mode Compatibility

| Mode | Default conclusion |
|---|---|
| W8A8 | Compatible when runtime practice and vLLM version match |
| W4A8 | Compatible only through a verified low-bit path |
| W8A16 | MindIE-only unless current runtime explicitly proves otherwise |
| W8A8C8 / W4A8C8 | Treat as MindIE-only unless current runtime proves otherwise |
| Sparse modes | Treat as MindIE-only unless exact engine/hardware support is verified |
| PDMIX | Treat as unverified for vLLM unless tags and implementation prove support |

### Deployment Requirements

1. Point vLLM to the self-contained quantized output.
2. Use the required Ascend quantization selector for the installed vLLM version.
3. Match CANN, `torch_npu`, vLLM, Transformers, and custom model code versions.
4. Choose tensor parallelism compatible with model topology and available devices.
5. Run a minimal prompt with the model's real tokenizer and chat template.

### Smoke Result

| Result | Grade |
|---|---|
| Loads and produces finite, reasonable output | Pass |
| Loads but output is empty, repetitive, non-finite, or abnormal | Fail semantic triage; structural status may remain pass |
| Load fails | Fail and diagnose |
| Environment unavailable | Unverified |

For abnormal output, check normalized BF16 baseline, adapter semantics, packed-group precision, realized quant metadata, and calibration before calling it ordinary accuracy loss.

## 8. Final Report Rules

Write in Chinese and include:

1. Inputs and resolved paths.
2. Source classification and chosen route.
3. Common environment checks.
4. Dequantization preflight, execution, and post-validation only if triggered.
5. Model architecture and normalized family.
6. Runtime practice matches and support level per algorithm/mode.
7. Resource and size estimates for phases that will run.
8. PTQ configuration, layer/group policy, and command.
9. Execution results.
10. Quantized output structure, coverage, realized precision, and size.
11. Deployment or smoke result.
12. Explicit risks, failures, and unverified items.

For direct PTQ, omit all dequantization sections rather than reporting irrelevant NPU-independent checks as `not applicable`.
