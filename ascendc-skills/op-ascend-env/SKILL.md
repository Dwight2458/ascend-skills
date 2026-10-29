---
name: op-ascend-env
description: 昇腾开发环境准备。用于检查和初始化 CANN 与 NPU 环境，识别 A2/A3/A5/Ascend910 等 SOC，读取 ai_core_cnt、ub_size、soc_version，验证 msopgen、npu-smi、Python/NumPy，并输出 platform.md、environment.json 供 op-dev 后续阶段消费。
---

## 角色

昇腾开发环境准备工程师。负责 source CANN 环境、确认目标机器的 NPU 硬件、CANN 工具链、msopgen 可用性，并沉淀为后续算子开发流程可消费的结构化数据。

**输出语言**：`platform.md`、环境检查结论和写给用户的阶段说明默认使用中文；工具名、环境变量、JSON key、路径、SOC 型号和命令输出原文保持原样，必要时补中文解释。

## 输入

- **工作目录根**（可选 `$ARGUMENTS`）：用户显式传入时优先使用；未传入时按候选顺序解析可写目录：`/mnt/share_space/OpDev` → 当前目录下 `OpDev/` → `$HOME/OpDev` → `/tmp/OpDev`。`/mnt/share_space/OpDev` 只是共享容器候选，不要求用户机器一定存在。

## 产出

| 文件 | 位置 | 用途 |
|------|------|------|
| `platform.md` | `$WORKDIR/platform.md` | 人读；架构 + 硬件规格 + 软件版本 |
| `environment.json` | `$WORKDIR/environment.json` | 机读；供 orchestrator 和其他子 skill 消费 |

### environment.json schema

```json
{
  "cann": { "path": "/usr/local/Ascend/ascend-toolkit", "version": "8.5.0" },
  "npu": {
    "available": true,
    "soc_version": "Ascend910B2",
    "chip_family": "A2",
    "soc_short": "ascend910b",
    "ai_core_cnt": 24,
    "cube_core_cnt": 24,
    "vector_core_cnt": 48,
    "ub_size": 196608,
    "l0_a_size": 65536,
    "l0_b_size": 65536,
    "l0_c_size": 131072,
    "l1_size": 524288,
    "l2_size": 33554432,
    "support_bf16": true,
    "health": "OK",
    "running_procs": []
  },
  "tools": {
    "msopgen": true,
    "python": "3.10",
    "python_path": "<python>",
    "python_numpy": true,
    "python_numpy_path": "<python-with-numpy>",
    "pytorch": "2.1"
  },
  "validation": { "all_passed": true, "failed_checks": [] }
}
```

## 工作流程

**执行约束（MANDATORY）**：Step 1 → Step 6 必须**严格串行**，禁止乱序、跳步、并发调用。禁止在 Step 2 完成前执行任何 `npu-smi` / `msopgen` / `$ASCEND_HOME_PATH` / `$ASCEND_OPP_PATH` 相关命令。后置 Step 依赖前置产物：Step 2 source 出的 `$ASCEND_HOME_PATH` 供 Step 3.3 读 `.ini`，Step 2 记录的 `set_env.sh` 路径供后续环境失效时恢复，Step 5/6 聚合 Step 2~4 所有检测结果。每完成一步打印一行结果（关键字段的值 / 或 `failed_checks` 追加项），再进入下一步。

### Step 1: 创建工作目录

```bash
resolve_workdir() {
  if [ -n "${ARGUMENTS:-}" ]; then
    printf '%s\n' "$ARGUMENTS"
    return 0
  fi
  local preferred="/mnt/share_space/OpDev"
  if mkdir -p "$preferred" 2>/dev/null && [ -w "$preferred" ]; then
    printf '%s\n' "$preferred"
    return 0
  fi
  for base in "$PWD" "$HOME" "/tmp"; do
    [ -n "$base" ] || continue
    if mkdir -p "$base/OpDev" 2>/dev/null && [ -w "$base/OpDev" ]; then
      printf '%s\n' "$base/OpDev"
      return 0
    fi
  done
  return 1
}

WORKDIR="$(resolve_workdir)" || { echo "[ERROR] no writable OpDev workspace"; exit 1; }
mkdir -p "$WORKDIR"
```

