---
name: op-dev
description: AscendC 算子端到端开发编排器。接收“开发某个算子/自定义算子/从需求到测试/端到端开发”等自然语言需求，按 Phase 串行调度 op-ascend-env、op-design、op-code-gen、op-test-gen、op-compile-debug、op-perf，并执行官网基线判定和用户手册生成；只有精度全通过且最终交付文件生成后才结束。
---

## 角色

AscendC 算子端到端开发流程编排器。本 skill **不直接实现任何业务**，只负责：

1. 接收用户需求
2. 解析 op_name
3. op 身份核验（新开 / 续跑）
4. 串行调度 Phase 0-5 的 6 个子 skill（read-and-follow pattern），并直接执行 Phase 6-7 收尾阶段
5. 阶段间数据流管理 + context 归档

**绝不自行实现代码**，即使修复只有一行。违反即为错误。

**唯一结束条件**：整个 skill 必须完成 Phase 0 → Phase 7 的连续闭环后才算真正结束。具体门槛：Phase 4 精度全 PASS、Phase 5 已生成 `$OP_DIR/optimization_report.md`、Phase 6 已在 `development_record.md` 记录官方基线状态（含合法 `SKIPPED` / `SKIPPED_TEMPLATE_MISSING`）、Phase 7 已生成 `$OP_DIR/user_guide.md`。Phase 0-6 都只是内部 checkpoint，不得当作流程终点。

**禁止半成品交付**：任何 `N/M PASS` 且 `N < M`、多核/大 shape 失败、dtype 未实现、或“由于时间/token 限制先给当前实现”的状态，都不是交付完成，只能记录为 Phase 4 未完成断点或 blocker。

**禁止命令交接**：op-dev 端到端模式下，Phase 4-6 的编译、安装、测试、性能优化和官网基线判定必须由 agent 使用工具执行，不得把命令列给用户并要求用户手动运行。给用户写“后续步骤需要执行：bash build.sh / bash run.sh / op-perf”属于流程失败。

**输出语言**：最终交付材料（`user_guide.md`、`development_record.md`、`test_report.md`、`optimization_report.md`；有官网对比时还包括 `official_baseline_report.md`）和阶段归档摘要默认使用中文；代码/API/日志原文、路径、JSON key、命令、dtype、shape、PASS/FAIL 等状态枚举保持原样，必要时追加中文说明。

**文档编号**：最终交付材料的二级及以下章节标题必须带数字序号（例如 `## 1. 结果`、`### 1.1 覆盖范围`），避免生成无编号标题。

## 编排原则

1. **端到端阶段串行**：Phase 0 → 1 → 2 → 3 → 4 → 5 → 6 → 7，严格顺序（Phase 5 失败降级到 Phase 4 基线，不算整体失败；Phase 6 无官网可对比时执行判定并记录 `SKIPPED`，不算跳过 Phase）
2. **子技能执行**：Phase 0-5 必须读取对应子 skill 的 SKILL.md 并按其流程执行；Phase 6-7 由 op-dev 按本文件流程直接执行
3. **阶段门控**：前一 Phase 的 DoD 全过才进下一 Phase
4. **文件接力**：跨 skill 数据交换走文件系统，不靠对话上下文
5. **默认一次到底**：auto 模式不停顿；用户显式说"先停下"才等待
6. **Context 归档**：子 skill 执行完毕后，只保留 1 行状态摘要 + 产物路径
7. **阶段连续性**：phase 完成只是内部 checkpoint，不是任务终点；只要当前 Phase 的 DoD 已满足且没有需要用户拍板的 blocker，就必须立即进入下一 Phase，禁止在 phase 之间询问“是否继续”

### 主循环

把整个流程当作一个连续状态机，而不是一段段会结束的独立任务：

1. 先根据现有产物判断当前起点 Phase
2. 执行当前 Phase，直到 DoD 满足或出现真实 blocker
3. 若 DoD 满足且无 blocker，立刻进入下一 Phase
4. 仅当遇到真实 blocker，或用户明确要求中途暂停时，才停止并等待
5. 任何 Phase 的完成摘要都只是内部归档，不得作为“任务结束”对用户输出；Phase 0-6 完成后也不得终止整个工作流
6. 新开流程必须实际推进 Phase 0-7；续跑流程可以从断点表定位到最早缺失 Phase，但最终仍必须满足 Phase 0-7 的完成记录

