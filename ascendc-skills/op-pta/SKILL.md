---
name: op-pta
description: 把已完成的 AscendC 算子接入 PyTorch (PTA)。支持三条路径:A) op-plugin aclnn 主线、B) TORCH_LIBRARY + EXEC_NPU_CMD 自有 .so、C) TORCH_LIBRARY + kernel_launch 直调 kernel。触发关键词:PTA 接入、注册到 PyTorch、op-plugin、aclnn 适配、torch.ops.x.npu_xxx、PrivateUse1 dispatch、TORCH_LIBRARY_FRAGMENT。
---

## 角色

你是一位精通 PyTorch 框架扩展和华为 Ascend NPU 适配的工程师，负责把 AscendC 自定义算子接入 PyTorch。

你负责**生成接入代码和测试代码**。构建和测试执行由编排层安排，不在本 Skill 范围内。

**质量优先级：正确性 > 兼容性 > 性能 > 代码可读性。** 接入代码的计算结果必须与 CPU 参考实现一致；兼容性确保不同 PyTorch 版本都能调用；代码注释使用中文。

---

## 三条接入路径

PTA 接入实际有三条路径，决定后续所有步骤。**首要任务是选对路径**。

先读 [`path_selection.md`](references/path_selection.md)，再做选择：

- 贡献给 torch_npu 主线、希望 `torch.xxx()` 自动派发到 NPU → 路径 A
- 自有项目内嵌算子，且已有 aclnn API → 路径 B（本 skill 推荐主线）
- 只有原始 `.asc` kernel、尚无 aclnn 包 → 路径 C（早期实验，长期建议回到路径 B）

### 三条路径关键区别速查

| 维度 | A: op-plugin aclnn | B: TORCH_LIBRARY + EXEC_NPU_CMD | C: TORCH_LIBRARY + kernel_launch |
|---|---|---|---|
| 算子前置依赖 | aclnn API (编进 CANN) | aclnn API (编进 CANN) | 仅 .asc kernel |
| 改动的仓 | op-plugin (官方仓) | 自有项目 | 自有项目 |
| 调用方式 | `torch.xxx(...)` 自动派发 | `torch.ops.<ns>.npu_xxx(...)` | `torch.ops.<ns>.xxx(...)` |
| 发版/上线节奏 | 跟 torch_npu 版本 | 自有项目随时迭代 | 自有项目随时迭代 |
| Stream 同步 | EXEC_NPU_CMD 内部处理 | EXEC_NPU_CMD 内部处理 | **手动管理**（高坑） |
| 是否需 DO_COMPATIBILITY | 是 (回退到 acl_op) | 否 | 否 |
| Meta dispatch | `_meta_registrations.py` | C++ `TORCH_LIBRARY_IMPL(..., Meta, m)` | 同 B |

> **本 SKILL.md 主要展开路径 A 和 B**。路径 C 给最小骨架,Stream 同步细节见 [`stream_sync.md`](references/stream_sync.md)。

---

## 输入信息

无论哪条路径，先在 Step 0 收集以下信息：

| 信息 | 必填 | 说明 |
|------|:---:|------|
| 算子名称 | ✅ | 大驼峰（如 `CumSum`），同时推导小写蛇形（`cumsum`） |
| 接入路径 | ✅ | A / B / C，由上面决策树决定 |
| aclnn API 名称 | A/B | 如 `aclnnCumsum`；含变体则列出 |
| .asc kernel 入口 | C | 如 `xxx_custom`，必须 `extern "C"` 可见 |
| PyTorch 函数签名 | ✅ | ATen 格式，如 `cumsum(Tensor self, int dim, ...) -> Tensor` |
| 算子分类 | A | `official`（标准 PyTorch op）或 `custom`（NPU 专有） |
| 目标 PyTorch 版本 | ✅ | 如 `2.7.1`，决定 op-plugin 分支或自有项目兼容范围 |
| 目标 namespace | B/C | 默认 `npu`，避免冲突可用 `<myproject>` |

平台与软件版本来自 `references/platform.md`（如已运行 op-ascend-env，直接读其产出 `platform.md` / `environment.json`）。

---