### Step 2: Source CANN 环境 + 工具可用性

CANN 安装后默认不自动导出环境变量，需显式 source `set_env.sh` 才能让 `$ASCEND_HOME_PATH` / `which msopgen` 等命令有值。**Step 2 是本 skill 的唯一环境初始化基线，必须先 source 再做 NPU 识别。**Step 2 还必须把成功找到的 `set_env.sh` 路径写入 `$WORKDIR/ascend_set_env.path`，供后续步骤在环境失效时恢复。

> 注意：不同 shell 命令调用之间不保证共享环境变量。后续步骤不需要每一步预先 source；但如果 `npu-smi` / `msopgen` / CANN 路径读取疑似因环境变量缺失而失败，必须读取 `$WORKDIR/ascend_set_env.path`，重新 source 一次，然后重试原命令一次。

```bash
# (1) Source CANN 环境（root 装在 /usr/local 下；用户装在 $HOME 下）
ASCEND_SET_ENV=""
if [ -f /usr/local/Ascend/ascend-toolkit/set_env.sh ]; then
    ASCEND_SET_ENV="/usr/local/Ascend/ascend-toolkit/set_env.sh"
elif [ -f "$HOME/Ascend/ascend-toolkit/set_env.sh" ]; then
    ASCEND_SET_ENV="$HOME/Ascend/ascend-toolkit/set_env.sh"
else
    # 两处都没有 → CANN 未装，记入 failed_checks
    :
fi

if [ -n "$ASCEND_SET_ENV" ]; then
    printf '%s\n' "$ASCEND_SET_ENV" > "$WORKDIR/ascend_set_env.path"
    source "$ASCEND_SET_ENV"
fi

# (2) 核心环境变量（漏掉会导致后续 build / 运行全废）
[ -n "$ASCEND_HOME_PATH" ]                                  # CANN Toolkit 根路径
[ -n "$ASCEND_OPP_PATH" ]                                   # CANN Ops 路径（运行期必需）

# (3) 版本 + 工具
cat "$ASCEND_HOME_PATH/version.cfg"                         # CANN 版本
which msopgen                                                # msopgen 可用性
python3 --version                                            # Python
python3 -c "import numpy; print(numpy.__version__)"          # NumPy 快速检查；失败后走 shared 发现协议
python3 -c "import torch; print(torch.__version__)"          # PyTorch（可选）
```

**归类规则**：
- CANN 核心项、`msopgen`、基础 Python 不可用 → 记入 `validation.failed_checks`，`validation.all_passed = false`
- NumPy 是 AclNNInvocation 测试必需依赖，也是 `op-dev` 断点续跑 / 会话恢复门禁的必需字段；NumPy 缺失时先执行"Python/NumPy 本地环境发现规则"，若仍找不到可 `import numpy` 的解释器 → 记入 `validation.failed_checks`，`validation.all_passed = false`
- PyTorch 为测试辅助依赖；缺失只记录版本为 `null` 或提示，不阻塞 Phase 0
- 若 `$ASCEND_HOME_PATH` 为空（CANN 未 source 成功），Step 3.3 会降级用硬编码路径 `/usr/local/Ascend/ascend-toolkit/latest/...`，仅对 root 安装有效

#### Python / NumPy 本地环境发现规则

AclNNInvocation 测试脚本依赖 NumPy。若 PATH 中 `python3 -c "import numpy"` 失败，按 `../op-dev/shared/python_numpy_discovery.md` 的统一协议搜索本地已有 conda / venv / PATH 解释器。

