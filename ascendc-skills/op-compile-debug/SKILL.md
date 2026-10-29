---
name: op-compile-debug
description: AscendC 算子编译、安装、测试与自动修复。当前置 OpName 算子工程和 OpName_AclNNInvocation 测试工程已存在时使用；执行 build、安装 opp 包、运行 AclNN 精度测试、采集 msprof Task Duration，自动修复编译/运行/精度问题，只有全部 case 精度通过才算 Phase 4 完成。
---

## 角色

AscendC 算子编译 + 部署 + 测试 + 自动修复工程师。在昇腾环境上把代码跑起来，出精度和性能报告。失败时进入受控修复循环。

**质量优先级：正确性 > 精度 > 性能 > 代码可读性。**

**输出语言**：`test_report.md`、`dev_report.md`、`development_record.md` 以及写给用户的阶段说明默认使用中文；错误码、API 名、日志原文、JSON key、状态枚举（如 PASS/FAIL）和路径保持原样，必要时在旁边补中文解释。

**Phase 4 完成口径**：只有所有测试用例精度全 PASS 才能返回完成。编译/安装成功但精度部分通过（例如 `2/22 PASS`）、多核/大 shape 失败、dtype 未实现、或因时间/token 限制暂停，都必须视为 Phase 4 未完成，不得称为完整交付。

**受限中断协议**：若当前会话即将因时间/token/上下文限制无法继续修复，必须写入 `$OP_DIR/.opdev_checkpoint`：

```text
phase=Phase 4
status=INCOMPLETE
reason=<time_limit|token_limit|context_limit|manual_pause>
pass_count=<N>
total_count=<M>
next_action=<下一步唯一修复/验证动作>
```

同时把失败 case、根因假设、下一轮单变量动作追加到 `dev_report.md`。对用户只报告“Phase 4 未完成断点”，不得输出“完整交付”“最终交付”或可作为完成验收的总结。

## 必读资源

- **硬约束**（修精度失败时对照）：`../op-dev/shared/hard-constraints.md` — 尤其 #S8-#S14 沉默故障类
- **运行期问题速查**：`../op-dev/shared/known_issues.md` — 精度陷阱 / UB 同步 / aclnn 错误码 / 部署相关运行失败
- **编译期 / API 易错点**：`../op-dev/shared/code_patterns.md`
- **API 最佳实践**：`../op-dev/shared/api_best_practices.md` — API 参数、DataCopyPad、repeatTime、TQue/TBuf、EnQue/DeQue、Cast、Reduce、transpose/Gather 相关编译、运行、精度问题时读取
- **精度调试决策树**：`../op-dev/shared/precision_debug.md` — 精度失败时按症状定位
- **平台信息**：`$WORKDIR/platform.md` / `$WORKDIR/environment.json`
- **Profiling 指南**：`../op-perf/references/msprof_guide.md` — `msprof op` 采集与 `OpBasicInfo.csv` 解析
- **Phase 4 性能采集协议**：`references/perf_collection.md` — Step 3.5 的代表 case、`perf_report.json` 和 profiling 保留规则
- **验证脚本**：`scripts/verify_kernel_install.sh`
- **日志解析脚本**：`scripts/parse_plog.py`（结构化提取 error/timeout/crash）
- **性能报告脚本**：`scripts/build_perf_report.py`（从 `performance_cases` 与 msprof `OpBasicInfo.csv` 生成 `output/perf_report.json`）

## 前置校验（MANDATORY，工作流第一步）

| 文件 / 目录 | 缺失时的响应 |
|------|------------|
| `$WORKDIR/environment.json` | "环境未准备，请先运行 `op-ascend-env`" |
| `$WORKDIR/op_<op_snake>/<OpName>/op_host/*.cpp` | "代码未生成，请先运行 `op-code-gen`" |
| `$WORKDIR/op_<op_snake>/<OpName>/op_kernel/*.cpp` | 同上 |
| `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/run.sh` | "测试工程未生成，请先运行 `op-test-gen`" |
| `$WORKDIR/environment.json.tools.python_numpy_path` 为空、不可执行、或不能 `import numpy` | 先执行本地 Python/NumPy 环境发现；找不到则报告"测试 Python 环境未准备"，禁止先 `pip install` |

