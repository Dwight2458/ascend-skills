# 平台环境

> 硬件规格和软件版本配套信息。
> 若已运行 `op-ascend-env` skill，优先读取其实际 `$WORKDIR/platform.md` 产物；本文件只作为**默认/兜底**。

---

## 硬件规格

| 芯片 | AI Core 数 | UB 可用 | GM 带宽 | npu-arch |
|------|-----------|---------|---------|----------|
| Ascend910B2 | 24 (Vector) | 192 KB | ~1.5 TB/s | dav-2201 (A2) |
| Ascend910B3 | 20 (Vector) | 192 KB | ~1.5 TB/s | dav-2201 (A2) |
| Ascend910_93 | 20 (Vector) | 192 KB | ~1.5 TB/s | dav-2201 (A3) |
| Ascend950 | 64 (Vector) | 240 KB | — | dav-3510 (A5) |

`npu-arch` 在路径 C 的 CMakeLists 中用：`-mcpu=${NPU_ARCH}`。

---

## 软件版本配套表

### PyTorch ↔ torch_npu ↔ CANN ↔ op-plugin 分支

> 截至本文件最后更新：以 op-plugin / torch_npu 仓最新 README 为准（每季度更新一次）。
> 不在此表的版本 → 查 https://gitcode.com/Ascend/op-plugin/blob/master/README.md

| PyTorch | torch_npu | CANN 推荐 | op-plugin 分支 |
|---------|-----------|-----------|---------------|
| 2.1.0 | 2.1.0.post* | 8.0.RC* | 7.1.0 |
| 2.6.0 | 2.6.0.post* | 8.1.RC* / 8.2 | 7.3.0 |
| 2.7.1 | 2.7.1.post* | 8.2.RC* | 7.2.0 / 7.3.0 |
| 2.8.0 | 2.8.0.post* | 8.2.RC* | 7.3.0 |
| 2.9.0 | 2.9.0.dev* | 8.2.RC* | 7.3.0 |
| 主线 v2.10 | dev | 主线 | master |

### CANN 软件包

- `Ascend-cann-toolkit_<VERSION>.run` — 安装在 `/usr/local/Ascend/ascend-toolkit/`
- `set_env.sh` 路径：`/usr/local/Ascend/ascend-toolkit/set_env.sh`
- 关键环境变量：`ASCEND_HOME_PATH` / `ASCEND_TOOLKIT_HOME` / `ASCEND_OPP_PATH`

### Python 依赖

```bash
# 路径 A: op-plugin 需要的额外依赖
pip install pyyaml decorator

# 路径 B/C: 自有项目通常已有
pip install torch==${PYTORCH_VERSION}
pip install torch_npu==${PYTORCH_VERSION}.postN
```

---

## 验证环境

```bash
# 1. CANN 环境
source /usr/local/Ascend/ascend-toolkit/set_env.sh
echo $ASCEND_HOME_PATH                    # 非空

# 2. PyTorch + torch_npu
python3 -c "import torch; print(torch.__version__)"
python3 -c "import torch_npu; print(torch_npu.__version__)"

# 3. NPU 可见
npu-smi info | head -20

# 4. (路径 A) op-plugin 仓 + gencode
OP_PLUGIN_REPO="<op-plugin-repo-dir>"
[ -d "$OP_PLUGIN_REPO" ] && cd "$OP_PLUGIN_REPO" && bash gencode.sh ${PYTORCH_VERSION} python3
```

如果以上任一步骤失败，先解决环境再开始接入。