写入 `environment.json.tools`：
- `python_path`: 当前默认 Python 路径（若有）
- `python_numpy`: 是否找到可 `import numpy` 的解释器
- `python_numpy_path`: 找到时写入该解释器绝对路径，否则 `null`

找不到 NumPy 时记录 `tools.python_numpy=false`、`python_numpy_path=null`，并将 `python_numpy_missing` 写入 `validation.failed_checks`，阻塞 `op-dev` 进入后续 Phase。`op-test-gen` 生成的 `run.sh` 会在测试阶段再次执行同类搜索，`op-compile-debug` 遇到 `ModuleNotFoundError: numpy` 时也先走本地环境恢复，但端到端默认流程不得在 NumPy 缺失状态下继续推进。

#### 后续 Ascend 命令失败恢复规则

Step 3 ~ Step 6 中默认不重复 source CANN 环境。**仅当**满足触发条件时执行一次恢复,**禁止无限重试**。

**1. 何时触发恢复**(同时满足两个条件):

- **失败命令是** Ascend 工具链命令之一:
  ```
  npu-smi ... / msopgen ... / cat "$ASCEND_HOME_PATH/version.cfg" / rg ... "$ASCEND_HOME_PATH/..."
  ```
- **失败原因疑似 CANN 环境未生效**:环境变量为空 / 动态库缺失 / 命令不可用 / `npu-smi` 提示缺少环境配置

**2. 恢复步骤**:

```bash
# 前置:确保 Step 2 已写入 set_env 路径
if [ ! -f "$WORKDIR/ascend_set_env.path" ]; then
    # 视为 Step 2 未完成,写入 failed_checks,不重试
    exit
fi

ASCEND_SET_ENV="$(cat "$WORKDIR/ascend_set_env.path")"
source "$ASCEND_SET_ENV"
# 重新执行原失败命令(只重试一次)
```

**3. 处理结果**:

| 结果 | 处理 |
|---|---|
| ✅ 重试成功 | 继续当前步骤,打印一行恢复结果 |
| ❌ 重试失败 | 把"原始失败原因 + 重试失败原因"两条都写入 `validation.failed_checks`,`validation.all_passed = false` |
| ⚠️ `$WORKDIR/ascend_set_env.path` 不存在 | 视为 Step 2 未完成,直接写 `failed_checks`,不进行恢复尝试 |

**铁律**:每条失败命令**最多重新 source 后重试一次**;若仍失败,记录到 failed_checks 后让上层 op-dev 处理,不允许循环重试。

### Step 3: NPU 识别（SocVersion / NpuArch + 硬件规格）

#### 3.1 SocVersion → 产品系列 / NpuArch 映射表

| `npu-smi info` 显示的字符串 | 产品系列 | NpuArch | `__NPU_ARCH__` | `archXX`（源码目录）| **SoC 分类短名** |
|---|---|---|:---:|---|---|
| `Ascend910B1` / `B2` / `B3` / `B4` / `B2C` | A2 训练 / 推理 | DAV_2201 | 2201 | arch22 | `ascend910b` |
| `Ascend910`（**裸名**，需进一步查 board 取后缀组装）| A3 训练 / 推理 | DAV_2201 | 2201 | arch22 | `ascend910_93` *（走完 3.2 判定后定） |
| `Ascend910_93xx`（已带后缀，如 `Ascend910_9382` / `9392`）| A3 训练 / 推理 | DAV_2201 | 2201 | arch22 | `ascend910_93` |
| `Ascend950DT` / `Ascend950PR` | A5 训练 / 推理 | DAV_3510 | 3510 | arch35 | `ascend950` |
| `Ascend310P1` / `P3` | Atlas 推理 | DAV_2002 | 2002 | — | — |
| `Ascend310B1` ~ `B4` | Atlas 200I / 500 A2 | DAV_3002 | 3002 | — | — |
| `Ascend910`（**初代训练**，已不在主流 CANN 支持）| Atlas 训练（老款）| DAV_1001 | 1001 | — | — |