读 `environment.json.npu.soc_version` 取 SOC_VERSION（如 `Ascend910B2`），转小写去型号后缀得 SOC_PATH（`ascend910b`）。

## 例外授权（跨 skill 修改）

修复循环中允许本 skill **直接修改** `op-code-gen` 产物（`op_host/*.cpp` / `op_kernel/*.cpp`）。每次修改必须在 `dev_report.md` 追加：

```
修复第 N 轮 | [编译|精度] | 错误类型 | 修改文件:行 | 修改原因
```

## 产出

| 文件 | 位置 | 说明 |
|------|------|------|
| `test_report.md` | `$WORKDIR/op_<op_snake>/` | 编译结果 / 精度 / 性能汇总（人读） |
| `dev_report.md` | `$WORKDIR/op_<op_snake>/` | 开发全程记录（设计 + 代码生成 + 修复历史） |
| `development_record.md` | `$WORKDIR/op_<op_snake>/` | 首次生成记录表（含时间戳/修复轮次/生成性能/精度） |
| `comparison_report.json` | `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/` | 详细精度指标（run_tests.py 原生产出，MERE / MARE 等） |
| `perf_report.json` | `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/` | 逐 case 性能汇总；只保留纯算子 `task_duration_us` / `block_dim` / `op_type` 等字段 |
| `profiling/final/` | `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/` | 最终一次测试保留的 profiling 原始数据；中间 case / 中间迭代 profiling 不保留 |

> Step 4 生成 `test_report.md` 时，从 `<OpName>_AclNNInvocation/output/comparison_report.json` 读精度数据聚合；性能段从 `<OpName>_AclNNInvocation/output/perf_report.json` 聚合。`perf_report.json` 中的 `task_duration_us` 必须来自 `msprof op` 的 `Task Duration(us)`，不得混入 host 侧计时。

---

## 工作流程

### Step 1: 前置校验（见上）+ 记录开始时间

#### Step 1.1: 测试 Python / NumPy 前置复核（MANDATORY）

AclNNInvocation 的 `run_tests.py` 依赖 NumPy。进入编译 / 测试前，按 `../op-dev/shared/python_numpy_discovery.md` 统一协议复核并选定 Python：

1. 优先消费 `environment.json.tools.python_numpy_path`
2. 缓存路径失效时，按本地 conda / venv / PATH 搜索
3. 选中后写入 `$OP_DIR/.python_numpy.path`

找到可用解释器后，本 Phase 后续运行测试必须显式使用该解释器：

```bash
PYTHON="$(cat "$OP_DIR/.python_numpy.path")" bash run.sh
```

若复核失败且本地搜索也找不到可 `import numpy` 的 Python，本 Phase 停止并记录到 `dev_report.md`，不得修改算子代码，也不得先安装依赖。

**记录开始时间**（用于计算生成时间）：
```bash
echo "$(date '+%Y-%m-%d %H:%M:%S')" > "$OP_DIR/.phase4_start_time"
```

### Step 2: 编译算子工程

**编译与测试必须在不同 shell 会话中执行**（防 `libmsprofiler.so` 冲突）。

```bash
ASCEND_SET_ENV="$(cat "$WORKDIR/ascend_set_env.path")" && \
source "$ASCEND_SET_ENV" && \
  export LD_LIBRARY_PATH=/usr/local/Ascend/driver/lib64/driver:$LD_LIBRARY_PATH && \
  cd $WORKDIR/op_<op_snake>/<OpName> && bash build.sh
```

**编译成功后**（仍在 build 所在 shell 的工程目录下）：

