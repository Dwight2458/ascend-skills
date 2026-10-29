# aclnn 适配指南 (路径 A 专用)

> 路径 A (op-plugin aclnn) 的详细操作指南。SKILL.md 的 Step A.1-A.5 按需读取本文件。
> 路径 B/C 不走 op-plugin 仓,不用本文件;路径 B 注册方式见 SKILL.md §路径 B。

## 目录

- §1 准备 op-plugin 仓库
- §2 YAML 注册 (Section 划分 / official / custom / gen_opapi / 多变体 / 反向传播)
- §3 运行 codegen
- §4 适配代码编写
- §5 Meta dispatch 注册（可选）

---

## §1 准备 op-plugin 仓库

### Clone 仓库

```bash
OP_PLUGIN_REPO="<op-plugin-repo-dir>"
git clone --branch "${OP_PLUGIN_BRANCH}" https://gitcode.com/Ascend/op-plugin.git "$OP_PLUGIN_REPO"
cd "$OP_PLUGIN_REPO"
```

### 验证环境

```bash
source /usr/local/Ascend/ascend-toolkit/set_env.sh
python3 -c "import torch; print(torch.__version__)"
python3 -c "import torch_npu; print(torch_npu.__version__)"
bash gencode.sh ${PYTORCH_VERSION} python3
```

remote 模式在远程服务器上执行以上命令。

### op-plugin 分支配套表

| op-plugin 分支 | PyTorch 版本 |
|---------------|-------------|
| master | 主线（v2.10 等） |
| 7.3.0 | v2.6.0 / v2.7.1 / v2.8.0 / v2.9.0 |
| 7.2.0 | v2.7.1 |
| 7.1.0 | v2.1.0 |

> **时效提示**：本表截至文档最后维护时间。最新配套关系**以 op-plugin / torch_npu 仓 README 为准**：
> https://gitcode.com/Ascend/op-plugin/blob/master/README.md
>
> 配套表也整理在 `platform.md`，含 CANN 版本对应。

---

## §2 YAML 注册

文件：`op_plugin/config/op_plugin_functions.yaml`

### Section 划分（很多人翻车的地方）

op_plugin_functions.yaml **按顶层 section 组织**，新算子必须放对 section：

```yaml
official:
  - func: cumsum(...)                  # 标准 PyTorch op 的 NPU 实现
    op_api: all_version

custom:
  - func: npu_my_op(...)               # NPU 专有算子
    op_api: all_version
    exposed: all_version

acl_op:
  - func: ...                          # 仅 acl_op 路径,不走 aclnn
```

**重要**：本文件其余示例都假定你**已经在对应 section 下**。例如下方 "official 类型" 的 `- func:` 行实际是 `official:` section 下的子项。

**不要重复写顶层 section**：同一个 YAML 文件只能有一个 `official:`、一个 `custom:`、一个 `acl_op:`。重复写 `custom:` 这类顶层 key 时，普通 YAML 解析会静默覆盖前面的条目，导致 codegen 找不到已添加的算子；提交前用 `OP_PTA_SKILL_DIR="<op-pta-skill-dir>"; python3 "$OP_PTA_SKILL_DIR/scripts/validate_yaml_entry.py" <yaml> <op_name>` 检查。

### official 类型（标准 PyTorch op 的 NPU 实现）

放在 `official:` section 下：

```yaml
official:
  - func: cumsum(Tensor self, int dim, *, ScalarType? dtype=None) -> Tensor
    op_api: all_version
```

字段说明：
- `func`：ATen 函数签名，**必须与 PyTorch 的 native_functions.yaml 完全一致**（逐字符匹配，包括空格）
- `op_api: all_version`：所有 PyTorch 版本都使用 aclnn 路径
- `gen_opapi:`：可选，简单算子可自动生成 .cpp

### custom 类型（NPU 专有算子）

放在 `custom:` section 下：

```yaml
custom:
  - func: npu_my_op(Tensor self, float alpha) -> Tensor
    op_api: all_version
    exposed: all_version    # 暴露为 torch_npu.npu_my_op()
```

