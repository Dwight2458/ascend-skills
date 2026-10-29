# PTA 接入路径选型决策树

> 三条 PTA 接入路径的详细对比与选型规则。
> SKILL.md §0 已有简化决策树，本文件提供深入对比和典型场景。

## 目录

- 三条路径全景
- 决策规则
- 典型场景对照
- 反模式
- 路径 B → 路径 A 的"升级"路线

---

## 三条路径全景

| 维度 | A: op-plugin aclnn | B: TORCH_LIBRARY + EXEC_NPU_CMD | C: TORCH_LIBRARY + kernel_launch |
|---|---|---|---|
| **改的仓** | op-plugin 官方仓 | 自有项目 | 自有项目 |
| **算子前置依赖** | aclnn API | aclnn API | 仅 .asc kernel |
| **Python 调用** | `torch.xxx(x)` (自动派发) | `torch.ops.<ns>.npu_xxx(x)` | `torch.ops.<ns>.xxx(x)` |
| **发版节奏** | 跟 torch_npu (3-6 月) | 自有项目 | 自有项目 |
| **是否进 torch_npu 主线** | ✅ | ❌ | ❌ |
| **Stream 同步管理** | 自动 (EXEC_NPU_CMD) | 自动 (EXEC_NPU_CMD) | **手动** (高坑) |
| **DO_COMPATIBILITY 回退** | 是 (acl_op 兜底) | 否 | 否 |
| **Meta backend 注册位置** | `_meta_registrations.py` (Python) | C++ 独立文件 `torch_binding_meta.cpp` + `TORCH_LIBRARY_IMPL_EXPAND(..., Meta, ops)` (推荐约定) | 同 B,但一般和 PrivateUse1 放同文件 |
| **CMake 复杂度** | 不需要 (op-plugin 自动) | 中 (单 SHARED target) | 高 (双 target + npu-arch) |
| **PR 通过门槛** | 高 (官方审核) | 自有项目内审 | 自有项目内审 |
| **代表用法** | torch_npu 内建 op | **NPU 推理/训练项目 ★** | 早期实验工程 |

---

## 决策规则

### Q1: 算子要不要进 torch_npu 主代码库？

- **是** → 路径 A
- **否** → 走 Q2

### Q2: 算子是否已有 aclnn API？

`aclnn API` 的判定：

```bash
# CANN 安装路径下检查
ls /usr/local/Ascend/ascend-toolkit/latest/include/aclnnop/ | grep -i ${op_name}

# 或检查 op_api_common.h 里是否能找到对应宏
grep -i "${op_name}" /usr/local/Ascend/ascend-toolkit/latest/include/aclnnop/op_api_common.h
```

- **有 aclnn API** → 路径 B（**强烈推荐**）
- **没有 aclnn API**（算子还是裸 .asc kernel 状态）→ 路径 C，或者先做 aclnn 包再回 B

### Q3 (仅 B/C): namespace 选择

| 写法 | 调用形式 | 适用 |
|---|---|---|
| `TORCH_LIBRARY_FRAGMENT(npu, m)` | `torch.ops.npu.xxx` | 公共项目，沿用 torch_npu 风格 |
| `TORCH_LIBRARY_EXPAND(CONCAT(_C, _<proj>), ops)` | `torch.ops._C_<proj>.xxx` | NPU 推理项目常用风格，加 `_C` 前缀强调"内部 C 扩展" |
| `TORCH_LIBRARY_FRAGMENT(my_project, m)` | `torch.ops.my_project.xxx` | 独立项目，避免冲突 |

---

## 典型场景对照

### 场景 1: 你在一个已有路径 B 历史的 NPU 项目里加新算子

→ **路径 B**。看项目 `csrc/torch_binding.cpp` 和已有 `*_torch_adpt.h` 照抄模式;Meta 实现追加到 `csrc/torch_binding_meta.cpp`。

### 场景 2: 你的 AscendC 算子想让 `torch.cumsum(x)` 在 NPU 上自动调用 NPU 实现

→ **路径 A**。算子分类是 `official`（标准 PyTorch op）。

### 场景 3: 你写了个 NPU 专有算子（如 `npu_incre_flash_attention`），想暴露到 `torch_npu.npu_incre_flash_attention(...)`

→ **路径 A** + `custom:` section + `exposed: all_version`。
> 这条路径**实际上 torch_npu 仓里有大量先例**（grep `npu_` 前缀的 op 都是）。

### 场景 4: 你的 .asc kernel 还在原型，想先快速验证 PyTorch 调用链通了

→ **路径 C**。aclnn 包做完后再迁到路径 B。

### 场景 5: 你想给某个 NPU 训练框架 / 模型库加一个算子

→ **路径 B**。训练/模型库通常走自有 .so 模式，不进 torch_npu 主线。

### 场景 6: 你不确定算子有没有 aclnn API

→ 先查（见 Q2 的命令）。**通常 csrc/CMakeLists.txt 里 `target_link_libraries(... ascendcl ...)` 就能用 aclnn 系列 API**；如果想用具体的 `aclnnXxx`，要看 CANN 包里 `aclnnop/` 下有没有对应头文件。

---

## 反模式

### ❌ 因为别人写过类似算子就照抄路径

别人项目走路径 B 不等于你的项目也该走路径 B。先回答 Q1：要不要进 torch_npu 主线？

### ❌ 在路径 B/C 里写 `DO_COMPATIBILITY`

DO_COMPATIBILITY 是 op-plugin 路径独有的回退机制。在自有项目里写 `acl_op::xxx` 会找不到符号。

### ❌ 在路径 A 里写 `at::empty_like` 而不是 `npu_preparation::apply_tensor_without_format`

op-plugin 的 OpPreparation 会**保留 NPU 内部 format**（NZ/ND 等）。直接 at::empty_like 在某些 dtype/shape 下会触发 format 转换，性能差。

### ❌ 路径 C 里用 `stream(false)` 不入 OpCommand

100% 乱序，结果随机错误。**只有 `stream(true)` 是路径 C 多文件架构的唯一推荐方式**（详见 stream_sync.md 方式 2）。

### ❌ 混用三条路径

不要在一个算子的接入代码里同时写 `EXEC_NPU_CMD` 和 `<<<>>>`。混用一定走错路径。

---

## 路径 B → 路径 A 的"升级"路线

如果某个算子在自有项目里跑得稳了，社区想把它合入 torch_npu 主线：

1. 在 op-plugin 仓提 PR，按路径 A 的步骤补 YAML / `${OpName}KernelNpuOpApi.cpp`（参照 `../assets/aclnn_template.cpp.tpl`）/ Meta dispatch
2. 等 op-plugin merge + torch_npu 发版
3. 自有项目里**删除路径 B 的代码**，直接 `import torch_npu; torch.xxx(x)`
4. 或者**保留路径 B 一段时间**作为新版 torch_npu 未广泛部署前的兼容层

推理项目常见的 `monkey-patch` 机制就是为这种"过渡期"设计的——上游有新 API,本地用 patch 临时改写引用,等本地依赖稳定升级后再撤回 patch。