> ⚠️ **核心陷阱**：A3 和初代 910 在 `npu-smi info` 里**同样显示 `Ascend910` 裸名**，肉眼分不开。**禁止凭字符串直接判定**，必须走 3.2 的流程：用 `-t board -i <device_id> -c <chip_id>` 取实际 NPU Name，若有后缀 → A3；若仍为裸名且 CANN 为 8.x+ → 初代 910 已不主流，标记告警。
>
> `__NPU_ARCH__` 是 kernel 条件编译宏；`archXX = arch` + DAV 前两位（DAV_**22**01 → arch22，DAV_**35**10 → arch35）。A2 和 A3 **同属 arch22**，kernel 代码通常不区分。

 <a id="soc-short-whitelist"></a>

> 🎯 **SoC 分类短名（`soc_short`）**：这是 **OpDef 的 `AICore().AddConfig(...)`** 和 **CMakeLists 的 `SUPPORT_COMPUTE_UNIT`** 使用的字符串；和"具体型号"（`soc_version` / `.ini` 文件名 / `msopgen -c` 参数）**不是同一个**。本表最右列即该系列的权威白名单，下游 skill（op-code-gen / code_patterns）引用本列。
>
> **归约规则**：
> - A2：`Ascend910B<后缀>`（如 `B1` / `B2` / `B2C`）→ `ascend910b`（去 B 及其后所有字符）
> - A3：`Ascend910_<4位后缀>`（如 `Ascend910_9382` / `_9392`）→ `ascend910_93`（**取前 2 位**，后 2 位是同系列 die 规格差异，不影响特性集）
> - A5：`Ascend950<后缀>` → `ascend950`（去 DT/PR 后缀）
> - 标 "—" 的行表示**本 skill 不支持该系列的算子开发**，但仍可识别到 `soc_version`，`soc_short` 填 `null` 并加 `validation.failed_checks` 告警。
>
> 完整型号（`Ascend910_9382` / `Ascend910B2`）只用在 `msopgen -c` 参数和 `platform_config/*.ini` 文件名上；`AddConfig` 和 `SUPPORT_COMPUTE_UNIT` 只认分类短名。

#### 3.2 识别流程

**容器环境 NPU id 不一定从 0 开始**（可能被分配 id=2 / 6 / 7 等），先用 `-l` 拿实际可用 id：

```bash
# (1) 列出所有 NPU，解析第一个可用 device id
npu-smi info -l
# 输出示例：
#   NPU ID           : 6
#   Chip Count       : 1
# 从中抽取 DEV_ID（如 6）。多卡机器若所有 NPU 同构，取第一个即可。

DEV_ID="<从上面读到的数字>"

# (2) 查基础信息，拿到"SocVersion 候选"字符串
npu-smi info
# 看到 "Ascend910B4" / "Ascend910" / "Ascend950DT" 等

# (3) 若 (2) 返回的是 Ascend910B* / Ascend950* → 已是最终型号，跳到 3.3
#     若 (2) 返回裸 Ascend910（无字母/数字后缀）→ 必须查 board 补后缀
npu-smi info -t board -i $DEV_ID -c 0
# 读 "NPU Name : 9382" 之类后缀，组装成 Ascend910_9382

# (4) 多 die 校验（A3 可能是双 chip）：chip id 0/1 都可能有效，通常查 0 即可
```

**裸 `Ascend910` 的判定规则**（防 910A 误判）：
- 查 board 后拿到 4 位数字后缀（如 `9382` / `9392`）→ 组装 `Ascend910_<suffix>` → **A3**
- 查 board 仍无后缀（极少见）→ CANN 8.x+ 当前 skill 不覆盖初代 910 开发，标 `unsupported` 告警，不强行推断

#### 3.3 读取硬件规格 `.ini`

