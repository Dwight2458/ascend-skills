# Policy Reference

## Contents

1. Source normalization policy
2. Default quantization policy
3. Lab practice catalog snapshot
4. YAML parsing rules
5. Lab practice multi-hit sorting
6. Calibration data strategy
7. User override rules

## 1. Source Normalization Policy

### Route Selection

| Source evidence | Policy |
|---|---|
| BF16/FP16 tensors with no supported quantized weights or scales | Enter ModelSlim PTQ directly; do not trigger dequantization checks |
| Supported FP8 inverse scales, UE8M0 FP8 blocks, or explicit UE8M0 packed FP4 | Run CPU dequantization and pass all post-write checks before PTQ |
| Explicit dequantization request | Inspect first; execute only for a supported, proven layout |
| Existing ModelSlim quantized output | Do not recursively quantize or dequantize |
| Conflicting metadata, missing scales, unreadable shards, or ambiguous layout | Block rather than infer |

### Dequantization Defaults

| Item | Default |
|---|---|
| Compute device | CPU only |
| NPU/CANN check | Skip during dequantization |
| Source mutation | Forbidden |
| Output path | New, empty, and distinct from source/final PTQ output |
| Output tensor policy | FP8 and packed FP4 weights become BF16; unaffected tensors preserve dtype/value; paired scales are removed |
| Memory model | Streaming output with bounded shard buffer |
| Block size | Read from config; require explicit verified override if absent/conflicting |
| TP layout | Standard first; equal row splits only when shape proves them; otherwise require explicit verified rules |
| Post-write status | Pass only after index, shard, key, shape, dtype, byte-count, calculation, and readback checks |

### Dequantization Prohibitions

1. Never trigger dequantization for a directly quantizable BF16/FP16 input.
2. Never require or probe NPU resources for CPU dequantization.
3. Never infer a scale formula only from model name or filename patterns.
4. Never accept a quantized weight without exactly one proven scale tensor and layout contract.
5. Never treat `metadata.tp_size` as proof that stored weights are TP-sharded.
6. Never load the complete BF16 output model into host RAM.
7. Never continue after a source index/header mismatch or an ambiguous TP layout.
8. Never pass an incomplete or partially validated BF16 staging checkpoint to ModelSlim.

## 2. Default Quantization Policy

### Service Mode Selection

| Model Type | Default Mode | Fallback |
|-----------|-------------|----------|
| Text Dense | `modelslim_v1` | `modelslim_v0` (only if v1 has no support) |
| Text MoE | `modelslim_v1` | `modelslim_v0` |
| Multimodal VLM | `multimodal_vlm_modelslim_v1` | `modelslim_v1` |

### Algorithm Defaults

| Scenario | Default | Notes |
|----------|---------|-------|
| Dense text W8A8 | iter_smooth/flex_smooth + W8A8 per_channel | Throughput-oriented |
| Dense text W4 | Follow lab_practice (ssz) | Compression-oriented |
| MoE W8A8 | attn→W8A8, experts→W8A8 by deployment group, gate excluded | Stable path |
| MoE W4A8 | attn→W8A8, experts→W4A8/FP fallback by deployment group, gate excluded | Higher compression |
| Multimodal | Text tower only, vision tower FP16 | Default safe choice |

### Quantization Parameter Defaults

| Parameter | Default | Notes |
|-----------|---------|-------|
| Weight method | minmax | INT8 default |
| Weight scope | per_channel | Standard |
| Weight symmetric | True | Standard |
| Activation method | minmax | Start point |
| Activation scope | per_tensor (static) or per_token (dynamic) | per_token for mlp in MoE |
| INT4 weight method | ssz | Per lab_practice |

### What NOT to do by default

1. Never try all possible algorithms
2. Never rewrite framework code
3. Never force full quantization on unclear multimodal models
4. Never use unverified algorithm combinations
5. Never create mixed precision inside a fused or packed group unless that exact mode is verified
6. Never protect a single sensitive projection before checking whether it belongs to a packed group
7. Never infer deployable semantic correctness from file completeness alone
8. Never quantize router, gate, or control-path tensors without explicit verified support

## 3. Lab Practice Catalog (Static Snapshot)

> Source: msmodelslim 26.0.0.alpha01 | Date: 2026-06-01
> Runtime should verify against actual lab_practice/ directory

### Text Dense Models