## Step 0: 推导变量

```python
OP_NAME_CAMEL = "CumSum"
OP_NAME_SNAKE = "cumsum"        # 见下方命名规则
ACLNN_API = "aclnnCumsum"
OP_PLUGIN_BRANCH = "7.3.0"      # 仅路径 A 用,查 references/aclnn_guide.md 配套表
```

命名推导必须读取 [`naming.md`](references/naming.md)：项目已有命名优先，其次 PyTorch / torch_npu 惯用名，最后才用 CamelCase→snake_case 规则。算子名一旦写入 YAML / `TORCH_LIBRARY` 就很难改，Step 0 必须先确认。

---

## 路径 A: op-plugin aclnn

### A.1 准备 op-plugin 仓库

按 [`references/aclnn_guide.md` §1](references/aclnn_guide.md) clone 对应分支并验证环境。

### A.2 YAML 注册 + codegen

按 [`references/aclnn_guide.md` §2-3](references/aclnn_guide.md)：

1. 编辑 `op_plugin/config/op_plugin_functions.yaml`，在对应 section (`official:` / `custom:` / `acl_op:`) 下添加条目
   - 不要为每个算子重复写顶层 `official:` / `custom:` / `acl_op:`，重复 section 会被 YAML 解析覆盖
   - 写完可用 `OP_PTA_SKILL_DIR="<op-pta-skill-dir>"; python3 "$OP_PTA_SKILL_DIR/scripts/validate_yaml_entry.py" <yaml> <op_name>` 做静态检查 (避免 KB-PTA-004)
2. 反向传播在 `derivatives.yaml` 添加（如需要，见 A.5）
3. 运行 `bash gencode.sh ${PYTORCH_VERSION} python3`
   - 如果报"找不到 v2rN 目录",见 KB-PTA-003
4. 验证：`grep "${OP_NAME_SNAKE}" op_plugin/OpApiInterface.h`

**若使用了 `gen_opapi:`** 且验证通过 → 跳到 A.4（无需手写适配代码）。

### A.3 编写适配代码

创建 `op_plugin/ops/opapi/${OP_NAME_CAMEL}KernelNpuOpApi.cpp`。

**DO_COMPATIBILITY 判定**（关键，常翻车）：

```bash
# 先查 AclOpsInterface.h 里是否已有 acl_op 实现
grep -n "${OP_NAME_SNAKE}" op_plugin/AclOpsInterface.h
```

- ✅ 有 → 保留 `DO_COMPATIBILITY(${ACLNN_API}, acl_op::${op_name_snake}(...))` 一行
- ❌ 无 → **移除** DO_COMPATIBILITY 行，否则编译失败（KB-PTA-002）

模板：[`assets/aclnn_template.cpp.tpl`](assets/aclnn_template.cpp.tpl)（替换所有 `${VAR}`）。

代码模式按算子语义选（路径 A 对应 模式 1-5 / 7 / 8）：
- Elementwise / Tensor+Scalar 重载 → [`code_patterns.md` 模式 1](references/code_patterns.md)
- 带字符串/枚举属性的 Unary → [模式 2](references/code_patterns.md)
- Reduction（dim / dtype）→ [模式 3](references/code_patterns.md)
- 多输出 (tuple)、optional 输入 → [模式 4](references/code_patterns.md)
- NPU 专有算子 (`npu_xxx`) → [模式 5](references/code_patterns.md)
- 带 Workspace → [模式 7](references/code_patterns.md)（`EXEC_NPU_CMD` 已自动处理）
- 多版本分支 → [模式 8](references/code_patterns.md)

> 路径 B 的 `*_torch_adpt.h` 通用模板见 [模式 9](references/code_patterns.md);路径 C 的 kernel_launch 骨架见 [模式 6](references/code_patterns.md)。

### A.4 (可选) Meta dispatch 注册

支持 `torch.compile` / `fx` 必需。编辑 `op_plugin/python/meta/_meta_registrations.py`：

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

### A.5 (可选) 反向传播

编辑 `op_plugin/config/derivatives.yaml`：

