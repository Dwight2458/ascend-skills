# FP8 Dequantization Reference

Read this file only after the source gate detects supported FP8 block weights or the user explicitly requests dequantization. A BF16/FP16 direct-PTQ input must skip this entire reference and its checks.

## Contents

1. Gate and supported scope
2. CPU environment and resource planning
3. Pre-execution integrity validation
4. Weight and scale matching
5. Execution procedure
6. Post-execution validation
7. Generalization and stop conditions
8. Failure handling

## 1. Gate and Supported Scope

### Enter the Branch

Enter only when both statements are true:

1. Safetensors headers contain a supported quantized weight contract:
   - `F8_E4M3` or `F8_E5M2` plus one floating `*.weight_scale_inv`; or
   - `F8_E4M3` plus one `F8_E8M0` `*.scale` and `scale_fmt=ue8m0`; or
   - `F8_E4M3` plus U8-backed E8M0 codes, with either `quant_method=mxfp8`, `*.weight_scale_inv`, and exact 1x32 blocks, or `scale_fmt=ue8m0`, `*.scale`, and a proven block grid; or
   - I8-packed E2M1 FP4 plus one `F8_E8M0` `*.scale`, `scale_fmt=ue8m0`, and `expert_dtype=fp4`.
2. Every quantized weight has exactly one matching scale and a provable layout. FP8 uses the configured 2D block grid; packed FP4 uses one scale per row and 32 logical K elements.

An explicit user request to dequantize authorizes inspection, not blind execution. The checkpoint must still pass the same gate.

### Skip the Branch

Skip dequantization when tensor headers show directly usable BF16/FP16 weights and contain no supported quantized weights or scale tensors. Do not check dequantization CPU packages, memory, disk, TP metadata, or output staging paths in this route.

### Block the Branch

Block without writing output when any condition holds:

- `config.json` declares FP8 but headers contain no FP8 tensors.
- Quantized tensors exist without scales, or scales exist without supported base weights.
- E8M0 scales exist without explicit `scale_fmt=ue8m0` metadata.
- U8 scale tensors lack explicit `mxfp8` or `scale_fmt=ue8m0` metadata proving E8M0 semantics.
- An `mxfp8` checkpoint does not use E4M3 weights, E8M0 scales, and exact 1x32 blocks.
- An I8 weight is paired with E8M0 without explicit `expert_dtype=fp4` metadata.
- The index references missing keys/files or disagrees with actual shard headers.
- Duplicate or unindexed tensor keys exist.
- Weight or scale rank is unsupported.
- Scale columns do not match the FP8 block layout or packed-FP4 1x32 layout.
- Scale rows match neither standard layout nor a proven TP-row layout.
- A quantized tensor is not a supported 2D weight.
- FP8 tensors coexist with non-FP8 `quantization_config` objects.
- A nested safetensors asset contains FP8 tensors or inverse scales that are outside the proven main weight map.
- An unindexed `.bin`, `.pt`, `.pth`, or `.ckpt` weight-like file cannot be validated generically.
- A source asset is a symlink whose target cannot be covered by the checkpoint integrity contract.
- Source and output paths overlap.
- Host memory or disk checks fail.

Do not classify these cases as ordinary direct-PTQ input.

## 2. CPU Environment and Resource Planning

### Dependencies

Dequantization is CPU-only. It requires:

- Python 3.10 or newer.
- A CPU-capable PyTorch build exposing the source FP8 dtype and `float8_e8m0fnu` when typed UE8M0 scales are present. U8-backed E8M0 decoding does not require the typed E8M0 dtype.
- `safetensors` with header slicing and PyTorch serialization support.
- Sufficient host RAM and local/shared storage.

It does not require CANN, `torch_npu`, an Ascend device, `npu-smi`, ModelSlim, or vLLM. Check those only if PTQ or deployment follows.

### Disk Planning

Reserve at least:

```text
expected BF16 tensor bytes
+ copied auxiliary-file bytes
+ rewritten config/index/report allowance
+ max(5% safety margin, 1 MiB)
```

For a complete FP8-to-PTQ pipeline, also reserve space for the final ModelSlim output while the source and BF16 staging checkpoint still exist. Never assume the source can be deleted before final PTQ validation.

### Memory Planning

The bundled converter streams tensors into bounded output shards. Its conservative peak estimate includes:

- The current source FP8 tensor.
- Its scale tensor.
- The current BF16 output tensor.
- One block-row calculation workspace.
- The buffered output shard.
- A safety margin for serialization and Python/PyTorch overhead.