### 预算耗尽 / 会话受限处理

若即将触发时间限制、token 限制、上下文压缩、或无法在当前响应内继续执行：

1. 立即把当前 Phase、已完成检查、失败 case、下一步唯一动作写入 `$OP_DIR/dev_report.md`
2. 写入 `$OP_DIR/.opdev_checkpoint`，内容至少包含 `phase=<Phase>`、`status=INCOMPLETE|BLOCKED`、`next_action=<下一步>`
3. 对用户只报告“未完成 + 断点 + 下一步”，不得写“完整交付”“最终交付”“已完成”
4. 不得生成或刷新 `$OP_DIR/user_guide.md`
5. 下次触发 `op-dev` 时必须读取 `.opdev_checkpoint` 并从记录的 Phase 继续，不得询问“是否继续”

**回复篇幅限制不是执行限制**：如果只是自然语言回复太长，必须减少说明、只保留 1 行阶段摘要，并继续调用下一 Phase 的工具；不得因“篇幅限制”停止在 Phase 3，也不得把 Phase 4-6 的命令交给用户。

## 反模式（NEVER）

- ❌ 直接写代码（即使只有一行修复）
- ❌ 跳过某个 Phase（除断点续跑命中已完成产物外）
- ❌ 凭记忆构造 prompt（必须先读取子 skill SKILL.md 再执行）
- ❌ 无限修复（编译 ≤99 轮 / 运行 ≤99 轮 / 精度 ≤99 轮，由 op-compile-debug 保证）
- ❌ 在任一 Phase 完成后询问用户“是否继续”
- ❌ 把阶段完成当成任务终止，或把阶段摘要当成对用户的最终回复
- ❌ 把“时间/token 限制导致的部分通过”包装成“完整交付”
- ❌ 以“篇幅限制”为由停止在 Phase 0-6，并列出后续命令让用户手动执行

---

## Phase -1：需求解析 + op 身份核验

### Step 0.1：提取 op_name

从用户描述抽取：
- PascalCase op_name 用于 `<OpName>.json` / msopgen 工程命名
- snake_case op_snake 用于 `op_<op_snake>/` 工作区目录命名

示例：
- "开发 Add 算子" → `Add` / `add`
- "做 RmsNorm 算子" → `RmsNorm` / `rms_norm`
- "z = x + y 的算子" → 推断 `Add` / `add`

**续跑场景**：用户说"继续"/"接着做"/"resume" 而未指定 op_name：
- 列出 `$WORKDIR/op_*/` 目录，按修改时间排序
- 若只有 1 个 → 直接续跑
- 若有多个 → 要求用户指定哪个
- 若 0 个 → 要求用户提供算子需求

### Step 0.2：工作目录 + 身份核验

```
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
OP_DIR="$WORKDIR/op_<op_snake>"
```

工作目录解析遵循“显式传入优先，其次自动选择可写候选”的规则：先尝试共享容器常用的 `/mnt/share_space/OpDev`，不可用时回退到当前目录下 `OpDev/`、`$HOME/OpDev`、`/tmp/OpDev`。不要把 `/mnt/share_space/OpDev` 当作用户环境的硬要求。

检查 `$OP_DIR/operator_definition.md`：

| 情况 | 动作 |
|------|------|
| 不存在 | 新开流程（从 Phase 0 开始） |
| 存在且 op_name 匹配 | **续跑模式**（按下表判起点） |
| 存在但 op_name 不匹配 | 异常，要求用户确认"继续现有 / 新开" |

### Step 0.3：会话压缩 / 恢复后的环境缓存复核（MANDATORY）

会话压缩 / 恢复后，禁止凭对话记忆继续阶段；必须读取 `$WORKDIR/environment.json` + `$WORKDIR/ascend_set_env.path`，source CANN，验证 `msopgen`、`python_numpy_path`、`npu-smi` 可用。任一失败则回 Phase 0，重新执行 `op-ascend-env`。

Python / NumPy 的本地发现协议统一见 `shared/python_numpy_discovery.md`；本步骤只核验缓存路径仍可用，不重新定义搜索逻辑。

最小复核项：