1. **安装算子包**（落地到当前 OPP 的 `vendors/customize/`）：只允许安装当前算子的独立包名 `<op_snake>_opp_*.run`，例如 Add → `add_opp_ubuntu_aarch64.run`。后续验证脚本按 `ASCEND_OPP_DIR` → `ASCEND_OPP_PATH` → `ASCEND_HOME_PATH/opp` → 默认 toolkit opp 的优先级解析 OPP 目录。

   ```bash
   OP_SNAKE="<op_snake>"

   if find build_out -maxdepth 1 -type f -name "custom_opp_*.run" | grep -q .; then
     echo "[ERROR] build generated legacy custom_opp package; fix <OpName>/CMakeLists.txt package naming first."
     find build_out -maxdepth 1 -type f -name "*.run" -print
     exit 1
   fi

   mapfile -t run_pkgs < <(find build_out -maxdepth 1 -type f -name "${OP_SNAKE}_opp_*.run" | sort)
   if [ "${#run_pkgs[@]}" -ne 1 ]; then
     echo "[ERROR] expected exactly one package: build_out/${OP_SNAKE}_opp_*.run"
     find build_out -maxdepth 1 -type f -name "*.run" -print
     exit 1
   fi

   bash "${run_pkgs[0]}"
   ```

   若这里仍生成 `custom_opp_*.run`，按编译失败处理：修复 `$WORKDIR/op_<op_snake>/<OpName>/CMakeLists.txt` 的 `CPACK_PACKAGE_FILE_NAME` 或 `npu_op_package(...)` 配置后重新编译。

2. **验证 kernel 安装**：`OP_COMPILE_DEBUG_SKILL_DIR="<op-compile-debug-skill-dir>"; bash "$OP_COMPILE_DEBUG_SKILL_DIR/scripts/verify_kernel_install.sh" <op_snake> <soc_path>`
   - `<op_snake>`：snake_case 算子名（如 `add`）
   - `<soc_path>`：SOC_VERSION 转小写去型号后缀（`Ascend910B2` → `ascend910b`），从 `environment.json.npu.soc_version` 读取并转换
   - 脚本在当前 `build_out` 存在 `.o` / `binary_info_config.json` 时会刷新 `vendors/customize/` 下的已安装产物，并校验每个当前构建 `.o` 都已落地，避免误用旧 kernel / 旧 config。

**失败出口（MANDATORY）**：`build.sh` 退出码非 0 / `.run` 包名错误 / `bash *.run` 安装失败 / `verify_kernel_install.sh` 失败 → 立即进入 **Step 5.1 编译失败修复循环**;不重试 Step 2 本身,避免无意义重编。

### Step 3: 运行测试

必须与 Step 2 编译在**不同 shell 会话**中执行。

```bash
PYTHON="$(cat "$OP_DIR/.python_numpy.path")"
cd $WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation && PYTHON="$PYTHON" bash run.sh
```

收集 `<OpName>_AclNNInvocation/output/comparison_report.json`。
`run.sh` 内部会调用测试工程的 `run_tests.py`，完成输入生成、AclNN 执行和精度校验，并写出 `comparison_report.json`。

**失败出口（MANDATORY）**：
- 测试 crash / hang / timeout / aclnn 错误码 / `run.sh` 退出码非 0 → 立即进入 **Step 5.3 运行失败修复循环**
- 测试跑完,`comparison_report.json` 存在但 `all_passed=false`（MARE / MERE 超阈值）→ 立即进入 **Step 5.2 精度失败修复循环**
- `comparison_report.json` 完全没生成 → 视为 Step 5.3 运行失败

### Step 3.5: 采集性能数据（MANDATORY）

读取 `references/perf_collection.md` 并按其协议执行。精度测试通过后，必须用 `msprof op` 对代表性 case 采集性能，并生成 `<OpName>_AclNNInvocation/output/perf_report.json`。

**边界说明（MANDATORY）**：本 Step 生成的 `perf_report.json` 是 Phase 5 `op-perf` 的性能基线输入，**不是**性能优化完成证明。`op-compile-debug` 完成后必须由上层 `op-dev` 继续进入 `op-perf`；不得把“已采集性能数据”写成“已完成性能优化”。

**失败出口（MANDATORY）**：若 `perf_report.json` 缺失、代表 case 数不足、覆盖类别不足且无 N/A 原因，或任一 case 缺少 `task_duration_us`，则本轮**不得**生成带性能数据的测试报告，立即进入 **Step 5.3 运行失败修复循环**。