Changing `--max-shard-size-gb` changes both the shard count and peak host-memory requirement. Lower it when RAM is constrained. A single tensor larger than the limit still requires a larger shard and enough memory for that tensor.

## 3. Pre-Execution Integrity Validation

Run:

```bash
python3 scripts/analyze_checkpoint.py \
  --model-path "${MODEL_PATH}" \
  --output-path "${BF16_OUTPUT}" \
  --json-output "${ANALYSIS_JSON}"
```

Place `ANALYSIS_JSON` outside `MODEL_PATH`; the analyzer rejects reports inside the source checkpoint so inspection remains read-only.

The analyzer and converter both use `scripts/fp8_checkpoint.py`; execution recomputes the plan instead of trusting the JSON report.

### Source File Checks

Require all of the following:

1. `config.json` exists and parses as a JSON object.
2. Every `.safetensors` header opens successfully.
3. Tensor names are unique across all source shards.
4. If an index exists, its key set exactly matches actual shard headers.
5. Every index key maps to the file that actually contains the tensor.
6. No index-referenced file or tensor is missing.
7. No tensor present in a source shard is silently omitted from the index.
8. Nested non-quantized safetensors assets open successfully and are recorded for byte-for-byte copying.
9. Mixed quantization metadata, nested quantized assets, symlinks, and unindexed weight-like files are blocked before output creation.

When the index is absent, the analyzer may rebuild a weight map from unique shard headers and must report that fact as a warning.

### Tensor Set Checks

Partition source tensors into:

- FP8 weights that require conversion.
- I8-packed E2M1 FP4 weights that require unpacking and conversion.
- Matching inverse, typed UE8M0, or U8-backed E8M0 scales that will not be emitted.
- Unaffected tensors whose shape, dtype, and value must be preserved.

The expected output key set is exactly:

```text
all source keys - all validated inverse-scale and E8M0 scale keys
```

No other source tensor may be dropped.

### Configuration Checks

Read `quantization_config.weight_block_size` or a verified equivalent. If it is missing, require an explicit `--block-size` after manual inspection. For `.scale` UE8M0, require `scale_fmt=ue8m0`; do not infer direct-scale semantics from a filename alone. For U8 `weight_scale_inv`, require `quant_method=mxfp8` and exact 1x32 blocks. For packed FP4, additionally require `expert_dtype=fp4` and an exact `(M, K/32)` scale grid for an I8 storage tensor `(M, K/2)`. When any unrelated explicit non-FP8 `quantization_config` coexists with FP8 tensors, stop instead of recursively deleting all component metadata.

When a CLI block size conflicts with config metadata, block by default. Use `--allow-config-override` only when the user accepts a verified correction.

Read `metadata.tp_size` only as the scale-generation TP size. It does not prove that stored weights are TP-sharded. If a CLI TP size conflicts with metadata, block by default and require a verified `--allow-metadata-override` decision.

## 4. Weight and Scale Matching

### Standard Block Layout

For weight shape `(M, K)` and block size `(block_m, block_k)`, require scale shape:

```text
(ceil(M / block_m), ceil(K / block_k))
```

The dequantization formula is:

```text
bf16_weight[i, j] = bf16(fp8_weight[i, j]) * bf16(scale_inv[i // block_m, j // block_k])
```

### UE8M0 FP8 Layout

For an E4M3 weight `(M, K)` and E8M0 scale grid, use the same block indexing but treat `.scale` as a direct multiplier, never a reciprocal:

```text
bf16_weight[i, j] = bf16(fp8_weight[i, j]) * bf16(scale[i // block_m, j // block_k])
```

The E8M0 byte `e` represents `2^(e-127)` for codes 0 through 254; code 255 is NaN and must fail validation. Prefer `scale.to(torch.float32)` over manual bit decoding.

### U8-Backed E8M0 Layout

Some checkpoints store the same E8M0 code in a Safetensors `U8` container instead of a typed `F8_E8M0` tensor. Accept this only when metadata proves E8M0 semantics. Decode each code before block expansion:

```text
scale = 2^(u8_code - 127), u8_code = 0..254
u8_code = 255 -> invalid/NaN
```

For `quant_method=mxfp8`, require E4M3 weights, `weight_scale_inv`, and exact `(1, 32)` blocks. For `scale_fmt=ue8m0`, allow the configured block grid when the name, dtype, rank, and shape all match. The decoded scale is a direct multiplier even when the storage key ends in `weight_scale_inv`.