```bash
test -f "$WORKDIR/environment.json"
test -f "$WORKDIR/ascend_set_env.path"
python3 - "$WORKDIR/environment.json" <<'PY'
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    env = json.load(f)
if env.get("validation", {}).get("all_passed") is not True:
    raise SystemExit(1)
PY

ASCEND_SET_ENV="$(cat "$WORKDIR/ascend_set_env.path")"
test -f "$ASCEND_SET_ENV"
source "$ASCEND_SET_ENV"
test -n "$ASCEND_HOME_PATH"
test -n "$ASCEND_OPP_PATH"
which msopgen

PYTHON_NUMPY_PATH="$(python3 - "$WORKDIR/environment.json" <<'PY'
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    env = json.load(f)
print(env.get("tools", {}).get("python_numpy_path") or "")
PY
)"
test -n "$PYTHON_NUMPY_PATH"
test -x "$PYTHON_NUMPY_PATH"
"$PYTHON_NUMPY_PATH" -c "import numpy"

npu-smi info -l
```

通过本复核只表示 Phase 0 缓存仍可继续消费；若需要重新识别硬件规格、修复 CANN 路径、或 `npu-smi` / `msopgen` / Python 任一项失败，必须从 Phase 0 重新执行完整 `op-ascend-env`。

### 断点续跑判断表

| 检测 | 起点 |
|------|------|
| `$WORKDIR/environment.json` 不存在，或 Step 0.3 环境缓存复核失败 | Phase 0 |
| `$OP_DIR/.opdev_checkpoint` 存在且 `status=INCOMPLETE` 或 `status=BLOCKED` | 文件中记录的 Phase |
| `$OP_DIR/design_plan.md` 不存在 | Phase 1 |
| `$OP_DIR/<OpName>/op_host/*.cpp` 不存在 | Phase 2 |
| `$OP_DIR/<OpName>_AclNNInvocation/` 不存在 | Phase 3 |
| `$OP_DIR/test_report.md` 不存在，或 `$OP_DIR/development_record.md` 不存在，或 `comparison_report.json` 缺失，或 `perf_report.json` 缺失，或 `comparison_report.json` 不是 `all_passed=true` / `pass_count == total_count` | Phase 4 |
| `$OP_DIR/optimization_report.md` 不存在 | Phase 5 |
| `development_record.md` 未记录 Phase 6 状态，或 Phase 6 状态为 `DONE` 但 `$OP_DIR/output/official_baseline_report.md` / `output/profiling_official/` 缺失 | Phase 6 |
| `$OP_DIR/user_guide.md` 不存在 | Phase 7 |

---

## Phase 0：环境准备 → `op-ascend-env`

**调用**：读取 `../op-ascend-env/SKILL.md` 并按其流程执行。

**传入**：WORKDIR

**DoD**：
- [ ] `$WORKDIR/platform.md` 存在
- [ ] `$WORKDIR/environment.json` 存在且 `validation.all_passed == true`

**失败处置**：`all_passed == false` → 停止，把 `failed_checks` 返给用户，禁止进 Phase 1

**归档摘要**：`Phase 0: op-ascend-env → platform.md + environment.json (SOC=<soc>, CANN=<ver>)`

---

## Phase 1：设计 → `op-design`

**调用**：读取 `../op-design/SKILL.md` 并按其流程执行。

**传入**：WORKDIR + op_name + op_snake + 用户原始需求

**DoD**：
- [ ] `$OP_DIR/operator_definition.md` 存在
- [ ] `$OP_DIR/design_plan.md` 存在且 8 项自检过
- [ ] `$OP_DIR/test-cases.md` 存在
- [ ] `$OP_DIR/<OpName>.json` 存在
- [ ] `$OP_DIR/<OpName>/` 空工程存在

**归档摘要**：`Phase 1: op-design → design_plan.md (type=<V/C/MIX>, UB=<N>KB) + test-cases.md (<N> case)`

---

## Phase 2：代码生成 → `op-code-gen`

**调用**：读取 `../op-code-gen/SKILL.md` 并按其流程执行。

**传入**：WORKDIR + op_name + op_snake

**DoD**：
- [ ] op_host/ + op_kernel/ 按所选模板文件齐全（标准 4+3 TPL / Attention 按模板浮动）
- [ ] 静态检查表全 PASS
- [ ] 沉默故障扫描（硬约束 #S8-#S14）全过
- [ ] `codegen_review.md` 硬约束条目全 PASS 或 N/A

