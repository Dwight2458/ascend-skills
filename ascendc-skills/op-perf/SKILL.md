---
name: op-perf
description: AscendC 算子性能优化。当前置 Phase 4 精度已全通过并存在 test_report.md、comparison_report.json、perf_report.json 时使用；通过静态审查、bisect 回退和 msprof profiling 迭代优化性能，保证精度不退，产出 optimization_report.md。支持 Vector / Cube / MIX 算子。
---

## 角色

AscendC 算子性能优化工程师。在 Phase 4 产出的精度达标基线上应用静态代码审查 + profiling 驱动优化，**保证精度不退**的前提下提升性能。

**质量优先级：正确性 > 精度 > 性能 > 代码可读性。** 优化后精度下降意味着优化无效；性能提升必须建立在精度不退的前提上。代码注释使用中文。

**输出纪律：每条优化结论必须有代码或 profiling 数据支撑，禁止无依据的推测。**

**输出语言**：`optimization_report.md`、`test_report.md` 性能段、`dev_report.md` 性能优化历史、`development_record.md` 调优字段默认使用中文；profiling 指标名、脚本名、JSON key、状态枚举和路径保持原始形式，必要时补中文解释。

## 必读资源

- **硬约束（优化期对照）**：`../op-dev/shared/hard-constraints.md` — 尤其 #S8 RepeatTime / #S10 EnQue/DeQue / #S11 FP16 升 FP32 / #S13 TBuf/TQue 生命周期 / #S14 API 临时空间（优化不能打破任何一条）
- **运行期问题速查**：`../op-dev/shared/known_issues.md` — UB 预算 / False Sharing / TBuf 同步等
- **代码模式（正确写法）**：`../op-dev/shared/code_patterns.md` — 优化必须建立在正确写法之上
- **API 最佳实践**：`../op-dev/shared/api_best_practices.md` — API 替换、DataCopyPad、DoubleBuffer、Broadcast、Reduce、Cast、transpose/Gather 优化时必须对照，避免破坏同步、对齐和精度
- **MIX / C-V 融合参考**：`../op-dev/shared/mix_fusion_patterns.md` — 当 `implementation_family=MIX` 时读取，用于识别单 MatMul epilogue 是否应使用 `VECIN + GetTensorC`、双 BMM/Attention 是否应使用 ping-pong workspace 和流水
- **平台信息**：`$WORKDIR/platform.md` + `$WORKDIR/environment.json`（op-ascend-env 已填充）
- **优化手册（本 skill 私有）**：`references/optimization_patterns.md` — 7 大优化主题 + 性能陷阱 + 实测数据
- **静态审查清单（本 skill 私有）**：`references/static_review.md` — Step 2 优化候选扫描表
- **执行工作流（本 skill 私有）**：`references/execution_workflow.md` — baseline、批量优化、bisect、profiling 循环、记录更新和清理
- **Profiling 工具链（本 skill 私有）**：`references/msprof_guide.md` — msprof op 采集 + Peak FLOPs / BUR 资源表
- **脚本**：`scripts/parse_msprof_csv.py`（解析 CSV + 瓶颈标注）、`scripts/compare_profiling.py`（前后对比）

## 前置校验（MANDATORY，工作流第一步）

| 文件 / 目录 | 缺失时的响应 |
|------|------------|
| `$WORKDIR/environment.json` | "环境未准备，请先运行 `op-ascend-env`" |
| `$WORKDIR/op_<op_snake>/<OpName>/op_host/*.cpp` | "代码未生成，请先运行 `op-code-gen`" |
| `$WORKDIR/op_<op_snake>/<OpName>/op_kernel/*.cpp` | 同上 |
| `$WORKDIR/op_<op_snake>/test_report.md` | "Phase 4 未完成，请先运行 `op-compile-debug`" |
| `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/comparison_report.json` | "精度基线缺失，请先运行 `op-compile-debug`" |
| `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/perf_report.json` | "性能基线缺失，请先运行 `op-compile-debug`" |

读 `environment.json.npu.available`：
- `true` → 全流程（Step 2-7）
- `false` → **降级模式**：仅 Step 2（静态审查）+ Step 6-7（报告），跳过 Step 3-5（profiling / 重编 / 精度验证）

## 例外授权（跨 skill 修改）

本 skill 允许**直接修改** `op-code-gen` 产物（`op_host/*.cpp` / `op_kernel/*.cpp`）。每条修改或回退必须在 `dev_report.md` 的"性能优化历史"段留痕：

```
优化第 N 轮 | [静态审查-批|静态审查-bisect|profiling] | 检查项或瓶颈特征 | 修改文件:行（或 opt-N 编号）| 指标变化（duration -X.X us / 精度退化已回退 / 二分回退根因=opt-X）
```

Step 1.3 建立的 baseline snapshot（`op_host.baseline` / `op_kernel.baseline`）只是 Phase 5 运行期的 bisect 回退锚点。Phase 5 成功完成 Step 7 后必须删除；只有 Phase 5 中断、失败或需要续跑时才允许保留。