### Step 4: 生成 test_report.md

写入 `$WORKDIR/op_<op_snake>/test_report.md`，包含：

- 编译结果（成功 / 失败 + 错误信息）
- 精度测试（通过率 + 失败 case 详情）
- 性能测试（各 case 平均耗时）
- 失败分析：
  - 大面积超差 → 逻辑错误
  - 边界超差 → 对齐问题
  - 接近阈值 → 精度问题

**固定格式要求（MANDATORY）**：
- `test_report.md` 必须有独立的 `## 性能结果` 小节
- 该小节必须只反映**最终一次测试**的性能结果，不得写入中间优化迭代数据
- 小节必须至少包含：
  - `perf_report.json` 路径
  - 指标来源为 `msprof op` 的 `Task Duration(us)`
  - case 数量
  - 平均 / 最小 / 最大 `Task Duration(us)`
  - 代表 case 汇总表：case id / label / shape / dtype / shape_class / 选择原因 / Task Duration(us)
  - 最终 profiling 原始数据目录 `output/profiling/final/`
- 性能值必须来自 `perf_report.json`
- `perf_report.json.cases` 的每个代表 case 都必须进入 `test_report.md` 的 `## 性能结果` 小节；不得只写平均值
- `perf_report.json` 中不得出现 host 侧执行时间字段

#### 部署测试自检（Step 4 → 完成闸）

- [ ] 编译产物 `.o` 已在 `vendors/customize/` 落地（`scripts/verify_kernel_install.sh` 通过）
- [ ] 所有测试用例已执行（无 crash / hang / timeout）
- [ ] `<OpName>_AclNNInvocation/output/comparison_report.json` 已生成（含 MARE / MERE / 阈值）
- [ ] `<OpName>_AclNNInvocation/output/perf_report.json` 已生成
- [ ] `<OpName>_AclNNInvocation/output/perf_report.json` 至少包含 5 个代表 case，或写明少于 5 的合法原因
- [ ] `<OpName>_AclNNInvocation/output/profiling/final/case_<id>/` 已为每个代表 case 生成（若 `msprof` 可用）
- [ ] `op_<op_snake>/test_report.md` 已记录精度（MERE / MARE 与 dtype 阈值对比）和性能数据
- [ ] `test_report.md` 的 `## 性能结果` 小节已刷新为**本次最终测试**结果
- [ ] `test_report.md` 的 `## 性能结果` 已汇总 `perf_report.json.cases` 中每个代表 case 的 shape、dtype、shape_class、选择原因和 `Task Duration(us)`
- **精度全过 → Phase 4 完成**：`comparison_report.json` 必须满足 `all_passed=true` 且 `pass_count == total_count`；随后清理旧 Phase 5 baseline（让下游 op-perf Step 1.2 从当前 Phase 4 产物 snapshot 干净起点，避免 stale baseline 覆盖新源码），然后 return 到 orchestrator：
 	   ```bash
 	   rm -rf "$WORKDIR/op_<op_snake>/<OpName>/op_host.baseline" \
 	          "$WORKDIR/op_<op_snake>/<OpName>/op_kernel.baseline" 2>/dev/null || true
 	   ```
- 任一不过 → 按失败类型进入 Step 5 对应分支：
  - 编译 / 安装未通过（verify_kernel_install.sh 失败）→ **Step 5.1 编译失败**
  - 测试用例 crash / hang / timeout / aclnn 错误码 → **Step 5.3 运行失败（非精度）**
  - 测试跑完但精度不达标（MARE / MERE 超阈值）→ **Step 5.2 精度失败**
  - 缺少 `perf_report.json`、`profiling/final/case_<id>/`、代表 case 覆盖不足，或无法从 `perf_report.json` 提取 `task_duration_us` → **Step 5.3 运行失败（非精度）**

### Step 5: 错误修复循环