### UE8M0 Packed FP4 Layout

Require I8 storage shape `(M, K/2)`, E8M0 scale shape `(M, ceil(K/32))`, and the E2M1 finite lookup table:

```text
[0, 0.5, 1, 1.5, 2, 3, 4, 6, 0, -0.5, -1, -1.5, -2, -3, -4, -6]
```

Decode the low nibble before the high nibble along K, then calculate:

```text
bf16_weight[i, j] = bf16(fp4_value(packed[i, j // 2], j % 2) * scale[i, j // 32])
```

The BF16 output shape is `(M, K)`, so its K dimension is twice the stored I8 tensor's second dimension.

### TP-Row Layout

Some checkpoints calculate scale rows independently per TP rank and concatenate those scale rows while storing the complete weight tensor. In that case, global `ceil(M / block_m)` is too small because every rank rounds its own rows to a block boundary.

For verified row splits `r_0 ... r_n`, require:

```text
sum(r_i) = M
number of row splits = tp_size
scale rows = sum(ceil(r_i / block_m))
scale columns = ceil(K / block_k)
```

Automatic inference is allowed only when `M` is divisible by `tp_size` and equal row splits produce the exact observed scale shape.

### Non-Uniform TP Layout

When equal splits cannot be proven, provide an explicit layout JSON after checking model head/expert partitioning:

```json
{
  "rules": [
    {
      "pattern": "model.layers.*.self_attn.qkv_proj.weight",
      "row_splits": [3392, 3392, 3392, 3392]
    }
  ]
}
```

Patterns use shell-style matching. Exactly zero or one rule may match a tensor. Multiple matching rules are an error. A rule is accepted only when its row sum, split count, and resulting scale shape all match.

### Cross-File Pairing

Use the weight map to load a scale from a different shard when necessary. Do not assume file adjacency, EP filename patterns, or that `weight` and `weight_scale_inv` reside together.

### Calculation-Time Checks

Before multiplying:

1. Re-check runtime tensor shape, exact dtype, and byte size against the inspected header.
2. Confirm the weight runtime dtype is supported FP8 on CPU.
3. Confirm the scale is floating point and finite/non-negative, or a proven U8 E8M0 code tensor with no code 255.
4. Re-check block accounting across all weight rows and scale rows.

During calculation, independently verify selected positions at:

- The first and last element.
- Block boundaries.
- The tensor midpoint.
- Every TP row-split boundary.

Map each selected weight position to its expected scale position and require exact BF16 equality. This check runs for every converted tensor, not only the post-write sample.

## 5. Execution Procedure

Use a clean, separate output path:

```bash
python3 scripts/dequant_fp8_to_bf16.py \
  --input-dir "${MODEL_PATH}" \
  --output-dir "${BF16_OUTPUT}" \
  --max-shard-size-gb 5 \
  --verify-samples 32
```

Useful options:

| Option | Use |
|---|---|
| `--dry-run` | Re-run route, integrity, matching, memory, and disk checks without writing |
| `--cpu-threads N` | Bound or tune CPU parallelism |
| `--block-size M K` | Supply a verified size when config metadata is absent |
| `--tp-size N` | Supply verified scale-generation TP metadata |
| `--layout-config FILE` | Supply verified non-uniform TP row splits |
| `--max-shard-size-gb N` | Trade shard count against peak memory |
| `--verify-samples N` | Control the number of tensors sampled after writing |

The converter:

1. Repeats the complete preflight.
2. Creates an incomplete marker in the empty output directory.
3. Reads source tensors on CPU, one source file and one output tensor at a time; packed FP4 decoding uses bounded row chunks.
4. Loads cross-file scales through the index mapping.
5. Expands one scale row at a time rather than materializing a full weight-sized scale matrix.
6. Flushes bounded temporary shards.
7. Finalizes HuggingFace shard names and writes the index.
8. Copies the preflight auxiliary-file manifest, including nested non-quantized safetensors and custom code.
9. Verifies source stability plus source/output SHA-256 equality for every copied auxiliary file.
10. Removes the proven source quantization metadata, removes `expert_dtype=fp4` after packed experts are expanded, and sets the default dtype to BF16.
11. Runs post-write validation and removes the incomplete marker only after every check passes.

Unaffected tensors keep their source dtype and value. Validated FP8 weights become BF16, packed FP4 weights expand to their logical BF16 shape, and all paired scale tensors are removed.