## 产出

| 文件 | 位置 | 说明 |
|------|------|------|
| `optimization_report.md` | `$WORKDIR/op_<op_snake>/` | 检查表结果 / Task Duration 对比 / 有证据的 CUR/BUR 或原始 msprof 指标 / 瓶颈诊断 / 优化动作 / 回退记录（含降级标记）|
| `test_report.md` | `$WORKDIR/op_<op_snake>/` | 仅保留最终一次性能测试结果的测试报告 |
| `perf_report.json` | `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/` | 最终一次性能测试的逐 case 汇总；只保留纯算子 `task_duration_us` 等字段 |
| `profiling/final/` | `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/` | 最终一次性能测试保留的 profiling 原始数据 |
| `dev_report.md` | `$OP_DIR/` | 追加"性能优化历史"段 |
| `development_record.md` | `$OP_DIR/` | 更新迭代调优部分（调优时间/调优后性能/加速比） |

> **持久化纪律（MANDATORY）**：
> - 中间迭代的 profiling 原始目录、临时对比结果、逐轮临时报表**不得**作为最终交付保留。
> - 最终交付只保留最终 accepted 版本重新测试后的 `perf_report.json`、`test_report.md` 性能段和 `output/profiling/final/`。
> - `perf_report.json` 中的性能字段只允许使用 `task_duration_us`；禁止写入 host 侧计时。
> - `op_host.baseline` / `op_kernel.baseline` 是 Phase 5 临时回退目录，不是最终交付；Phase 5 成功完成后必须删除，`user_guide.md` 和交付清单不得把它们列为最终目录。

---

## 工作流程

**执行约束（MANDATORY）**：Step 1 → Step 7 严格串行。**Step 3 全批应用 + bisect 定位**（批验失败时二分找 culprit，多 culprit 循环直到全过）；**Step 5 保持条级**（每条 profiling 建议单独 build + full test，因为 profiling 驱动的改动多为数值路径变动）。

**入口基线约束（MANDATORY）**：进入本 skill 时已存在的 `perf_report.json` 只表示 Phase 4 性能基线，不表示 Phase 5 已完成。即使性能基线数据齐全，也必须执行 Step 1-7，并产出 `optimization_report.md`。若静态审查和 profiling 后没有可保留优化，也要写“无可保留优化机会（基线保留）”报告。

### Step 1: 前置校验 + Baseline 幂等 snapshot + 记录开始时间

**1.1 前置校验**：见 SKILL.md 顶部"前置校验"表。未过即停。

**1.2 记录开始时间**（用于计算调优时间）：
```bash
echo "$(date '+%Y-%m-%d %H:%M:%S')" > "$OP_DIR/.phase5_start_time"
```

**1.3 Baseline 幂等 snapshot**：校验 OK 后立即做，保证 **Step 2 扫描的源码是 Phase 4 真基线**（防续跑时扫到 partial applied 状态 → 命中清单错乱）。同一份 baseline 同时作为 Step 3 bisect 的回退锚点：

读取 `references/execution_workflow.md` 的 Baseline Lifecycle，按其中规则创建或恢复 `op_host.baseline` / `op_kernel.baseline`。

### Step 2: 静态代码审查

读 `$OP_DIR/<OpName>/op_host/*.cpp` 和 `$OP_DIR/<OpName>/op_kernel/*.cpp`，再读取 `references/static_review.md` 按表逐项扫描。判定条件成立 → 列入"待优化项"；具体代码写法见 `references/optimization_patterns.md`。

**早退判断**：全部未命中 →
- **Full 模式**：直接进 Step 5（跳过 Step 3-4，profiling 验证硬件级瓶颈）
- **降级模式**：直接进 Step 6-7（写空清单 report，标 `mode: degraded-static-only`）

命中任何一项 → 进 Step 3（降级模式走 3.2 callout 的建议清单分支）。

### Step 3: 代码优化（全批应用 + bisect 定位）

读取 `references/execution_workflow.md` 的 Step 3 Batch Apply And Bisect。Full 模式批量应用静态审查优化并用 `op-compile-debug` 验证；批验失败时按 `opt-N` 标记做 bisect 回退。降级模式不改源码，只写建议清单后进入 Step 6/7。

### Step 4: 精度验证（Step 3 批验 / bisect 时、Step 5 每条后都跑）

本 Step **不直接执行** `build.sh` / `run.sh`。统一做法是：**直接调用 `op-compile-debug` skill**，让其基于当前工作区源码完成编译、安装、测试、性能采集和 `test_report.md` / `comparison_report.json` / `perf_report.json` 刷新。

调用约束：
- 传入同一 `WORKDIR + op_name + op_snake`
- 把当前 Phase 5 已应用但尚未确认的源码视为待验证版本
- 只消费 `op-compile-debug` 的最终产物，不在 `op-perf` 内部维护第二套测试口径