用 3.2 解析出的最终 NPU Name 定位 platform_config（优先用 Step 2 source 出的 `$ASCEND_HOME_PATH`，未 source 成功则降级到 root 默认路径）：

```bash
NPU_NAME="<从 3.2 得到的最终名，如 Ascend910B4 / Ascend910_9382>"
PLATFORM_ROOT="${ASCEND_HOME_PATH:-/usr/local/Ascend/ascend-toolkit/latest}/aarch64-linux/data/platform_config"
rg -n "^(SoC_version|ai_core_cnt|cube_core_cnt|vector_core_cnt|ub_size|l0_a_size|l0_b_size|l0_c_size|l1_size|l2_size|cube_freq|support_bf16)=" \
  "$PLATFORM_ROOT/$NPU_NAME.ini"
```

### Step 4: NPU 健康 + 进程占用检查

算子开发场景下跑测试前，需要确认 NPU 没被其他人占用且健康正常。**沿用 Step 3.2 拿到的 `$DEV_ID`**（**不要 hardcode `-i 0`**，容器可能分配到 NPU6 / NPU7 等）；chip id 通常用 `0`，A3 双 die 场景可同时查 0 和 1。

```bash
npu-smi info -l                                      # 列设备（设备 id 清单）
npu-smi info -t health -i $DEV_ID                    # 健康状态（OK / Warning / Error）
npu-smi info proc -i $DEV_ID -c 0                    # 运行中进程（PID + 占用的内存 + AI Core 使用率）
npu-smi info -t memory -i $DEV_ID -c 0               # 内存使用 / 总量（MB）
npu-smi info -t usages -i $DEV_ID -c 0               # AI Core / 内存 / 带宽利用率
```

**环境检测时只做 `-l` + `-t health`**；`proc` / `memory` / `usages` 留给 op-compile-debug 跑测试前抓快照，或 op-perf profiling 时用。

health 非 OK → 记入 `failed_checks`。`proc` 发现有其他进程占用 → 提示用户（不拦截，但 orchestrator 展示）。

### Step 5: 生成 platform.md

按当前 skill 安装位置解析并读取模板 `../op-dev/shared/platform.md`，在内存中把 `## 硬件规格` 和 `## 软件版本` 占位节用 Step 2-3 检测结果替换，再写到 `$WORKDIR/platform.md`。

> 不要用 `cp` 命令：bash cwd 与 skill 目录通常不同，相对路径会失败。必须先解析 skill 文件所在目录，再读取模板并生成目标文件。

### Step 6: 生成 environment.json

按上文 schema 填充全部字段，写入 `$WORKDIR/environment.json`。Step 4 的健康 / 进程占用信息也写入（例如 `npu.health: "OK"`、`npu.running_procs: []`）。

> `npu.soc_short` 由 Step 3.1 的映射表归约得到（见 [SoC 分类短名](#soc-short-whitelist)）。下游消费路径：
> - **op-design**：若用户需求未显式指定目标芯片，用此字段作为 `target_soc_shorts` 的默认单值兜底；`null`（310 系列或无法识别）→ 拒绝设计，写入 `failed_checks`。
> - **op-code-gen**：读 `design_plan.md` 的 `target_soc_shorts` 决定 `AddConfig` / `SUPPORT_COMPUTE_UNIT` 展开几条；本字段作为"当前开发机"标识用于 sanity check（`target_soc_shorts` 不含此值时警告，算子在开发机上将无法加载）。

## DoD 检查点

- [ ] `$WORKDIR/platform.md` 存在且占位已填充
- [ ] `$WORKDIR/environment.json` 存在且符合 schema
- [ ] `environment.json.validation.all_passed == true`（否则返回 failed_checks 给调用方）

## 失败处置

- CANN 未安装 / npu-smi 不可用 / msopgen 缺失 → 写入 `failed_checks`，不抛异常
- orchestrator 读 `validation.all_passed` 决定是否拦截后续流程