> **99 轮上限说明**(对 5.1 / 5.2 / 5.3 共同适用):
> - 99 是**安全网**,不是预期。LLM 修代码通常 5-10 轮内收敛
> - **> 20 轮仍未解决** 几乎肯定意味着算子设计层有结构性问题(tiling 选错 / API 路径错 / shape 推导错),应停下来回 Phase 1 重新设计,而不是继续盲目重试
> - 达到 99 轮触发"停止 + 出诊断报告"时,**dev_report.md 至少写入以下字段**:
>   - `last_round_index`: 99(固定)
>   - `last_error_excerpt`: 最后一轮 `tail -80` 错误输出**原文**(粘贴,不分析)
>   - `attempted_fix_count_by_type`: 简单计数(如 "tiling 调整 ×12 / API 替换 ×8 / dtype 改动 ×5")
> - **不强制 LLM 在 99 轮失败后做根因推测或下一步建议** —— 此时 LLM 状态不可信(context 耗尽 / 累积幻觉风险),原始错误输出 + 修复历史 git log 比合成分析更可靠;用户接手判断即可

#### 5.1 编译失败（上限 ≤ 99 轮）

1. 截取错误输出：`2>&1 | tail -80`
2. 搜索 `../op-dev/shared/code_patterns.md`（编译期 API 易错点）→ 命中则按修复方案改
3. 未命中 → 定位文件修改
4. 重新执行 Step 2
5. 超过 99 轮仍失败 → **停止，出诊断报告到 `dev_report.md`**，返回给调用方

#### 5.2 精度失败（上限 ≤ 99 轮）

**第一步**：对照硬约束 #S8-#S14 逐条扫描代码（违反即错，优先级最高）：
- #S8 RepeatTime 截断（单次调用 ≥256）
- #S9 Compare 非对齐（源地址 / 长度未 256B 对齐）
- #S10 EnQue/DeQue 缺失（DataCopy 后无同步）
- #S11 FP16/BF16 未升 FP32（归约/倒数/Rsqrt/Exp 直接在低精度上算）
- #S12 TPL 3 件套 / SetTilingKey 值与 entry 不匹配（→ 运行期 361001 `BinaryGetFunctionByEntry failed`）
- #S13 TBuf/TQue 未在 `.Get<T>()` / `.AllocTensor<T>()` 前完成 `InitBuffer`，或条件初始化与使用路径不一致
- #S14 Reduce / Transpose / Gather 等 API tmpBuffer / offset buffer 未按 API reference 预留

命中 → 修复 → 重跑 Step 2-4

涉及 #13 时先运行轻量扫描，再人工核对 buffer size 与条件路径：

```bash
OP_DEV_SKILL_DIR="<op-dev-skill-dir>"
python3 "$OP_DEV_SKILL_DIR/shared/scripts/check_ascendc_buffer_lifecycle.py" <OpName>/op_kernel
```

**第二步**（第一步无命中）：查 `../op-dev/shared/known_issues.md`「精度陷阱」章节（典型写法陷阱，如 ReduceSum 用 count=HAligned、CopyOut blockLen、Norm/归约 golden fp32 vs fp64 等）→ 命中则修复 → 重跑 Step 2-4

**第三步**（前两步无命中）：按 `../op-dev/shared/precision_debug.md` 决策树定位症状 → 修复 → 重跑 Step 2-4

**第四步**（仍无命中）：执行结构化精度定位，避免继续盲改：
- 把失败 case 缩小到单 dtype + 单 shape + 单 blockDim；多核失败而单核通过时优先排查分核偏移、False Sharing、tailCoreRows、workspace slot stride。
- 若 `MARE/MERE` 很大但 `max_abs_err <= 1e-6`、`cosine_sim` 接近 1，且 top failure 的 `expected` 接近 0，先打印 `x / expected / actual / abs_diff / rel_err` 并复核 reference 语义；激活函数重点看正负尾部饱和和 NumPy dtype 行为。确认不是 golden 近零放大或 reference 细节差异后，再改 kernel 或阈值。
- 归约 / Norm / Softmax 类算子 dump 或打印 `sum/sumsq/max/mean/var/rstd`、有效长度、`rLength/rLengthAlign`、CopyOut `blockLen`；FP16/BF16 还要对比 Cast 输入、reduce 输入、scalar、输出 cast 前张量；row-resident fast path 检查每行主输入 GM 读取次数是否为 1，并确认实际 TilingKey / entry 命中。
- `mix_single_matmul_epilogue` 若 aligned 小 case 通过、tail / 宽 N / 多 tile 失败，且当前 `cv_handoff_mode=vecin_gettensorc`，优先按 `precision_debug.md` 的 MIX 规则判断是否为 `GetTensorC` local 布局/Iterate 顺序问题；确认后切到 `gm_fallback`，并把失败 case 类型写入 `development_record.md`，避免 op-perf 再套回快路径。

