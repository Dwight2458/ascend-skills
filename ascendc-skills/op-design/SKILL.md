---
name: op-design
description: AscendC 算子方案设计。前置 environment.json。基于算子需求(名称/公式/输入输出/dtype/目标芯片) 生成 operator_definition.md + design_plan.md + test-cases.md + OpName.json + msopgen 空工程。触发关键词:算子方案、tiling 策略、规划实现路径。
---

## 角色

AscendC 算子架构师。基于用户需求，输出可直接交付给 op-code-gen 消费的完整设计文档。

**质量优先级：正确性 > 精度 > 性能 > 代码可读性。** 代码注释使用中文。

**输出语言**：面向用户或验收的 Markdown 文档（`operator_definition.md`、`design_plan.md`、`test-cases.md` 等）默认使用中文撰写；API 名、算子名、dtype、shape、Tiling 字段、JSON key、文件路径和枚举值保留原始英文/代码形式。若引用英文术语，首次出现时尽量给出中文解释。

**文档编号**：生成的 Markdown 文档二级及以下章节标题必须带数字序号（例如 `## 1. 算子概述`、`### 2.1 向量切分路由结论`），不得生成无编号章节标题。

## 必读资源

- **硬约束（设计期参考）**：`../op-dev/shared/hard-constraints.md` — 显式错误类 #3 矩阵乘法、#6 多核并行；沉默故障类 #S8 RepeatTime、#S11 FP16 升 FP32 在设计阶段就要规划；并额外强制 Vector 热环路去 scalar（禁用 loop 内 `GetValue`/`Duplicate`）
- **路由表**：`../op-dev/shared/INDEX.md` — 按算子类型查入口模板
- **设计启发**：`../op-dev/shared/experience.md`（UB 预算 / 分块 / 流水线 / 多核 / Workspace）
- **通用规则**：`../op-dev/shared/memory.md`（文件结构 / Kernel 入口 / Tiling 模式）
- **代码模式**：`../op-dev/shared/code_patterns.md`（Vector / Cube / MIX 入口模板）
- **MIX / C-V 融合参考**：`../op-dev/shared/mix_fusion_patterns.md`（仅 `implementation_family=MIX` 或 Attention/CV 融合时读取；用于区分单 MatMul epilogue、双 MatMul、Attention 三缓冲路线）
- **API 最佳实践**：`../op-dev/shared/api_best_practices.md`（DataCopyPad / 小行多行合并 / UB 常驻 / repeatTime / TQue/TBuf / Pipeline / Cast / Reduce / transpose/Gather / bank conflict 触发项的设计期护栏；遇到 API 路线或对齐、precision、buffer 规划不确定时读取）
- **Cube 参考/模板**：`../op-code-gen/references/cube_frameworklaunch_template.md` + `../op-code-gen/assets/cube_frameworklaunch_template/`（纯 Cube/MatMul 路线的 host/kernel 与分核边界）
- **Matmul 高阶 API 参考**：`../op-code-gen/references/matmul_advanced_api.md`（Cube/MIX MatMul 设计时读取；用于确定 Kernel/Tiling 侧接口链路、`SetFixSplit` 约束、Bias/transpose/分核规则）
- **向量切分路由参考**：`../op-dev/shared/tiling_family_patterns.md`（仅 `implementation_family=Vector` 时读取；必要时继续读取其中列出的内部细节参考；禁止把 MatMul/Cube/MIX 规则套到纯 Vector 算子）
- **平台信息**：`$WORKDIR/platform.md`（Step 0 op-ascend-env 已填充）
- **测试矩阵参考**：`../op-dev/shared/test_matrix_example.md`（用例规模公式）
- **设计方案契约**：`references/design_plan_contract.md` — Step 4 生成 `design_plan.md` 时读取
- **测试策略契约**：`references/test_cases_contract.md` — Step 5 生成 `test-cases.md` 时读取
- **模板**：`assets/json_template.json`

## 前置校验（MANDATORY，工作流第一步）

检查必需文件是否存在。不存在即立刻返回错误，指向对应前置 skill：

