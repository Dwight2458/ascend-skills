# TP-Row and Cross-File FP8 Validation Case

Use this anonymous case only to understand matching behavior. Derive every dimension, block size, TP value, and file mapping from the checkpoint being processed.

## Contents

1. Scenario
2. TP-aware scale rows
3. Cross-file pairing
4. TP metadata interpretation
5. Mixed layouts
6. Execution example
7. Validation contract

## 1. Scenario

Consider a large sharded checkpoint with these properties:

| Property | Example value |
|---|---|
| Source dtype | FP8 E4M3 |
| Block size | 128 x 128 |
| Scale suffix | `.weight_scale_inv` |
| Scale-generation TP size | 4 |
| Source layout | Multiple expert-parallel shards plus shared tensors |
| Target | BF16 HuggingFace safetensors |

These values illustrate the checks. They are not converter defaults.

## 2. TP-Aware Scale Rows

Suppose one packed projection has:

```text
weight shape: [13568, 4096]
scale shape:  [108, 32]
block size:   [128, 128]
tp_size:      4
```

A global layout would predict only 106 scale rows:

```text
ceil(13568 / 128) = 106
```

The observed 108 rows can be valid when each TP rank independently rounds 3392 rows:

```text
row splits: [3392, 3392, 3392, 3392]
ceil(3392 / 128) = 27
4 * 27 = 108
```

Accept this layout only when the row splits sum to the weight rows, the split count equals `tp_size`, and the calculated scale shape exactly matches the stored scale.

## 3. Cross-File Pairing

A weight and its inverse scale may reside in different shards:

```text
model.layers.N.mlp.experts.E.up_proj.weight
  -> expert-shard-0.safetensors

model.layers.N.mlp.experts.E.up_proj.weight_scale_inv
  -> expert-shard-1.safetensors
```

Use `model.safetensors.index.json` to resolve both files. Do not pair tensors by filename proximity, shard number, or directory order.

## 4. TP Metadata Interpretation

An index value such as `tp_size=4` may describe scale generation rather than physical weight sharding. A stored tensor can still contain complete model dimensions.

Never infer rank-local weight storage from TP metadata alone. Confirm it from actual tensor shapes and the weight map.

## 5. Mixed Layouts

One checkpoint can contain both TP-row and standard block layouts:

```text
projection A: weight [13568, 4096], scale [108, 32] -> TP-row layout
projection B: weight [14848, 4096], scale [116, 32] -> standard layout
```

Plan each weight independently. Do not select one layout mode for the entire checkpoint.

Non-FP8 embeddings, normalization tensors, biases, output heads, and modality components must retain their source shape, dtype, and value.

## 6. Execution Example

```bash
python3 scripts/analyze_checkpoint.py \
  --model-path /path/to/source-checkpoint \
  --output-path /path/to/bf16-checkpoint \
  --detailed

python3 scripts/dequant_fp8_to_bf16.py \
  --input-dir /path/to/source-checkpoint \
  --output-dir /path/to/bf16-checkpoint \
  --max-shard-size-gb 5 \
  --verify-samples 32
```

Provide `--layout-config` only when equal TP row splits cannot be proven from metadata and shapes.

## 7. Validation Contract

Require all of the following:

```text
output keys = source keys - validated inverse-scale keys
all converted FP8 weights = BF16 with unchanged shapes
all unaffected tensors = unchanged shapes and dtypes
index tensor map = actual output tensor map
index total_size = logical output tensor bytes
calculation-time boundary samples = exact BF16 match
post-write readback samples = exact BF16 bit match
auxiliary-file manifest = complete with matching SHA-256 digests
```

Only a complete structural and numerical pass may enter ModelSlim PTQ. Inference quality still requires a smoke test and task-relevant evaluation.