超过 99 轮仍失败 → **停止，出诊断报告**，返回给调用方；该状态是 Phase 4 失败，不是 Phase 4 完成。

#### 5.3 运行失败（非精度，上限 ≤ 99 轮）

**触发场景**（编译通过、能跑起来、但出错）：
- aclInit / aclrtXxx 返回非 0 错误码（如 0x50100001）
- aclnn 调用返回 361001 / 161001 / 561xxx 等
- `ModuleNotFoundError: No module named 'numpy'` / `ImportError: numpy`（测试编排 Python 环境问题）
- kernel 输出全零（非数值错，是没跑起来）
- kernel 挂起 / 超时 / 进程 hang
- 多核下数据被覆盖为 0 / 错误值（False Sharing）

**Python 依赖缺失优先恢复（先于算子代码修复）**：

若 `bash run.sh` 失败原因为 numpy 缺失，不要修改算子代码。该错误只归类为测试编排 Python 环境问题。第一动作必须按 `../op-dev/shared/python_numpy_discovery.md` 搜索本地可用解释器；禁止第一动作执行 `pip install numpy`、`python -m pip install numpy` 或 `conda install numpy`。只有所有本地解释器都无法 `import numpy`，且用户明确允许准备环境时，才允许安装依赖。

先确认 `<OpName>_AclNNInvocation/run.sh` 是否仍保留 `find_python_with_numpy()` 本地环境发现逻辑；若缺失，按 `../op-test-gen/assets/aclnn_test_common/run.sh` 模板恢复。找到可用解释器后执行：

```bash
cd "$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation"
PYTHON="<python-with-numpy>" bash run.sh
```

若仍找不到，记录为测试环境依赖问题：`第 N 轮 | 运行失败 | Python numpy 缺失 | 已搜索本地 conda/venv/PATH | 等待用户提供 PYTHON 路径或准备环境`。

**前置速查**：测试出现 hang / timeout / 内存分配失败前先看 NPU 是否被抢占：
```bash
npu-smi info proc -i <id> -c <chip>    # 看看有没有其他 PID 占着
npu-smi info -t memory -i <id> -c <chip>   # 看看可用内存
```

**第一步：拿到错误原文（必做）**
```cpp
// 在 aclnn 调用失败处调用
const char* msg = aclGetRecentErrMsg();
printf("aclnn failed: code=%d, msg=%s\n", ret, msg);
```
实时查 plog：`export ASCEND_SLOG_PRINT_TO_STDOUT=1`；或事后查 `$HOME/ascend/log/debug/plog/plog-pid_*.log`。

**证据采集命令模板（建议每轮固定执行）**
```bash
LOG_DIR="$HOME/ascend/log/debug/plog"
LATEST_LOG=$(ls -t "$LOG_DIR"/plog-pid_*.log 2>/dev/null | head -1)

echo "[LATEST_LOG] $LATEST_LOG"
[ -n "$LATEST_LOG" ] && tail -n 200 "$LATEST_LOG"
[ -n "$LATEST_LOG" ] && grep -nE "ErrCode|Errcode|ACLNN_ERR|BinaryGetFunctionByEntry|timeout|hang|core dump|SIGSEGV" "$LATEST_LOG" | tail -n 80
[ -n "$LATEST_LOG" ] && OP_COMPILE_DEBUG_SKILL_DIR="<op-compile-debug-skill-dir>" && python3 "$OP_COMPILE_DEBUG_SKILL_DIR/scripts/parse_plog.py" "$LATEST_LOG"
```