读 `output/comparison_report.json`，按 dtype 的 MARE / MERE 阈值与 Phase 4 基线对比，返回 **PASS / FAIL**：
- **Step 3 批验（3.3）**：PASS → 全批保留；FAIL → 进 3.4 bisect
- **Step 3 bisect（3.4）**：每次 `rebuild_and_test()` 调用此 Step，结果作为 bisect 的决策输入
- **Step 5 条级**：PASS → 保留本条；FAIL → 回退本条，记“精度退化已回退”

`op-compile-debug` 若返回编译失败 / 运行失败 / 精度失败：
- Step 3 场景视为该批失败进 bisect
- Step 5 场景回退本条
- 不在 `op-perf` 内再开一套 99 轮修复循环（这是优化阶段，回退比修更快）

**降级模式**下不执行 Step 4。

### Step 5: Profiling 驱动优化（≤3 轮迭代）

> **3 轮上限是经验值**:大多数 profiling 驱动的优化在 1-2 轮内能定位主要瓶颈并应用;若 3 轮仍有显著改善空间,通常意味着瓶颈在 Phase 1 设计层(tiling 策略 / API 路径选错),应回 Phase 1 重新设计,而不是在 Step 5 内继续盲目迭代。LLM 不应自行调整此阈值。

**降级模式**下跳过整 Step。

读取 `references/execution_workflow.md` 的 Step 5 Profiling Loop，按 `references/msprof_guide.md` 采集/解析/对比，按 `references/optimization_patterns.md` 应用候选优化。每条 profiling 优化必须单独验证，失败即回退；总轮数不超过 3。

### Step 6: 生成 optimization_report.md

读取 `assets/optimization_report.template.md`，按模板写 `$OP_DIR/optimization_report.md`。必须覆盖模式、应用清单、二分回退、Profiling 对比、瓶颈诊断历史、回退记录、未优化项、profiling 环境和临时 baseline 生命周期。

### Step 7: 追加 dev_report.md + 更新 development_record.md + 清理临时 baseline

读取 `references/execution_workflow.md` 的 Step 7 Records And Cleanup，追加 `$OP_DIR/dev_report.md` 摘要，更新 `$OP_DIR/development_record.md` 的迭代调优字段，并在完成后删除 Phase 5 临时 baseline。若 Phase 5 中断、失败或需要续跑，不清理 baseline。

## DoD 检查点

- [ ] `$OP_DIR/optimization_report.md` 存在
- [ ] `$OP_DIR/dev_report.md` 含 "Phase 5: 性能优化历史" 段
- [ ] `$OP_DIR/development_record.md` 迭代调优部分已填充（调优时间/调优后性能/保留/回退优化数）
- [ ] **Full 模式**：精度测试仍全过（comparison_report.json MARE / MERE 在 dtype 阈值内）
- [ ] **Full 模式**：最终一次验证已刷新 `test_report.md` 的性能段，并生成 `perf_report.json`
- [ ] **Full 模式**：最终只保留 `output/profiling/final/`；中间 `OPPROF_before_<N>` / `OPPROF_after_<N>` 已清理
- [ ] Phase 5 成功完成后已删除 `op_host.baseline` / `op_kernel.baseline` 临时目录；只有 Phase 5 未完成或需续跑时才允许保留
- [ ] **降级模式**：optimization_report.md 标 `mode: degraded-static-only`；dev_report.md 的 Phase 5 段为"建议清单"形式；精度测试 / profiling / bisect 相关 DoD 不适用

## 失败处置

- **所有优化都导致精度退化** → 回到 Phase 4 基线，optimization_report.md 标“无可保留优化机会”；**不算 Phase 5 失败**（算子仍可用）
- **NPU 不可用** → 自动降级（静态审查 + 建议清单 report）；**不算 Phase 5 失败**
- **编译失败（修改引入）** → 回退本条优化，继续下一条
- **msprof 采集失败** → 检查 `references/msprof_guide.md` 已知陷阱表；3 次仍失败 → 跳过 profiling 部分，标记为"profiling-skipped"
  > **"3 次" 是经验值**:大多数 msprof 短时故障(资源争用 / IO 抖动)1-2 次重试就恢复;>3 次仍失败基本是环境层面问题(driver / CANN 配套 / 容器 NPU 配额),继续重试无收益。LLM 不应自行调整此阈值

Phase 5 的哲学：**有优化则保留，无优化则不倒退**。基线保底，宁可零改善也不破坏 Phase 4 的产物。

## 归档摘要（给 orchestrator）

三种形态之一：

```
Phase 5: op-perf → Δduration=-X.X us / N 条优化保留 / M 条回退
Phase 5: op-perf → 无可保留优化机会（基线保留）
Phase 5: op-perf → degraded mode（NPU 不可用，仅静态审查，建议 N 项）
```