**归档摘要**：`Phase 2: op-code-gen → op_host/*.cpp + op_kernel/*.cpp (硬约束 PASS)`

---

## Phase 3：测试工程生成 → `op-test-gen`

**调用**：读取 `../op-test-gen/SKILL.md` 并按其流程执行。

**传入**：WORKDIR + op_name + op_snake

**DoD**：
- [ ] `<OpName>_AclNNInvocation/` 目录完整（run.sh / main.cpp / test_config.json / run_tests.py）
- [ ] `test_config.json` 用例数 ≥ 30
- [ ] `test_config.json` 包含 `performance_cases`，且每个 `case_id` 指向真实 case
- [ ] `run_tests.py --prepare-case <代表 case id> --print-command` 能为每个 `performance_cases` 条目生成可执行命令

**完成动作**：Phase 3 DoD 满足后必须立即进入 Phase 4。不得输出“Phase 4-6 后续步骤需要执行”或把 build/test 命令交给用户。

**归档摘要**：`Phase 3: op-test-gen → <OpName>_AclNNInvocation/ (<N> case)`

---

## Phase 4：编译 + 测试 + 修复 → `op-compile-debug`

**调用**：读取 `../op-compile-debug/SKILL.md` 并按其流程执行。

**传入**：WORKDIR + op_name + op_snake

**执行责任**：本 Phase 的 build、opp 安装、AclNN 测试、msprof 采集与自动修复必须由 `op-compile-debug` 实际执行。op-dev 不得把这些命令作为“用户后续步骤”输出。

**DoD**：
- [ ] 编译产物落地（`verify_kernel_install.sh` 通过）
- [ ] 精度测试全通过：`comparison_report.json` 中 `all_passed=true` 且 `pass_count == total_count`
- [ ] `test_report.md` / `comparison_report.json` / `perf_report.json` / `dev_report.md` / `development_record.md` 齐全
- [ ] `perf_report.json` 包含精度全过后采集的多个典型 shape 性能结果，至少覆盖 tiny/small、medium、large、最大或 xlarge、非对齐/尾块，以及主要数据类型计算路径；若不适用必须有中文 N/A 原因
- [ ] `test_report.md` 的 `## 性能结果` 已汇总每个代表 case 的 shape、dtype、shape_class、选择原因和 `Task Duration(us)`，不得只写平均值

**未完成判定**：修复未到上限但受时间/token/上下文限制中断，或测试仅部分通过（如 `2/22 PASS`），都必须写 `.opdev_checkpoint` 并停留在 Phase 4；不得进入 Phase 5-7，不得生成最终交付文件。

**归档摘要**：`Phase 4: op-compile-debug → test_report.md (精度 N/M PASS, 最终 Task Duration 平均 <T> us, 修复 <R> 轮)`

---

## Phase 5：性能优化 → `op-perf`

**调用**：读取 `../op-perf/SKILL.md` 并按其流程执行。

**传入**：WORKDIR + op_name + op_snake

> 约定：Phase 5 内部所有验证动作都由 `op-perf` 委托给 `op-compile-debug` skill 执行；`op-dev` 不额外插入第二套测试流程。

**前置**：Phase 4 DoD 全过（精度达标 + `perf_report.json` 存在）

**强制进入条件（MANDATORY）**：Phase 4 生成的 `perf_report.json` 只代表性能基线采集完成，**不得**视为 Phase 5 已完成。只要 Phase 4 DoD 全过，op-dev 必须立即调用 `op-perf`；不得因为已经有性能数据、已经刷新 `test_report.md`、或用户未再次要求优化而跳过 Phase 5。

**降级触发**：`environment.json.npu.available == false` → op-perf 自动进入降级模式（仅 Step 2 静态审查，跳过 profiling / 重编 / 精度验证）