`exposed: all_version` 让 Python 端可以直接 `torch_npu.npu_my_op(...)` 调用（不需要 `torch.ops.npu.npu_my_op(...)`）。

### gen_opapi 自动生成（简单算子无需手写 .cpp）

```yaml
official:
  - func: abs(Tensor self) -> Tensor
    op_api: all_version
    gen_opapi:
      out:
        size: self
        dtype: self
      exec: aclnnAbs
```

`gen_opapi` 字段会让 codegen 直接生成 `AbsKernelNpuOpApi.cpp`，跳过手写。

### 多变体注册

同一算子的 `out` / `inplace` 变体需分别注册：

```yaml
official:
  - func: cumsum(Tensor self, int dim, *, ScalarType? dtype=None) -> Tensor
    op_api: all_version
  - func: cumsum.out(Tensor self, int dim, *, ScalarType? dtype=None, Tensor(a!) out) -> Tensor(a!)
    op_api: all_version
  - func: cumsum_(Tensor(a!) self, int dim, *, ScalarType? dtype=None) -> Tensor(a!)
    op_api: all_version
```

### 反向传播注册（可选）

文件：`op_plugin/config/derivatives.yaml`

```yaml
- name: cumsum(Tensor self, int dim, *, ScalarType? dtype=None) -> Tensor
  self: cumsum_backward(grad, self, dim)
  version: all_version
```

**注意 backward 函数本身的存在性**：
- `cumsum_backward` 引用的函数**必须存在**，否则 codegen 通过但运行时 backward 不生效
- 可能位置：PyTorch 内建 backward（`aten/src/ATen/native/native_functions.yaml`）/ op-plugin 自己实现（在 `op_plugin/ops/opapi/` 下加一个 `CumsumBackwardKernelNpuOpApi.cpp`）

---

## §3 运行 codegen

```bash
OP_PLUGIN_REPO="${OP_PLUGIN_REPO:-<op-plugin-repo-dir>}"
cd "$OP_PLUGIN_REPO"
bash gencode.sh ${PYTORCH_VERSION} python3
```

验证：
```bash
grep "${OP_NAME_SNAKE}" op_plugin/OpApiInterface.h
grep "${OP_NAME_SNAKE}" op_plugin/OpInterface.cpp
```

若使用了 `gen_opapi`，验证还应包括生成的 `.cpp`：
```bash
ls op_plugin/ops/opapi/${OP_NAME_CAMEL}*.cpp
```

---

## §4 适配代码编写

创建文件：`op_plugin/ops/opapi/${OP_NAME_CAMEL}KernelNpuOpApi.cpp`

参考模板见 `../assets/aclnn_template.cpp.tpl`（替换所有 `${VAR}`），编码要点见 `memory.md`。

**关键判定**（写代码前必须做）：

```bash
# 判定 DO_COMPATIBILITY 是否需要保留
grep -n "${OP_NAME_SNAKE}\b" op_plugin/AclOpsInterface.h
```

- 有声明 → 保留 `DO_COMPATIBILITY` 行
- 无声明 → **删除** `DO_COMPATIBILITY` 行（否则编译失败 KB-PTA-002）

---

## §5 Meta dispatch 注册（可选，torch.compile 必需）

若需支持 `torch.compile`，在 `op_plugin/python/meta/_meta_registrations.py` 中注册：

```python
# official 算子
@impl(m_aten, "${op_name_snake}")
def ${op_name_snake}_meta(self, *args, **kwargs):
    return torch.empty_like(self)

# custom 算子
@impl(m, "npu_${op_name_snake}")
def npu_${op_name_snake}_meta(self, *args, **kwargs):
    return torch.empty_like(self)
```

多输出 / shape 推导复杂时需按实际逻辑写。

> 路径 B/C 的 Meta backend 通过 C++ `TORCH_LIBRARY_IMPL(<NS>, Meta, m)` 注册，**不要混用**。
