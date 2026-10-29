# Python / NumPy 本地发现协议

> 适用：`op-ascend-env`、`op-test-gen`、`op-compile-debug`，以及需要复核缓存解释器路径的上层编排。
>
> 目标很单一：先复用已缓存的可用解释器，再按固定顺序搜索本地环境，找不到就明确失败，不要自动安装 `numpy`。

## 统一规则

1. **先消费缓存**：优先使用已有的 `python_numpy_path` / `PYTHON` / `.python_numpy.path`。
2. **逐项验证**：每个候选解释器都必须通过 `python -c "import numpy"`。
3. **只找本地环境**：只搜索当前机器上已有的 conda、venv、PATH 解释器。
4. **禁止自动安装**：除非用户显式要求准备环境，否则不要执行 `pip install numpy`、`conda install numpy`。
5. **失败要结构化**：找不到时，返回可读的环境错误，而不是继续往下跑。

## 标准搜索顺序

顺序为：已缓存路径 / `PYTHON` → 当前 conda/venv → conda 中名为 `ascend-mind` 的环境 → 其它 conda env → 常见 conda 根目录（优先 `envs/ascend-mind`）→ PATH 中的 `python3/python`。不要求交互式执行 `conda activate ascend-mind`，只要能直接调用对应 `bin/python` 并成功 `import numpy` 即可。

```bash
find_python_with_numpy() {
  local py found=""

  while IFS= read -r py; do
    [ -x "$py" ] || continue
    if "$py" -c "import numpy" >/dev/null 2>&1; then
      found="$py"
      break
    fi
  done < <(
    {
      [ -n "$PYTHON" ] && printf '%s\n' "$PYTHON"
      [ -n "$CONDA_PREFIX" ] && printf '%s\n' "$CONDA_PREFIX/bin/python"
      [ -n "$VIRTUAL_ENV" ] && printf '%s\n' "$VIRTUAL_ENV/bin/python"

      if command -v conda >/dev/null 2>&1; then
        conda env list 2>/dev/null | awk 'NF && $1 == "ascend-mind" {print $NF "/bin/python"}'
        conda env list 2>/dev/null | awk 'NF && $1 !~ /^#/ && $1 != "ascend-mind" {print $NF "/bin/python"}'
      fi

      printf '%s\n' \
        "$HOME/miniconda3/envs/ascend-mind/bin/python" \
        "$HOME/anaconda3/envs/ascend-mind/bin/python" \
        "$HOME/mambaforge/envs/ascend-mind/bin/python" \
        "$HOME/miniforge3/envs/ascend-mind/bin/python" \
        "/opt/conda/envs/ascend-mind/bin/python"

      printf '%s\n' \
        "$HOME/miniconda3/bin/python" \
        "$HOME/anaconda3/bin/python" \
        "$HOME/mambaforge/bin/python" \
        "$HOME/miniforge3/bin/python" \
        "/opt/conda/bin/python"

      find "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/mambaforge" "$HOME/miniforge3" "/opt/conda" \
        -path '*/bin/python' \( -type f -o -type l \) 2>/dev/null

      command -v python3 2>/dev/null
      command -v python 2>/dev/null
    } | awk 'NF'
  )

  [ -n "$found" ] || return 1
  printf '%s\n' "$found"
}
```

## 记录约定

| 使用方 | 记录位置 | 约定 |
|---|---|---|
| `op-ascend-env` | `environment.json.tools.python_numpy_path` | 找到就写绝对路径，找不到写 `null` |
| `op-test-gen` | 生成的 `run.sh` / `PYTHON` 环境变量 | 运行时显式调用选中的解释器 |
| `op-compile-debug` | `$OP_DIR/.python_numpy.path` | 复用同一解释器跑编译后的测试 |
| `op-dev` | 只做缓存复核 | 不重新定义搜索逻辑，只验证缓存仍可用 |

## 失败处理

- 若缓存路径失效，按上面的标准搜索顺序重新找一次。
- 若所有候选都失败，写入 `python_numpy_missing` 或等价的结构化失败项。
- 找不到可用解释器时，不继续执行测试或编译修复循环。