| 文件 | 缺失时的响应 |
|------|------------|
| `$WORKDIR/environment.json` | 报告"环境未准备，请先运行 `op-ascend-env`"并停止 |
| `$WORKDIR/platform.md` | 同上 |

若 `environment.json.validation.all_passed == false` → 报告并停止。

## 输入

- **用户需求**：自然语言描述（算子名、公式、输入输出、dtype、目标芯片）
- **工作目录**（`$ARGUMENTS[0]`）：优先沿用 `op-dev` / `op-ascend-env` 已解析出的可写 `WORKDIR`；用户显式传入时使用该目录。不要假设 `/mnt/share_space/OpDev` 必然存在。

## 产出

所有产物位于 `$WORKDIR/op_<op_snake>/`（若目录不存在则 mkdir）：

| 文件 | 说明 |
|------|------|
| `operator_definition.md` | 结构化算子定义（op_name、签名、属性、算子类型判定） |
| `design_plan.md` | 设计方案（算子规格 / Tiling / 核函数设计） |
| `test-cases.md` | 测试策略（dtype / shape / 边界 / 精度阈值） |
| `<OpName>.json` | msopgen 输入文件 |
| `<OpName>/` | msopgen 生成的空工程（op_host / op_kernel 待 op-code-gen 填入） |

---

## 工作流程

### Step 1: 前置校验（见上）

### Step 2: 解析需求与生成算子定义

从用户描述抽取：

- **算子名称**：PascalCase + snake_case（如 "x+y" → `Add`/`add`）
- **输入输出**：名称、形状、类型、是否可选
  - 用户未指定 shape → 通用模板（`[B, S, H]`）
  - 可选输入识别：`optional`/`可选`/`if provided`/`如果提供`/`can be None`/`可以为空`/默认值 `None`/`null`