| Family | Size | yaml | ver | w/a/s/kv | vllm | Key Strategy |
|--------|------|------|-----|----------|------|-------------|
| qwen2 | 7B | qwen2-7b-w8a8 | v0 | 8/8/F/F | OK | Full linear W8A8 |
| qwen2 | 72B | qwen2-72b-w8a8 | v0 | 8/8/F/F | OK | Full linear W8A8 |
| qwen2_5 | 7B | qwen2.5-7b-w8a8 | v0 | 8/8/F/F | OK | Full linear W8A8 |
| qwen2_5 | 32B | qwen2.5-32b-w8a8 | v0 | 8/8/F/F | OK | Full linear W8A8 |
| qwen3 | 14B | qwen3-14b-dense-w8a8 | v0 | 8/8/F/F | OK | anti_method=m4 |
| qwen3 | 32B | qwen3-32b-dense-w8a8 | v0 | 8/8/F/F | NO | pdmix=True, MindIE only |
| qwq | 32B | qwq-32b-w8a8 | - | 8/8/F/F | OK | Full linear W8A8 |
| glm_5 | - | glm_5_w8a8 | v1 | 8/8/F/F | OK | quarot+flex_smooth, verified vLLM_Ascend |
| glm_5 | - | glm_5_w4a8 | v1 | 4/8/F/F | OK | W4A8 ssz |
| deepseek-r1-distill | 7B | deepseek-r1-distill-qwen-7b-w8a8 | - | 8/8/F/F | OK | W8A8 |

### Text MoE Models

| Family | Size | yaml | ver | w/a/s/kv | vllm | Key Strategy |
|--------|------|------|-----|----------|------|-------------|
| qwen3_moe | 30B | qwen3-30b-w4a8-v1 | v1 | 4/8/F/F | OK | attn→W8A8, layer41-47 experts→W8A8 protected, rest→W4A8 ssz |
| qwen3_moe | 235B | qwen3-235B-w4a8-v1 | v1 | 4/8/F/F | OK | flex_smooth, attn→W8A8 dyn, experts→W4A8 ssz |
| qwen3_moe | 480B | qwen3-coder-480b-w4a8 | v1 | 4/8/F/F | OK | quarot+flex_smooth, layer0-4,57-61 protected |
| qwen3_5_moe | 35B-397B | qwen3_5_moe_w8a8 | vlm_v1 | 8/8/F/F | OK | attn→W8A8, experts→W8A8, mtp excluded |
| qwen3_5_moe | 397B | qwen3.5_moe_w4a8 | vlm_v1 | 4/8/F/F | OK | attn→W8A8, experts→W4A8 ssz |
| qwen3_next | 80B | qwen3-next-80b-a3b-w8a8 | v1 | 8/8/F/F | OK | flex_smooth, attn+experts→W8A8 |
| deepseek_v3 | 671B | deepseek_w4a8_per_channel | v1 | 4/8/F/F | OK | W4A8 per_channel |
| deepseek_v3_2 | - | deepseek_w8a8 | v1 | 8/8/F/F | OK | flex_smooth, attn→W8A8 static, mlp→W8A8 dyn |
| deepseek_v3_2 | - | deepseek_w4a8 | v1 | 4/8/F/F | OK | quarot+flex_awq_ssz, layer61 protected |
| deepseek_v4 | - | deepseek_w8a8 | v1 | 8/8/F/F | OK | quarot+flex_smooth, attn+ffn→W8A8 dyn |
| kimi_k2 | - | kimi_w8a8_quarot | v1 | 8/8/F/F | OK | quarot+flex_smooth, DeepSeek-like structure |
| kimi_k2_5 | - | kimi_w4a8 | vlm_v1 | 4/8/F/F | OK | attn→W8A8, experts→W4A8 ssz |
| glm4_moe | - | glm4_7_moe-w8a8-v1 | v1 | 8/8/F/F | OK | flex_smooth, attn+experts→W8A8 |

### Multimodal VLM

| Family | yaml | ver | vllm | Key Strategy |
|--------|------|-----|------|-------------|
| qwen3_vl | qwen3_vl_w8a8 | vlm_v1 | OK | quarot+iter_smooth, text tower W8A8, exclude down_proj/merger |
| qwen3_vl_moe | qwen3_vl_moe_w8a8 | vlm_v1 | OK | VLM + MoE W8A8 |
| qwen3_omni_moe | qwen3-omni-moe-w8a8 | vlm_v1 | OK | Omni MoE W8A8 |
| glm4_6v | glm4_6v_w8a8 | - | OK | W8A8 VLM |

### Default Templates

| yaml | Strategy | vllm |
|------|----------|------|
| default-w8a8 | iter_smooth + full linear W8A8 per_token (score=50) | OK |
| default-w8a16 | Weight-only W8A16 | NO (MindIE) |

### MoE Protection Layer Patterns

| Model | Protected Layers | Reason |
|-------|-----------------|--------|
| deepseek_v3/v3_2 | layer 61 | Last MoE layer, high output impact |
| qwen3-30b | layer 41-47 | Tail layers sensitive |
| qwen3-coder-480b | layer 0-4, 57-61 | Head and tail protection |

### Group-Aware Protection Policy

Sensitive-layer fallback must preserve deployment-engine grouping semantics:

| Group | Policy |
|-------|--------|
| Attention QKV | Treat Q/K/V as a candidate group; when tail attention is sensitive, prefer group-level fallback |
| Routed experts | Treat packed expert projections as atomic; quantize or protect the whole packed group unless mixed precision is verified |
| Shared experts | Evaluate separately from routed experts; projection-level fallback is allowed only when the deployment path supports it |
| Dense MLP | Protect output-side projections first, but respect gate/up/down fusion if the engine packs them |
| Router/control path | Keep in original precision by default |

Fallback order:

1. Fix adapter/config semantic mismatches
2. Adjust outlier suppression or smoothing algorithm
3. Adjust activation granularity and calibration data
4. Apply group-aware sensitive-layer fallback
5. Re-run full quantization and validate output group integrity

## 4. YAML Parsing Rules

### Top-level Structure

| Field | Meaning |
|-------|---------|
| `apiversion` | `modelslim_v0` / `modelslim_v1` / `multimodal_vlm_modelslim_v1` |
| `metadata.label` | w_bit, a_bit, is_sparse, kv_cache |
| `metadata.verified_tags` | Engine+hardware combinations verified |
| `spec.process` | Ordered pipeline of quantization steps |

### vllm-ascend Compatibility Quick Check

| Condition | Conclusion |
|-----------|-----------|
| is_sparse=True | MindIE only |
| kv_cache=True (c8) | Usually MindIE only |
| w_bit=8, a_bit=16 | MindIE only |
| verified_tags contains vLLM_Ascend | Confirmed compatible |
| pdmix=True (v0) | MindIE only |

### spec.process Pipeline Stages

| Stage | Purpose |
|-------|---------|
| quarot | Rotation matrix preprocessing, reduces outliers |
| flex_smooth_quant / iter_smooth | Outlier suppression between weights and activations |
| flex_awq_ssz | AWQ + SSZ joint optimization for W4 |
| group + linear_quant | Assign different qconfigs to layers by glob pattern |
| fa3_quant | KV Cache quantization |
| ascendv1_saver | Output serialization |

### Layer Matching Rules (group configs)

- Specific layer patterns (e.g., `model.layers.61.*`) take priority over wildcards (`*mlp.experts*`)
- Among same-specificity patterns, first match in config list wins
- Best practice: use explicit `exclude` in general rules to avoid ambiguity
- Independent linear_quant steps (outside group): last match wins (opposite of group behavior)

### Reconstructing Per-Layer Algorithm from YAML

1. Identify preprocessing (quarot, smooth)
2. Find all linear_quant steps (in group or standalone)
3. For each layer name, match against include/exclude rules
4. Unmatched layers → remain in FP16 (must be preserved in output)

## 5. Lab Practice Multi-Hit Sorting

When multiple yamls match, sort by priority:

| Priority | Rule |
|----------|------|
| 1 | Exact model match > fuzzy family match |
| 2 | vllm-ascend compatible > MindIE only |
| 3 | Non-PDMIX > PDMIX |
| 4 | W8A8 > W4A16 > others (unless user specified) |
| 5 | per_channel > per_tensor for weights |
| 6 | Newer version > older version |

If top-2 candidates differ significantly (e.g., W8A8 vs W4A16): list both and ask user.

## 6. Calibration Data Strategy

### When Calibration Data is Needed

| Mode | Needs Calibration | Reason |
|------|-------------------|--------|
| W8A8 (weight+activation) | Yes | Activation distribution collection |
| With outlier suppression | Yes | Activation statistics |
| GPTQ / AutoRound | Yes | Per-layer optimization |
| Pure MinMax weight-only (no smooth) | No | Only uses weight min/max |

### Source Priority

1. lab_practice yaml specifies `dataset` → use that
2. `lab_calib/` default datasets → use matching language/domain
3. User-provided custom data → validate format, warn about comparability

### Sample Count Recommendations

| Scenario | Samples | Notes |
|----------|---------|-------|
| Standard W8A8 | 128 | Balance precision and speed |
| W4 GPTQ | 128-256 | Low-bit needs more samples |
| Quick validation | 32 | Only to verify pipeline works |
| Precision-sensitive | 256-512 | When pursuing optimal accuracy |

### OOM Degradation

If calibration OOMs: reduce samples (128→64→32) → reduce max_length (2048→1024) → add devices.

## 7. User Override Rules

| User Specifies | Action |
|---------------|--------|
| Algorithm in supported range | Use directly |
| Algorithm NOT in supported range | Enter experimental path, explicit disclaimers |
| Service mode | Validate appropriateness, warn if mismatch |
| Adaptation request | Explain non-native status, find closest model, minimal adaptation only |
| Multiple algorithms | List supported set, explain cost, confirm before executing |
| Analysis only (dry_run) | Output analysis + suggested commands, do not execute |
| Direct execution | Still must complete analysis/judgment first |
| Explicit dequantization | Inspect checkpoint first; do not bypass the FP8 gate |
| Block/TP metadata override | Require a stated reason, matching evidence, and clean full rerun |
| Direct BF16/FP16 input | Skip the dequantization branch without asking |
