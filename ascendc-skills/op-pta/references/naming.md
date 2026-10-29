# PTA Naming

Use this reference in op-pta Step 0 before writing YAML, schema, C++ filenames, or Python tests. Naming is hard to change after release, so check project convention before applying generic rules.

## 命名优先级

1. If the target project already has the operator name, use the project spelling.
2. If PyTorch / torch_npu has an established spelling, use that spelling.
3. Only when no convention exists, derive snake_case from CamelCase.

Check project convention first:

```bash
grep -i "${op_name_camel}\|${candidate_snake}" \
     ${PROJECT}/op_plugin_functions.yaml \
     ${PROJECT}/csrc/torch_binding.cpp 2>/dev/null
```

## 默认转换

```python
import re

def camel_to_snake(name: str) -> str:
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', name)
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s)
    return s.lower()
```

## 常见例外

| 输入 | 规则输出 | 项目惯用（优先） | 说明 |
|---|---|---|---|
| `LayerNorm` | `layer_norm` | `layer_norm` | 普通驼峰 |
| `RMSNorm` | `rms_norm` | `rms_norm` | acronym 整体 |
| `RmsNormQuant` | `rms_norm_quant` | `rms_norm_quant` | 普通组合 |
| `IncreFlashAttention` | `incre_flash_attention` | `incre_flash_attention` | torch_npu 常见写法 |
| `GeluV2` | `gelu_v2` | `gelu_v2` | 字母 + 数字加下划线 |
| `CumSum` | `cum_sum` | `cumsum` | PyTorch 把它当一个词 |
| `NGramSpecDecode` | `n_gram_spec_decode` | `ngram_spec_decode` | `ngram` 通常作为一个词 |
| `KVCacheStore` | `kv_cache_store` | `kv_cache_store` 或 `kvcache_store` | 看项目惯用 |

## 写入位置

- 路径 A：`op_plugin_functions.yaml`、`${OP_NAME_CAMEL}KernelNpuOpApi.cpp`、`test_${op_name_snake}.py`
- 路径 B：`${op_name_snake}_torch_adpt.h`、`ops.def("npu_${op_name_snake}...")`、Meta 注册、测试文件
- 路径 C：kernel 入口、`register.cpp` schema、CMake target 和测试文件