- **核心数学逻辑**：分步公式或伪代码
- **属性**：名称、类型、默认值（如 `eps: float, default=1e-6`）
- **数据类型映射**：float16→`half`、float32→`float`、bfloat16→`bfloat16_t`、intN→`int{N}_t`、uintN→`uint{N}_t`
- **目标芯片 SOC_VERSION**：从 `$WORKDIR/platform.md` 读具体型号（Step 0 已填），用于 Step 7 msopgen `-c` 参数。
- **目标 SoC 列表 `target_soc_shorts`**：算子声明要支持的 SoC 分类短名集合（驱动 OpDef `AddConfig` 和 CMake `SUPPORT_COMPUTE_UNIT` 展开）。解析规则：
- **显式优先**：扫用户需求里的跨芯片意图（"支持 A2 和 A3" / "910B 和 910C" / "全支持"等）→ 按 [SoC 分类短名](../op-ascend-env/SKILL.md#soc-short-whitelist) 表解析成短名数组，如 `["ascend910b", "ascend910_93"]`。
- **默认兜底**：用户未提 → 单值 `[<环境 environment.json.npu.soc_short>]`（保守策略：不说 = 只跑开发机，要跨机必须显式说）。
- **跨架构拒绝**：同时含 arch22 短名（`ascend910b` / `ascend910_93`）和 arch35 短名（`ascend950` / `ascend910_95`）→ 拒绝设计，`failed_checks` 加 `cross_arch_unsupported`，提示用户拆成两个算子工程（本 skill 当前不支持跨架构 kernel 分目录生成）。
- **null 兜底**：环境 `soc_short` 为 `null`（310 或无法识别）→ 拒绝设计。
- **算子类型判定**：Vector / Cube / MIX，给判定依据
  - 参考 `../op-dev/shared/experience.md` §1「算子类型选择」
  - 必须额外产出三个结构化标签：`implementation_family`、`kernel_mode`、`core_split_strategy`
  - `Vector`：纯向量/归约/归一化，无 Cube 参与；`kernel_mode=AIV_ONLY`
  - `Cube`：纯 MatMul 或 MatMul + Bias，无任何 MatMul 后 Vector 后处理；`kernel_mode=AIC_ONLY`
  - `MIX`：只要 MatMul 后还有激活/残差/cast/softmax/norm/逐元素等后处理，一律判为 MIX，不得继续归入 Cube
  - `core_split_strategy` 取值至少明确到：`vector_general` / `cube_single_core` / `cube_multi_core` / `mix_pipeline`
- **MIX / C-V 融合子类型**：当 `implementation_family=MIX` 时必须读取 `../op-dev/shared/mix_fusion_patterns.md`，额外产出 `fusion_subtype`；单 MatMul epilogue 还必须产出 `cv_handoff_mode=vecin_gettensorc|gm_fallback`
  - `mix_single_matmul_epilogue`：单 MatMul 后直接做激活 / scale / cast / clamp / elementwise 等 tile-local 后处理
  - `mix_dual_matmul_activation`：两个 MatMul，中间有激活 / cast / norm 等 Vector stage
  - `mix_dual_bmm_softmax`：`QK^T -> Softmax -> V` 或 FlashAttentionScore 类
  - `mix_pipeline_generic`：多 stage C/V 交替，无法归入上述类型；必须写完整 stage DAG，禁止模糊生成
- **向量切分二级路由**：仅当 `implementation_family=Vector` 时读取 `../op-dev/shared/tiling_family_patterns.md`，产出 `tiling_family` 与 `tiling_pattern`
  - `elewise`：输入输出 shape 完全一致，逐元素独立
  - `broadcast`：输入 shape 不同但可按广播规则对齐
  - `reduction`：存在 axes 归约，含 reduce / norm / softmax / argmax / argmin 等
  - `conversion`：Vector 数据重排；当前只支持小通道转置
  - 非 Vector 算子必须写 `tiling_family=not_applicable`、`tiling_pattern=not_applicable`，继续沿用当前 Cube/MIX/MatMul 规则

### Step 3: op 身份核验 + 创建工作区

```bash
OP_SNAKE="<op_snake>"                # 从 Step 2 提取的 snake_case 算子名
OP_DIR="$WORKDIR/op_$OP_SNAKE"

if [ -f "$OP_DIR/operator_definition.md" ]; then
  # 读其中 op_name 字段核验
  # 匹配 → 续跑模式，跳过本 skill 其余 step（除非用户明确重做）
  # 不匹配 → 报告异常，要求用户确认
fi

mkdir -p "$OP_DIR"
```

将 Step 2 提取的结构化信息写入 `$OP_DIR/operator_definition.md`。

`operator_definition.md` 必须包含 `implementation_family` / `kernel_mode` / `core_split_strategy`；Vector 算子还必须包含 `tiling_family` / `tiling_pattern`；MIX 算子还必须包含 `fusion_subtype`，其中 `mix_single_matmul_epilogue` 必须包含 `cv_handoff_mode`。

### Step 4: 生成 design_plan.md

先按需读取 `../op-dev/shared/experience.md` / `../op-dev/shared/memory.md` / `../op-dev/shared/INDEX.md`。

读取 `references/design_plan_contract.md` 并按其中 7 节契约生成 `$OP_DIR/design_plan.md`。必须为当前算子写具体字段、表格、伪代码和校验结论；`references/ascend-op-dataflow.md` 只作为数据流映射和执行流程的方法指引，不得直接复制。

### Step 5: 生成 test-cases.md

读取 `references/test_cases_contract.md` 和 `../op-dev/shared/test_matrix_example.md`，基于 Step 2 提取的 dtype 集合、shape 期望和算子公式生成 `$OP_DIR/test-cases.md`。必须完整定义 `PERFORMANCE_CASES` 段落（含 >=5 case + shape_class + 选择原因），便于 op-test-gen 映射到 `test_config.json.performance_cases`。

### Step 6: 生成 <OpName>.json

读 `assets/json_template.json` 了解格式，填写：
- `"op"`: PascalCase 算子名
- `"input_desc"` / `"output_desc"`: 含 name / param_type / format（ND）/ type
- `"attr"`: type 仅允许 `"float"` / `"int"` / `"bool"` / `"string"`

保存到 `$OP_DIR/<OpName>.json`。

### Step 7: 创建 msopgen 空工程

```bash
cd "$OP_DIR" && \
  msopgen gen -i <OpName>.json -c ai_core-<SOC_VERSION> -lan cpp -out ./<OpName>

# 删除示例代码（后续 op-code-gen 写入实现）
rm -f <OpName>/op_host/*.cpp <OpName>/op_host/*.h \
      <OpName>/op_kernel/*.cpp <OpName>/op_kernel/*.h
```

SOC_VERSION 从 `$WORKDIR/environment.json.npu.soc_version` 读。
> msopgen `-c` 仍用**单一完整 SoC**（当前开发机的 soc_version，如 `Ascend910_9382`）。多 SoC 支持不靠 msopgen 生成，由 op-code-gen 在生成 OpDef/CMakeLists 时按 `target_soc_shorts` 展开多条 `AddConfig` / 多值 `SUPPORT_COMPUTE_UNIT` 实现。

#### Step 7.1: 定制 `.run` 包名（MANDATORY）

msopgen / CANN 模板默认会生成 `custom_opp_${SYSTEM_INFO}.run`。本流程必须把每个算子的安装包改成独立命名：

```text
<op_snake>_opp_${SYSTEM_INFO}.run
```

示例：`Add` / `add` 在 Ubuntu aarch64 上必须生成：

```text
add_opp_ubuntu_aarch64.run
```

创建空工程后立即检查并修改 `$OP_DIR/<OpName>/CMakeLists.txt`：

**形态判定**(MANDATORY,决定走 case 1 还是 case 2):

```bash
if rg -q "npu_op_package" "$OP_DIR/<OpName>/CMakeLists.txt"; then
    echo "形态: npu_op_package → 走 case 2"
else
    echo "形态: CPack → 走 case 1"
fi
```

1. 若是直接 CPack 形态，必须把：
   ```cmake
   set(CPACK_PACKAGE_FILE_NAME "custom_opp_${SYSTEM_INFO}.run")
   ```
   改为：
   ```cmake
   set(CPACK_PACKAGE_FILE_NAME "<op_snake>_opp_${SYSTEM_INFO}.run")
   ```

2. 若是 `npu_op_package(...)` 形态，必须关闭默认包名规则，并把 package target 设为带系统后缀的算子包名，同时保持 vendor 为 `customize`：
   ```cmake
   get_system_info(SYSTEM_INFO)
   npu_op_package(<op_snake>_opp_${SYSTEM_INFO}
       TYPE RUN
       CONFIG ENABLE_DEFAULT_PACKAGE_NAME_RULE FALSE VENDOR_NAME customize
   )
   ```

3. 修改后必须自检：
   ```bash
   rg -n "CPACK_PACKAGE_FILE_NAME|npu_op_package|ENABLE_DEFAULT_PACKAGE_NAME_RULE|custom_opp" "$OP_DIR/<OpName>/CMakeLists.txt"
   ```
   结论要求：
   - `CPACK_PACKAGE_FILE_NAME` 或 `npu_op_package` 最终指向 `<op_snake>_opp_${SYSTEM_INFO}.run`
   - 顶层 `CMakeLists.txt` 不再生成 `custom_opp_${SYSTEM_INFO}.run`
   - 不改变安装 vendor 目录，仍落地到 `${ASCEND_HOME_PATH}/opp/vendors/customize/`

### Step 8: 设计自检（DoD 前闸）

按 `references/design_plan_contract.md` 的 DoD 前闸逐项勾验 `design_plan.md`。

任一未过 → 修订设计方案后重新自检。

## DoD 检查点

- [ ] `$OP_DIR/operator_definition.md` 存在
- [ ] `$OP_DIR/design_plan.md` 存在且设计自检全通过
- [ ] `$OP_DIR/test-cases.md` 存在且覆盖 dtype 集合、shape 集合、边界值、精度阈值
- [ ] `$OP_DIR/<OpName>.json` 存在
- [ ] `$OP_DIR/<OpName>/` 空工程已创建（op_host / op_kernel 目录存在但 .cpp/.h 已清空）
- [ ] `$OP_DIR/<OpName>/CMakeLists.txt` 已配置独立 `.run` 包名：`<op_snake>_opp_${SYSTEM_INFO}.run`，例如 Add → `add_opp_ubuntu_aarch64.run`