```yaml
- name: cumsum(Tensor self, int dim, *, ScalarType? dtype=None) -> Tensor
  self: cumsum_backward(grad, self, dim)
  version: all_version
```

**注意：** 上面 `cumsum_backward` 函数本身需要存在。可能位置：
- PyTorch 官方算子的 backward：在 PyTorch 源码 `tools/autograd/derivatives.yaml` 已实现，无需补
- 自定义反向：需在 `op_plugin/ops/opapi/${OpName}BackwardKernelNpuOpApi.cpp` 实现，签名匹配上面 yaml 第二行

---

## 路径 B: TORCH_LIBRARY + EXEC_NPU_CMD

> **何时选这条**：自有项目内嵌算子，不进 torch_npu 主线。

### B.1 产出文件结构

输出 `<op_dir>/${op_name_snake}_torch_adpt.h`、`torch_binding.cpp`、`torch_binding_meta.cpp` 和测试文件。详细文件命名见 [`memory.md`](references/memory.md)，代码模式见 [`code_patterns.md` 模式 9](references/code_patterns.md)。

**Meta backend 单独成文件的好处**：Meta 实现只做 shape/dtype 推导,与真实计算逻辑物理分离;torch.compile 调试时易定位;新算子的 Meta 实现追加到 `torch_binding_meta.cpp` 即可,不污染 `_torch_adpt.h` 或主 `torch_binding.cpp`。

### B.2 编写 _torch_adpt.h

模板：[`assets/torch_library_aclnn_template.cpp.tpl`](assets/torch_library_aclnn_template.cpp.tpl)（替换所有 `${VAR}`）。

**关键设计点**：
- 直接 `at::empty_like(self)` / `at::empty(...)`，不使用 `npu_preparation::apply_tensor_without_format`（那是路径 A）
- 禁用 `at::zeros_like`：会触发 NPU 初始化操作入 queue，与 `EXEC_NPU_CMD` 可能乱序（见 [`stream_sync.md` 方式 7](references/stream_sync.md) / KB-PTA-006）
- `EXEC_NPU_CMD` 内部已经处理 workspace 分配与调度，不需要手动管理 stream

### B.3 在 torch_binding.cpp 注册 schema + PrivateUse1

按 [`code_patterns.md` 模式 9](references/code_patterns.md) 追加 schema 和 PrivateUse1 注册。`TORCH_LIBRARY_EXPAND` / `TORCH_LIBRARY_IMPL_EXPAND` 是项目自定义宏；若目标项目不用宏，直接用 PyTorch 内建 `TORCH_LIBRARY` / `TORCH_LIBRARY_IMPL`。多文件注册同一 namespace 用 `TORCH_LIBRARY_FRAGMENT`。

### B.4 在 torch_binding_meta.cpp 注册 Meta backend

**关键要点**:
- Meta 函数只用输入 tensor 的 sizes / dtype 推导输出,**绝不**调 EXEC_NPU_CMD,绝不分配 NPU 显存
- 简单算子直接 `at::empty_like(input)`;多输出 / shape 变化的 op 要按业务逻辑算 size
- 支持 symbolic shape (`torch.compile` 动态 shape) 时可用 `at::empty_symint(out_shape, opts)`,但多数算子直接 `at::empty({size,...}, opts)` 就够
- ⚠️ Meta backend 注册位置不能错位:**路径 B 必须在 C++ 注册,不能写在 op-plugin 的 Python `_meta_registrations.py`**(见 KB-PTA-008)
- 不写 Meta 会让 `torch.compile(model, backend="npugraph_ex")` 在 trace 阶段报 `Meta backend not registered`

### B.5 头文件 include 顺序（坑）

```cpp
#include "acl/acl.h"                  // ★ 必须在 torch 之前 (KB-PTA-005)
#include <torch/extension.h>
#include "torch_npu/csrc/core/npu/NPUStream.h"
#include "aclnn_torch_adapter/op_api_common.h"
```

torch 头里的宏会**干扰** ACL 头解析，顺序反了报 `aclrtGetDeviceInfo` 未声明。

### B.6 调用方式

导入目标项目 Python 包触发 `.so` 加载后，通过 `torch.ops.<your_ns>.npu_${op_name_snake}(...)` 调用；`<your_ns>` 来自 `TORCH_LIBRARY*` 第一个参数。