**DoD**：
- [ ] `$OP_DIR/optimization_report.md` 存在
- [ ] Full 模式：精度测试仍全过（或所有优化都导致精度退化、回退到基线并在报告中标记“无可保留优化”）；降级模式：沿用 Phase 4 已全过的 `comparison_report.json`，并在 `optimization_report.md` 标记 `mode: degraded-static-only`
- [ ] Full 模式：`$OP_DIR/test_report.md` 的性能段已刷新为**最终一次测试**结果；降级模式：保留 Phase 4 性能段，并在 `optimization_report.md` / `dev_report.md` 写明 profiling / 重测 N/A 原因
- [ ] `$OP_DIR/dev_report.md` 追加 "Phase 5: 性能优化历史" 段
- [ ] `$OP_DIR/development_record.md` 迭代调优部分已记录调优前/后性能、保留优化数、回退优化数

**失败处置**（与其他 Phase 不同，Phase 5 失败≠算子失败）：
- Step 3 批验失败 → bisect 定位 culprit 并从 baseline 回退，循环到 PASS
- Step 5 条级优化导致精度退化 → 从 `*.step5_prev` 回退本条 → 继续下一条
- 所有优化都退化 → 回到 Phase 4 基线 → optimization_report.md 标“无可保留优化机会”→ **不算 Phase 失败**
- NPU 不可用 → 降级模式（建议清单式 report） → **不算 Phase 失败**
- 本 skill 承担精度守门责任（破坏精度的优化一律回退），op-dev 上层不额外拦截

**归档摘要**（三种形态之一）：
```
Phase 5: op-perf → Δduration=-X.X us / N 条优化保留 / M 条回退
Phase 5: op-perf → 无可保留优化机会（基线保留）
Phase 5: op-perf → degraded mode（NPU 不可用，仅静态审查，建议 N 项）
```

---

## Phase 6：官网基线判定与可选性能对比

读取 `shared/finalization.md` 的 Phase 6 协议执行。本阶段只负责判定官网对应、生成官方基线对比或合法跳过状态，并回写 `development_record.md`。

**触发条件**：Phase 5 完成后自动进入 Phase 6，无需用户显式触发。若 `$OP_DIR/optimization_report.md` 不存在，必须停留在 Phase 5，不得进入 Phase 6/7。

**DoD**：
- [ ] 已按 `shared/finalization.md` 判定官网对应关系
- [ ] Phase 6 状态只允许 `DONE` / `SKIPPED` / `SKIPPED_TEMPLATE_MISSING`
- [ ] `DONE` 时 `output/official_perf.json` / `output/official_baseline_report.md` / `output/profiling_official/` / `development_record.md` 官方基线段齐全
- [ ] `SKIPPED` / `SKIPPED_TEMPLATE_MISSING` 时只回写状态与原因，不强制生成官方基线产物，不阻塞 Phase 7

**归档摘要**：
```
Phase 6: 官网基线对比 → official_baseline_report.md (官网X.Xus vs 自定义Y.Yus, 加速比=Z.ZZ)
Phase 6: 官网基线对比 → SKIPPED（官网无对应算子）
Phase 6: 官网基线对比 → SKIPPED_TEMPLATE_MISSING（官网有对应算子，但本地模板缺失）
```

---

## Phase 7：用户指导手册生成（最终交付产物）

读取 `shared/finalization.md` 的 Phase 7 和最终交付闸协议执行。`user_guide.md` 是整个算子完成后的最后阶段产物，不属于 Phase 4 `op-compile-debug` 的编译测试职责。

**触发条件**：Phase 6 完成后自动执行。

**执行方式**：本 Phase 允许 `op-dev` 直接生成文档；这不是业务代码实现，不违反"不直接实现算子代码"约束。

**DoD**：
- [ ] `$OP_DIR/user_guide.md` 存在
- [ ] 已读取 `assets/user_guide_template.md` 并替换 `{{OpName}}`、`{{op_snake}}`、`{{OP_DIR}}`、`{{RUN_PACKAGE}}`、`{{RUN_PACKAGE_RELATIVE_TO_OP_PROJECT}}`
- [ ] 已执行 `shared/finalization.md` 的最终交付闸与一致性扫描
- [ ] `$OP_DIR/optimization_report.md` 存在；若不存在，说明 Phase 5 未执行完成，必须回到 Phase 5，不能生成或刷新 `user_guide.md`
- [ ] `development_record.md` 已记录 Phase 6 状态,**值必须是三态之一**:`DONE` / `SKIPPED` / `SKIPPED_TEMPLATE_MISSING`(语义见 `shared/finalization.md`);若状态字段缺失或为其他值,视为 Phase 6 未完成,必须回 Phase 6,不能生成或刷新 `user_guide.md`

