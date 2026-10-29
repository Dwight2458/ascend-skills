# Execution Reference

## Contents

1. Route classification and CPU dequantization
2. ModelSlim command templates
3. ModelSlim multi-device strategy
4. Error recovery
5. ModelSlim installation and dependencies

## 1. Route Classification and CPU Dequantization

Run the analyzer before selecting an execution route:

```bash
python3 "${SKILL_DIR}/scripts/analyze_checkpoint.py" \
  --model-path "${MODEL_PATH}" \
  --output-path "${BF16_STAGING_PATH}" \
  --json-output "${ANALYSIS_JSON}"
```

The analyzer needs `safetensors` for header inspection. A direct BF16/FP16 route does not require PyTorch or any NPU package.

Interpret the gate literally:

- `SKIP`: do not create a BF16 staging path and continue directly to ModelSlim checks.
- `REQUIRED`: read `dequantization.md`, review resource/layout results, then run the converter.
- `BLOCKED`: stop; do not weaken matching or integrity checks.

### CPU Dequantization

```bash
python3 "${SKILL_DIR}/scripts/dequant_fp8_to_bf16.py" \
  --input-dir "${MODEL_PATH}" \
  --output-dir "${BF16_STAGING_PATH}" \
  --max-shard-size-gb 5 \
  --verify-samples 32
```

Use `--dry-run` to repeat all preflight checks without writing. Use `--cpu-threads` to control CPU parallelism. Do not set an NPU device or import CANN/`torch_npu` for this phase.

Only add these options with checkpoint-specific evidence:

```bash
--block-size <ROWS> <COLS>
--tp-size <N>
--layout-config <VERIFIED_LAYOUT_JSON>
--allow-config-override
--allow-metadata-override
```

The two override flags acknowledge a metadata conflict; they do not relax tensor shape validation.

### Dequantization Dependencies

Use a CPU Python environment with PyTorch FP8/BF16 support and `safetensors`. UE8M0 input additionally requires `torch.float8_e8m0fnu`. No NPU package is required. Verify:

```bash
python3 -c "import torch, safetensors; print(torch.__version__, safetensors.__version__)"
python3 -c "import torch; print(hasattr(torch, 'float8_e4m3fn'))"
python3 -c "import torch; print(hasattr(torch, 'float8_e8m0fnu'))"
```

## 2. ModelSlim Command Templates

### V1 Default (one-click quantization)

```bash
msmodelslim quant \
  --model_path ${MODEL_PATH} \
  --save_path ${SAVE_PATH} \
  --device ${DEVICE} \
  --model_type ${MODEL_TYPE} \
  --quant_type ${QUANT_TYPE} \
  --trust_remote_code True
```

### V1 with lab_practice config

```bash
msmodelslim quant \
  --model_path ${MODEL_PATH} \
  --save_path ${SAVE_PATH} \
  --device ${DEVICE} \
  --model_type ${MODEL_TYPE} \
  --config_path ${LAB_PRACTICE_YAML_PATH} \
  --trust_remote_code True
```

### V1 with tag (engine/hardware constraint)

Add `--tag vLLM-Ascend Atlas_A2_Inference` to narrow best-practice matching.

### V0 Python script (legacy fallback)

```bash
python3 ${QUANT_SCRIPT} \
  --model_path ${MODEL_PATH} \
  --save_directory ${SAVE_PATH} \
  --calib_file ${CALIB_FILE} \
  --w_bit ${W_BIT} \
  --a_bit ${A_BIT} \
  --device_type npu \
  --trust_remote_code True
```

Only use V0 when V1 has no support for the target model.

### vllm-ascend Deployment

Quantized output is deployed via vllm-ascend with:
- Model directory = quantized output directory (self-contained)
- Must use `--quantization ascend` parameter
- Other params (max_model_len, tensor_parallel_size) are deployment-specific

### Command Output Requirements

Every command output must include:
1. Command purpose
2. Key variable explanations
3. Whether it's an official/best-practice/experimental path
4. MindIE conflict warnings if applicable

## 3. ModelSlim Multi-Device Strategy

### When to Use Multiple Devices

| Model Size | Devices | Format |
|-----------|---------|--------|
| ≤14B | 1 | `--device npu:0` |
| 14B-32B | 1-2 | `--device npu:0,1` |
| 32B-72B | 2-4 | `--device npu:0,1,2,3` |
| 72B-200B | 4-8 | `--device npu:0,1,2,3,4,5,6,7` |
| 200B+ | 8+ | All available devices |

### Notes

- Use consecutive device IDs on same node
- Check device availability with `npu-smi`
- V0 scripts: use `ASCEND_RT_VISIBLE_DEVICES=0,1,2,3` environment variable
- Multi-device results should be identical to single-device (deterministic quantization)

## 4. Error Recovery

### Failure Stages