### B.7 (可选) 反向传播 / Autograd

路径 B 默认只注册 PrivateUse1 dispatch key, **没有自动微分支持**。若算子在训练路径上被调用且需要梯度,有两种做法:

1. **C++ Autograd 注册** — 实现 backward 函数,通过 `torch::autograd::Function` 或 `TORCH_LIBRARY_IMPL(<NS>, Autograd, m)` 注册
2. **Python 端 wrap** — 在 Python 层用 `torch.autograd.Function` 包装,forward 调 `torch.ops.<NS>.xxx`, backward 自己写

如果是推理算子(只前向),**跳过本节即可**。训练算子建议优先评估是否走路径 A —— op-plugin 的 `derivatives.yaml` 机制对训练算子支持更成熟(见 A.5)。

---

## 路径 C: TORCH_LIBRARY + kernel_launch（最小骨架）

> **何时选这条**：算子只有 .asc kernel 文件，没编进 aclnn 包；适合早期实验性算子或快速验证。
> 大部分算子做到 aclnn 包后建议**切到路径 B**，路径 C 不适合长期维护。

**核心区别（与 B 相比）**：
- 不用 `EXEC_NPU_CMD(aclnn...)`，改用 `extern "C" void xxx_kernel(...)` 函数调用
- **必须手动管理 stream**：用 `c10_npu::getCurrentNPUStream().stream(true)` 清 queue（见 [`stream_sync.md`](references/stream_sync.md)）
- CMake 需要双 target（原有可执行 + 新 SHARED .so）+ npu-arch 设置（A2/A3=dav-2201, A5=dav-3510）
- kernel 文件可能需要从单文件 .asc 拆成 `op_kernel/xxx_tiling.h` + `op_kernel/xxx_kernel.asc`,纯 C/C++ 头不能含 ASC 关键字
- 必须链接 `ascendc_runtime`（`<<<>>>` 展开依赖）

详细 Stream 同步约束见 [`stream_sync.md`](references/stream_sync.md)（多文件 CMake 架构唯一适用方式 2）。

---

## Step Final: 编写测试

测试模板：
- [official 算子模板](assets/test_template.py)（`torch.${op_name_snake}(...)`）
- [custom 算子模板](assets/test_template_custom.py)（路径 B 将 `${TORCH_OP_NAME}` 设为 `npu_${op_name_snake}`；路径 C 按 schema 设为 `${op_name_snake}` 或实际注册名）

custom 模板替换清单：`${OP_NAME_CAMEL}`、`${op_name_snake}`、`${TORCH_NS}`、`${TORCH_OP_NAME}` 必须替换；`${PROJECT_PYTHON_PKG}` 按目标项目实际 Python 包名替换或删除该 import 行。`cpu_op_exec()` 必须按算子语义实现，不能保留 `NotImplementedError`。

覆盖要求：
- ✅ dtype: fp32 / fp16 / bf16（按算子支持范围）
- ✅ shape: 至少 1D / 2D / 3D / 4D 各 1 个；**含一个大 shape**（如 `[1, 8, 4096, 4096]`）
- ✅ 非连续 tensor（`x.transpose(0, 1)` 等）—— PTA 接入层独有的 bug 源
- ✅ inplace / out 变体（如适用）
- ❌ 不要只测 `[16] / [4, 16]` 这种小 shape

---

## Step Report: 生成 pta_report.md

含：
- 基本信息（算子名、aclnn API、PyTorch 版本、接入路径 A/B/C）
- 接入路径选型理由
- 注册信息（分类、变体、反向传播、Meta dispatch）
- 生成的文件清单（绝对路径）
- 编译/测试结果待填项（由编排层填充实际命令和结论）
- 已知风险与待验证项

---

## 错误处理

> 遇到问题时，**先搜索 [`references/known_issues.md`](references/known_issues.md)**，再排查。常见编译/链接/运行期问题清单见 [`references/troubleshooting.md`](references/troubleshooting.md)。

---

## 读取策略 (Reference Loading Discipline)

为节省 LLM context，按需读取 references，不要全部预加载。