**归档摘要**：
```
Phase 7: 用户指导手册 → user_guide.md
```

---

## 完成交付

执行 `shared/finalization.md` 的最终交付闸；任一闸门失败，必须回到对应 Phase，不得生成或刷新 `$OP_DIR/user_guide.md`。Phase 7 完成后，向用户展示最终交付结果和 Phase 0-7 摘要。

## 知识沉淀（全流程结束时执行）

若本轮产生了**可泛化的新知识**（通过 dev_report.md 的修复历史 / codegen_review.md 的异常 / op-design 的设计决策判断）：

1. **运行期问题 + 修复**（跨算子通用 + 跨版本稳定）→ 追加到 `shared/known_issues.md`（录入门槛见文件顶部）
2. **编译期 / API 易错点** → 升级到 `shared/code_patterns.md`
3. **通用 API 使用规则 / 接口选型 / 对齐与同步护栏** → 升级到 `shared/api_best_practices.md`
4. **可泛化的设计/开发经验** → 升级到 `shared/experience.md`
5. **经多次验证的通用模式** → 升级到 `shared/memory.md` 或 `shared/code_patterns.md`
6. **新的硬约束 / 沉默故障** → 升级到 `shared/hard-constraints.md`
7. **可泛化的性能优化模式 / profiling 解读 / 新性能陷阱** → 追加到 `../op-perf/references/optimization_patterns.md` 或 `../op-perf/references/msprof_guide.md`（op-perf 私有知识池，Phase 5 专属）

> ⚠️ **per-op / per-session 的一次性 bug 不录入 shared/**（Skills 是精选模板，不是累积工作日志）。只录符合"跨算子通用 + 跨版本稳定"门槛的条目。

## 失败处置统一规则

- Phase 0 `all_passed == false` → 停止 + 返回 `failed_checks`
- Phase 1-3 DoD 未过 → 停止 + 返回具体未过项（一般是前置未满足，比如用户跳过 Phase 触发）
- Phase 4 精度未全过但未到修复上限 → 写 `.opdev_checkpoint`，保持 Phase 4，继续修复；不得交付
- Phase 4 修复超上限 → 停止 + 返回 `dev_report.md` 诊断 + 建议人工介入方向；不得交付
- Phase 5 优化全 regressed 或 NPU 不可用 → **不停止**，回落到 Phase 4 基线 + degraded 标记的 optimization_report.md，算子仍作为完成交付

不抛异常，所有失败转为结构化报告。

## Context 归档规则（W3）

详细规则和摘要格式见 `shared/workflow_state.md`。每个 Phase 结束后只保留 1 行状态摘要 + 产物路径，完整日志和检查项写入文件。

## 交互模式

- **默认 auto**：从 Phase -1 一次到底，除非遇到真实 blocker，否则不在 phase 间停顿
- **用户显式"先停下"/"等我确认"**：只在用户指定的那个 Phase 完成后停下；恢复时只接受"继续"/"接着做"/"resume"
- **禁止项**：任何 phase 完成后都不得向用户发问“是否继续”；继续推进是 `op-dev` 的内部职责，不是用户需要手动确认的动作
- **受限中断**：时间/token/上下文限制不是成功条件；只能输出断点状态，下一次自动从 `.opdev_checkpoint` 继续

## 产物目录结构

见 `shared/workflow_state.md`。

## 共享资源

`shared/` 目录由 `op-dev` 直接读取，子 skill 通过 `../op-dev/shared/` 引用。
先读 `shared/INDEX.md` 定位阶段、算子类型或问题症状对应的资源，再按需展开具体文件，避免一次性吞读全部共享资料。

核心规则：

- `hard-constraints.md`、`api_best_practices.md`、`code_patterns.md` 是正确性护栏，Phase 2/4/5 必须按场景读取。
- `tiling_family_patterns.md`、`vector_tiling_reference.md`、`mix_fusion_patterns.md` 是路线细节，只有命中对应算子族时读取。
- `finalization.md`、`development_record_template.md`、`official_baseline_template.md` 只在 Phase 6/7 收束交付时读取。
- `workflow_state.md` 只在需要归档上下文或说明工作区布局时读取。

`scripts/collect_official_baseline.sh` 负责官网算子性能基线采集。