## 6. Post-Execution Validation

Require all checks before passing the BF16 checkpoint to ModelSlim.

### Files and Index

1. `model.safetensors.index.json` parses successfully.
2. Every mapped shard exists, is non-empty, and has a readable safetensors header.
3. The mapped shard set equals the actual output safetensors set.
4. Each tensor appears exactly once and in the file named by the index.
5. Index `metadata.total_size` equals the logical tensor-byte sum calculated from output headers.
6. No incomplete marker remains.

### Weights

1. Output keys equal source keys minus all validated inverse and UE8M0 scales.
2. Every converted FP8 weight keeps the source shape and has BF16 dtype; every packed FP4 weight has BF16 dtype and doubles its stored K dimension.
3. Every unaffected tensor keeps its source shape and dtype.
4. No planned `weight_scale_inv` or UE8M0 `.scale` tensor remains.
5. No duplicate, missing, or unexpected output tensor exists.

### Numerical Readback

The converter retains exact BF16 bit fingerprints for a deterministic sample of converted tensors, then reads those values back from finalized shards. A mismatch fails validation.

This readback complements the calculation-time checks. It does not replace an inference smoke test or task-level accuracy evaluation.

### Auxiliary Files

Require the copied output to include exactly the preflight auxiliary-file manifest needed by the model. Verify each file's size and SHA-256 digest after copying. Confirm that copied config no longer declares the source FP8 quantization and points to BF16 as the default floating dtype.

The converter writes `dequantization_report.json` with the plan summary, resource observations, output shard manifest, and validation counts.

### Grades

| Grade | Meaning | Next action |
|---|---|---|
| Pass | Every preflight, conversion, structural, matching, and readback check passed | May enter ModelSlim PTQ |
| Blocked | Input mapping or resources are unproven before writing | Resolve the issue; do not write or quantize |
| Fail | Execution or post-write validation failed | Treat output as incomplete; clean it and rerun |

Do not use a partial dequantization result as ModelSlim input.

## 7. Generalization and Stop Conditions

Generality means deriving behavior from checkpoint evidence and stopping when evidence is insufficient. It does not mean adding model-name special cases or guessing layouts.

Treat bundled Python scripts as validated generic implementations, not immutable answers for every checkpoint. Derive names, dtypes, shapes, blocks, and shard mappings from the inspected checkpoint. When a new but fully documented encoding or layout is encountered, copy the affected script and tests to a task-local workspace, implement the smallest evidence-backed change there, run synthetic validation plus analyzer/converter dry-run on the real checkpoint, and report the adapted script path. Do not edit source weights or add model-name branches. Promote a task-local change back into the shared skill only after it is generalized and regression-tested.

The bundled implementation generalizes across:

- Standard HuggingFace shards and unique custom shard names.
- Indexed and index-less checkpoints with unique tensor keys.
- Cross-file weight/scale pairs.
- EP-separated experts whose tensor names remain globally unique.
- Standard block layouts.
- UE8M0 direct scales on proven FP8 block layouts.
- U8-backed E8M0 direct scales with explicit `mxfp8` or `scale_fmt=ue8m0` metadata.
- I8-packed E2M1 FP4 weights with explicit metadata and a proven 1x32 scale layout.
- Equal TP-row layouts proven by shape.
- Explicit verified non-uniform TP-row layouts.

Stop and adapt the tool deliberately for:

- Column-wise TP scale concatenation.
- Higher-rank or non-matrix FP8 tensors.
- Packed formats without one scale grid per logical weight.
- Scale encodings other than supported floating inverse scales, typed UE8M0, and proven U8-backed E8M0.
- Duplicate logical tensor names that require an explicit merge operation.
- Quantization formats whose dequantization formula differs from multiplication by `scale_inv`.

Add a new layout rule or adapter only with a concrete checkpoint, documented formula, source/output tensor contract, and a synthetic or real validation case.

## 8. Failure Handling

- If preflight fails, do not create output.
- If execution fails after output creation, keep the incomplete marker and report the exact tensor or file.
- Never resume from arbitrary partial shards; clean the output and rerun after fixing the root cause.
- Never patch the output index to hide missing tensors.
- Never copy source quantized tensors into a claimed BF16 output to satisfy key counts.
- Never weaken a shape/layout check solely to make conversion continue.
- If a layout override changes, rerun from a clean output directory and repeat all validations.