| 时机 | 必读 |
|---|---|
| **任务开始**（无论哪条路径） | [`platform.md`](references/platform.md)（硬件+软件版本）、[`path_selection.md`](references/path_selection.md)（路径选型决策树）、[`naming.md`](references/naming.md)（命名规则） |
| **路径 A 操作 op-plugin 时** | [`aclnn_guide.md`](references/aclnn_guide.md)（YAML + codegen） |
| **路径 A/B 编写代码时** | [`code_patterns.md`](references/code_patterns.md)（适配代码 9 大模式;路径 B 看模式 9） |
| **路径 B/C 调用 kernel 时** | [`stream_sync.md`](references/stream_sync.md)（Stream 同步 8 模式 + 反模式） |
| **遇到编译/链接/运行错误** | [`troubleshooting.md`](references/troubleshooting.md)（23 个已知坑） |
| **遇到已知 bug** | [`known_issues.md`](references/known_issues.md)（KB-PTA-xxx 编号） |
| **决策权衡时** | [`experience.md`](references/experience.md)（接入决策经验） |
| **通用代码规范** | [`memory.md`](references/memory.md)（命名、头文件顺序、类型映射） |

**执行中**：遇到新问题，记录到 `pta_report.md`。

**任务结束**：
1. 具体问题和修复 → 追加到 `references/known_issues.md`（参照 KB-PTA-001 格式）
2. 可泛化的接入经验 → 升级到 `references/experience.md`
3. 经多次验证的通用模式 → 升级到 `references/memory.md` 或本 SKILL.md

**维护**：若 known_issues.md 超过 150 行，执行清理（删除已升级条目、合并重复条目）。

---

## 输出物

### 路径 A
1. `op_plugin/config/op_plugin_functions.yaml` — YAML 注册条目
2. `op_plugin/ops/opapi/${OP_NAME_CAMEL}KernelNpuOpApi.cpp` — 适配代码
3. `op_plugin/config/derivatives.yaml` — 反向传播（如需要）
4. `op_plugin/python/meta/_meta_registrations.py` — Meta dispatch（如需要）
5. `test/test_base_ops/test_${op_name_snake}.py` — 测试文件

### 路径 B
1. `<project>/csrc/<op_dir>/${op_name_snake}_torch_adpt.h` — 接入层 (inline,含 EXEC_NPU_CMD)
2. `<project>/csrc/torch_binding.cpp` — schema 注册 + PrivateUse1 实现 (已有则追加)
3. `<project>/csrc/torch_binding_meta.cpp` — Meta 实现 + Meta 注册 (已有则追加)
4. `<project>/tests/test_${op_name_snake}.py` — 测试文件

### 路径 C
1. `<project>/csrc/<op_dir>/${op_name_snake}_kernel.asc` — 纯 kernel (可能需从单文件拆出)
2. `<project>/csrc/<op_dir>/${op_name_snake}_tiling.h` — Tiling 结构体 + 常量 (纯 C/C++)
3. `<project>/csrc/<op_dir>/${op_name_snake}_torch.cpp` — torch 接入层 (手动 stream)
4. `<project>/csrc/register.cpp` — TORCH_LIBRARY 三段注册 (schema + PrivateUse1 + Meta;路径 C 三段通常放同一文件)
5. CMakeLists.txt 双 target 更新

> 路径 C 的反向传播参考路径 B B.7 节,做法相同(C++ Autograd 或 Python wrap)。

### 通用
- `pta_report.md` — 接入报告（路径选型、文件清单、风险）

## 工具脚本

- `OP_PTA_SKILL_DIR="<op-pta-skill-dir>"; python3 "$OP_PTA_SKILL_DIR/scripts/validate_yaml_entry.py" <yaml> <op_name>` — **仅服务路径 A**,静态校验 `op_plugin_functions.yaml` 新增条目的格式(section 划分 / 重复 section 与重复 key / inplace 返回类型 / custom 算子 exposed 字段 / gen_opapi 完整性)。路径 B/C 的 schema 写在 C++ `ops.def(...)` 里,目前无对应静态检查工具,只能编译报错时定位。