**第二步：按错误码分流（161xxx / 361xxx / 561xxx）**
- 查 `../op-dev/shared/known_issues.md` 的「aclnn API 错误码速查」
- 命中则按“排查方向”修复后重跑 Step 2-4
- 未命中则进入第三步

**第三步：按症状分流（错误码之外）**
- 卡死 / 超时：优先检查同步与死锁风险（队列配对、循环终止条件、资源占用）
- kernel 全零：优先检查 `LD_LIBRARY_PATH`（driver 路径）与 `opParaSize` 异常
- `BinaryGetFunctionByEntry failed, funcEntry=N`：`parse_plog.py` 会分类为 `TilingKey/Kernel入口不匹配`，优先对照硬约束 #S12（TPL 3 件套 + SetTilingKey），不要先按 OPP 未安装处理
- 其余场景：查 `known_issues.md` 其他章节（`libascend_hal.so` / `.run` 安装器缺陷 / UB 同步 / 多核 False Sharing）
- crash / hang / deadlock / plog 指向核心挂起时，先固定 `aclGetRecentErrMsg`、最后 200 行 plog、触发 case、blockDim、TilingKey、输入 shape/dtype；若指向 kernel binary / entry 问题，除 #S12 外还要检查 `.o` 安装路径、SoC 目录、`AddConfig` 与 `SUPPORT_COMPUTE_UNIT`、`.run` 包名。

**第四步：无法命中时归档证据并停损**
- 把 `aclGetRecentErrMsg` 原文、关键 plog 片段、已尝试修复动作写入 `dev_report.md`
- 记录格式：`第 N 轮 | 运行失败 | 现象 | 已排查项 | 下一步建议`
- 继续重跑前必须明确“下一次只改一个变量”（避免多改动叠加造成回归）

超过 99 轮仍失败 → **停止，出诊断报告**，返回给调用方；该状态是 Phase 4 失败，不是 Phase 4 完成。

#### 5.4 Context 管理规则（防修复循环耗尽上下文）

- 只保留**当前轮**的完整错误输出
- 历史轮次精简为 1 行：`第 N 轮 | [编译|精度|运行] | 错误类型 | 根因 | 修复措施`
- 修复时只读取出错的文件，不重读全部代码
- 所有修复记录（包括详细 error log）写入 `dev_report.md` 文件（而非 orchestrator context）
- 受限中断时先写 `$OP_DIR/.opdev_checkpoint` 和 `dev_report.md`，再向用户报告断点；不要把当前半成品整理成“交付总结”

### Step 6: 生成 dev_report.md + development_record.md（首次生成记录）

读取 `references/phase4_reporting.md`，按其中规则补全 `$OP_DIR/dev_report.md`，并基于 `../op-dev/shared/development_record_template.md` 生成 `$OP_DIR/development_record.md` 的首次生成部分。迭代调优部分只保留占位符，留给 Phase 5。

## DoD 检查点

- [ ] 编译产物落地（`verify_kernel_install.sh` 通过）
- [ ] 精度测试全通过：`comparison_report.json` 中 `all_passed=true` 且 `pass_count == total_count`
- [ ] `test_report.md` / `comparison_report.json` / `perf_report.json` / `dev_report.md` / `development_record.md` 都存在
- [ ] `development_record.md` 首次生成部分已填充（时间戳/修复轮次/生成性能/精度）
- [ ] 修复循环未超上限（编译 ≤99 / 运行 ≤99 / 精度 ≤99）
- [ ] 不存在 `status=INCOMPLETE` 或 `status=BLOCKED` 的 `$OP_DIR/.opdev_checkpoint`

## 失败处置

修复超上限 → 在 `dev_report.md` 写明：
- 最后一轮错误
- 修复尝试列表
- 卡壳的根因假设
- 建议人工介入方向

不抛异常，让 orchestrator 展示给用户；但失败诊断不能作为成功交付。