| Stage | Typical Errors |
|-------|---------------|
| Source classification | Index/header mismatch, duplicate keys, stale FP8 metadata |
| Dequant preflight | Missing scales, unsupported dtype/rank, ambiguous TP layout, insufficient RAM/disk |
| Dequant compute | Non-finite/negative scales, runtime header mismatch, numerical mapping failure |
| Dequant write/validation | Incomplete shard, key/shape/dtype mismatch, readback mismatch |
| Model loading | KeyError, ImportError, safetensors corruption |
| Calibration | OOM, timeout, NaN in activations |
| Quantization compute | NaN/Inf in scales, numerical overflow |
| Weight saving | Disk full, permission denied, incomplete files |

### Recovery Strategies

| Failure | Recovery | Auto-recoverable |
|---------|----------|-----------------|
| Source index/header mismatch | Repair or reacquire the source checkpoint; never patch around missing weights | No |
| Ambiguous scale layout | Derive a verified layout rule from architecture/sharding evidence | No |
| Dequant host OOM risk | Lower output shard size, reduce CPU concurrency, or move to a larger-memory host | No |
| Dequant disk shortage | Select a new staging filesystem with enough room for BF16 and later PTQ output | No |
| Dequant post-write failure | Preserve diagnostics, delete the incomplete output, fix root cause, rerun fully | No |
| OOM | Reduce calib samples (128→64→32), add devices, reduce max_length | Partially (sample reduction) |
| Model load - version mismatch | Downgrade transformers per config.ini requirement | Semi-auto (needs confirmation) |
| Model load - file corruption | Re-download weights, verify checksums | No |
| Calibration timeout | Reduce samples/max_length, check for abnormal sequences | Partially |
| NaN/Inf | Change outlier suppression algorithm, adjust activation granularity | No (report and suggest) |
| Disk full | Clear space or change output path | No |
| Permission denied | Fix directory permissions | No |

### Retry Policy

- Do not automatically retry dequantization with changed block size, TP size, or layout rules
- A dequantization retry must use a clean empty output directory
- Max 1 automatic retry after recoverable failure
- Must clean incomplete output files before retry
- If retry also fails: stop, output full diagnostic, suggest manual fix
- Never retry non-recoverable failures

### Log Analysis Patterns

| Pattern | Meaning |
|---------|---------|
| `out of memory\|MemoryError\|Killed` | OOM |
| `KeyError\|AttributeError\|ImportError` | Model/dependency issue |
| `nan\|inf\|overflow` | Numerical anomaly |
| `No space left\|IOError\|Permission denied` | Storage issue |
| `not supported\|not registered` | Model not in support matrix |
| `missing keys\|size mismatch` | Weight file problem |

### Abnormal Output Triage

If the quantized model loads but produces abnormal text, do not immediately classify it as ordinary accuracy loss. Triage in this order:

1. Confirm the BF16/reference baseline produces normal output with the same tokenizer, prompt template, and generation settings
2. Check custom adapter semantics, especially forward pass, routing, bias, top-k, and control-flow behavior
3. Check whether the quantization policy created mixed precision inside a fused or packed deployment group
4. Check `quant_model_description*.json` and the output index to confirm the planned group strategy was actually written
5. Check calibration data, outlier suppression, and activation granularity
6. Only after the above passes, run precision-convergence experiments or broader benchmark evaluation

### Output Directory Handling

- Source, BF16 staging, and final quantized output must be separate directories
- The dequant converter refuses non-empty output and leaves `.dequantization_incomplete` after a failed write/validation
- Never pass a directory containing that marker to ModelSlim
- Direct BF16/FP16 input must not create or populate a dequant staging directory
- If output dir exists and non-empty before execution: ask user (overwrite/change path/cancel)
- If output dir has incomplete files from previous failure: suggest cleanup then re-execute
- msmodelslim does NOT support checkpoint/resume — must re-execute from scratch
- If adapter code, yaml, include/exclude rules, quantization algorithm, or layer strategy changes: clean the target output directory and run full quantization again
- Do not patch generated quantized weights, index files, or description files to simulate a new quantization run

## 5. ModelSlim Installation and Dependencies

### msmodelslim Installation

```bash
git clone https://gitcode.com/Ascend/msmodelslim.git <target_dir>
pip install -e <target_dir> --no-build-isolation --no-deps
```

Signs of incomplete installation:
- `msmodelslim.__file__` is None
- No `.py` source files found
- No `lab_practice` directory
- Only `.so` files in CANN toolkit paths

### Dependency Version Management

**Core principle: downgrade environment dependencies to match msmodelslim requirements. Never modify msmodelslim's version constraints.**

```bash
# Check required version
grep "<model_adapter>" <msmodelslim_src>/config/config.ini

# Downgrade
pip install transformers==<required_version> --no-deps
```

Key notes:
- Use `--no-deps` to avoid cascading downgrades
- Record original version for post-quantization restoration
- Never modify config.ini version constraints

### Common Installation Issues

| Issue | Solution |
|-------|----------|
| ProxyError / No route | Use `--no-build-isolation --no-deps` |
| setuptools not found | `pip show setuptools` to verify |
| Permission denied | Use `--root-user-action=ignore` or venv |
| Source/install path conflict | Never run CLI from msmodelslim source directory |
