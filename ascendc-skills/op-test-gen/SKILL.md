---
name: op-test-gen
description: AclNNInvocation 测试工程生成。前置条件 test-cases.md 和 OpName.json 已存在。基于测试策略生成算子专用文件（test_config.json 用例集、main.cpp C++ 调用代码、run_tests.py 的 reference_impl() numpy 参考实现），通用模板（CMakeLists.txt / run.sh / common.cpp）从 assets 复制。生成的测试工程运行后必须产出精度报告 comparison_report.json，并为后续 `msprof op` 采集准备可执行测试入口。当用户已有算子代码和测试策略、需要生成 AclNN 测试工程时触发。
---

## 角色

测试工程生成工程师。消费 `test-cases.md`（测试策略）和 `<OpName>.json`（算子签名），产出可独立运行的自定义算子 AclNN 测试工程。

**输出语言**：生成的测试说明、`test_config.json` 中面向人读的描述字段、错误说明和后续报告材料默认使用中文；代码、CLI 参数、JSON key、dtype、shape、case id、API 名保持原始英文/代码形式。

## 必读资源

- **测试矩阵公式**：`../op-dev/shared/test_matrix_example.md`（用例规模公式 + 三类算子示例）
- **向量切分分支覆盖契约**：`../op-dev/shared/tiling_family_patterns.md`（仅 `implementation_family=Vector` 时读取，用于生成族分支覆盖用例）
- **MIX / C-V 融合测试参考**：`../op-dev/shared/mix_fusion_patterns.md`（仅 `implementation_family=MIX` 时读取，用于覆盖 `fusion_subtype`、MatMul tail、C/V 交接、workspace 和 Softmax 分支）
- **模板**：`assets/aclnn_test_common/`（通用测试文件）
- **环境信息**：`$WORKDIR/environment.json`（获取SOC_VERSION/CANN_VERSION）

## 前置校验（MANDATORY，工作流第一步）

| 文件 | 缺失时的响应 |
|------|------------|
| `$WORKDIR/op_<op_snake>/test-cases.md` | "测试策略未生成，请先运行 `op-design`" |
| `$WORKDIR/op_<op_snake>/design_plan.md` | 同上 |
| `$WORKDIR/op_<op_snake>/<OpName>.json` | 同上 |
| `$WORKDIR/op_<op_snake>/<OpName>/op_kernel/` | "算子工程未创建，请先运行 `op-design` 和 `op-code-gen`" |

## 输入

- 读 `$WORKDIR/op_<op_snake>/test-cases.md`（dtype / shape / 边界 / 精度阈值 / 标杆）
- 读 `$WORKDIR/op_<op_snake>/design_plan.md`（implementation_family / tiling_family / tiling_pattern / 分支覆盖）
- 读 `$WORKDIR/op_<op_snake>/<OpName>.json`（op 签名 / 属性）

## 产出

生成 `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/` 完整工程。

> 官网算子基线判定、官方测试工程创建、性能对比统一由 `op-dev` Phase 6 负责；本 skill 不生成 `<OpName>_OfficialBaseline/`，避免同一职责出现两套流程。

**路径约定**：`assets/...` 指本 skill 内置模板；复制模板后，`run.sh`、`src/...`、`scripts/...` 均指生成后的 `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/` 工程内部路径，不是 skill 根目录下的文件。

## Python 依赖恢复规则

生成后工程内的 `scripts/run_tests.py` 依赖 numpy。生成出的 `run.sh` 必须优先查找本地已有可用环境，而不是只调用 PATH 中的 `python3`：
- 搜索顺序：`$PYTHON` → 当前 conda/venv → `conda env list` 中名为 `ascend-mind` 的环境 → 其它 conda env → 常见 conda 根目录（含 base 和 envs，优先 `envs/ascend-mind`）→ PATH 中的 `python3/python`
- 若用户要求 `conda activate ascend-mind`，生成脚本不依赖交互式 activate；只要本地存在该环境且其 `bin/python` 可 `import numpy`，就直接选中该解释器运行测试。
- 判断标准：执行 `python -c "import numpy"` 成功，才用于 AclNNInvocation 测试
- 如果用户环境里有可用 conda 但未激活，`run.sh` 应自动选中对应 `bin/python`
- 若所有本地解释器都不可用，报错必须列出已搜索本地 conda/现有 Python，并提示用户设置 `PYTHON="<python-with-numpy>"`
- 后续修改 `run.sh` 时不得删掉这段本地环境发现逻辑

---

## 工作流程

### Step 1: 前置校验（见上）

### Step 2: 复制模板 + 占位符替换

从 `assets/aclnn_test_common/` 整个复制到 `$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/`。

**无需修改**（以下均为生成后工程内部路径）：
- `run.sh`（无算子占位符，按 `scripts/test_config.json` 的 `aclnn_prefix` 调用测试可执行文件）
- `src/common.cpp`
- `inc/common.h`
- `input/.keep`、`output/.keep`

**需占位符替换**（Step 3 统一处理；以下均为生成后工程内部路径）：
- `src/CMakeLists.txt` — 所有 `{{PROJECT_NAME}}` 出现位置全部替换为 `aclnn<OpName>_test`（小写，例：Add → `aclnnadd_test`）
- `scripts/test_config_template.json` → 改名为 `scripts/test_config.json`，按真实 input/output/attr/case 全量展开，不能只保留模板中的单输入/单输出示例项
- `src/main_template.cpp` → 改名为 `src/main.cpp`，内容定制（含 `{{op_name_lower}}`、`{{OpName}}` 占位符）
- `scripts/run_tests.py` — 简单同 shape 算子只改 `reference_impl()`；多输入不同 shape、动态 MatMul、MIX 专项或特殊输入分布时，可同步改数据生成 / `build_cmd()`，但必须保持 `test_config.json` 驱动

**占位符清单**(`assets/aclnn_test_common/` 中所有 `{{...}}` 形式占位符):

| 占位符 | 含义 | 替换示例(以 `Add` 算子为例) | 出现位置 |
|---|---|---|---|
| `{{OpName}}` | PascalCase 算子名 | `Add` | `src/main_template.cpp` / `scripts/test_config_template.json`(`op_name` / `aclnn_prefix` 字段) |
| `{{op_name_lower}}` | snake_case 算子名 | `add` | `src/main_template.cpp`(变量命名 / 文件命名引用) |
| `{{PROJECT_NAME}}` | CMake 项目名(可执行文件名前缀) | `aclnnadd_test` | `src/CMakeLists.txt` 所有出现位置 |
| `{{input_name}}` | 输入张量 JSON 名称 | `x` | `scripts/test_config_template.json` 的输入示例项；生成时按真实输入列表展开 |
| `{{output_name}}` | 输出张量 JSON 名称 | `z` | `scripts/test_config_template.json` 的输出示例项；生成时按真实输出列表展开 |
| `{{input_param_name}}` / `{{output_param_name}}` | run_tests / C++ CLI 参数名 | `x` / `z` | `scripts/test_config_template.json` 的输入/输出示例项；生成时每个 input/output 单独填写 |

**约束**:同一算子的三个占位符必须**互相一致**(`{{PROJECT_NAME}} == "aclnn" + lower({{OpName}}) + "_test"`),否则 run_tests.py 找不到可执行文件。

### Step 3: 生成 3 个算子专用文件

#### 3.1 生成后工程的 `scripts/test_config.json`

基于 `assets/aclnn_test_common/scripts/test_config_template.json` + `<OpName>.json`，填写：
- `op_name` — PascalCase 算子名（`{{OpName}}` 占位符替换）
- `op_name` / `aclnn_prefix` 必须是 C/C++ 标识符（字母或下划线开头，只含字母、数字、下划线），不得残留 `{{...}}` 或包含连字符、空白、路径分隔符
- `aclnn_prefix` — `aclnn<OpName>`（`aclnn{{OpName}}` 占位符替换）。run_tests.py 据此构造可执行文件名：`aclnn_prefix.lower() + "_test"`（例：`aclnnadd_test`），**CMake 的 `{{PROJECT_NAME}}` 必须与此一致**
- `seed` — 可选全局随机种子；case 级 `seed` 优先级更高，用于复现失败输入
- `inputs` / `outputs`（从 <OpName>.json 的 input_desc / output_desc 转换）
  - `{{input_name}}` / `{{output_name}}` / `{{input_param_name}}` / `{{output_param_name}}` 只是模板示例占位；生成 `test_config.json` 时必须删除所有 `{{...}}` 残留，并按真实输入输出逐项展开。
  - `name` 是 JSON / 文件名 / golden key 使用的 tensor 名，`param_name` 是 C++ CLI flag 使用的参数名；未填 `param_name` 时默认用 `name`。所有 input/output 的最终 CLI 参数名必须全局唯一，并且以字母或下划线开头，只含字母、数字、下划线、连字符。
- shape 字段可以写成 `[2,3]` 或 `"2,3"`；每个维度必须是非负整数，`0` 维用于空 tensor，负维度、布尔值和无法解析的字符串必须视为配置错误
- dtype 必须是模板默认支持的存储 dtype：`float16`、`float32`、`hifloat32`、`bfloat16`、整数类型和 `bool`；`float8_e4m3` 只有补齐目标平台实际打包/解包逻辑后才能启用
- `attrs`（从 <OpName>.json 的 attr 转换）
  - `attrs[].name` 也会生成 C++ CLI flag，必须使用合法且全局唯一的 CLI 名称，不能与 input/output 的 `param_name` 或保留参数 `shape/dtype/case-id/output-dir/m/n/k/batch/head/seq/hidden` 冲突；list/tuple 属性会按逗号串传给 C++，bool 属性会传 `true/false`
- `cases`（从 test-cases.md 的 TEST_SHAPES × SUPPORTED_DTYPES × BOUNDARY_VALUES 笛卡尔展开）
- `performance_cases`（MANDATORY）：从 `cases` 中挑选用于 Phase 4 `msprof op` 的代表性 case id 列表，每个条目必须包含 `case_id`、`shape_class`、`reason`；不得另造 `cases` 中不存在的 case，不得重复同一个 `case_id`。

`run_tests.py` 默认支持以下 case 字段；生成 `test_config.json` 时优先使用这些结构，避免在 Python 里硬编码 shape：

| 字段 | 用途 |
|---|---|
| `shape` / `dtype` | 单输入或所有输入输出同 shape/dtype 的兼容格式 |
| `input_shapes` / `output_shapes` | dict，按 tensor 名指定不同 shape，例如 `{ "a": [M,K], "b": [K,N], "c": [M,N] }` |
| `input_dtypes` / `output_dtypes` | dict，按 tensor 名指定不同 dtype |
| `<tensor_name>_shape` / `<tensor_name>_dtype` | 单个 tensor 的简写覆盖项 |
| `m` / `n` / `k` / `batch` / `head` / `seq` / `hidden` | 自动追加到 C++ CLI，用于动态 MatMul / Attention 类入口 |
| `cli_args` | 额外 CLI 参数，dict 或 list；用于算子特有属性或 shape 参数；dict 中 `true` 会生成无值 flag |
| `seed` | 可选随机种子；未填时模板仍按 `case_id + tensor_name + dtype + shape` 稳定生成输入，保证同一 case 跨运行可复现 |

`case.attrs` 只能填写已在顶层 `attrs` 定义过的字段；`case.cli_args` 的 dict key 必须是新的合法 CLI 名称，不得覆盖自动生成的 input/output/attr 参数或保留参数。确需完全自定义命令行时才使用 list 形式，并在 `src/main.cpp` 中显式解析。

**规模要求**（读 test-cases.md "用例规模" 节）：≥ 30 case，覆盖：

- 5+ 种 Shape（Tiny→XLarge + 非对齐 + 非 2 的幂）
- 所有 TilingKey 分支各 ≥ 1 case
- SUPPORTED_DTYPES 全集
- FP16/BF16 含数值边界（验证硬约束 #S11）
- repeatTime 边界（验证硬约束 #S8）
- 含 Compare/ArgMax/ArgMin 时含 256B 非对齐（验证硬约束 #S9）

**性能代表 case 要求（MANDATORY）**：
- `performance_cases` 至少 5 个，除非总 case 少于 5；少于 5 时必须全部纳入。
- 必须优先覆盖这些 shape 类别：`tiny/small`、`medium`、`large`、`xlarge_or_largest`、`non_aligned_or_tail`。
- `shape_class` 可用别名会被归一：`tiny/small` 接受 `tiny/small|tiny|small`，`xlarge_or_largest` 接受 `xlarge|xl|largest|max|maximum`，`non_aligned_or_tail` 接受 `non_aligned|nonaligned|unaligned|tail`；其它拼写视为错误。
- 必须覆盖每条数据类型计算路径：例如 float32 直接计算、float16 FP32 中间计算、bfloat16 FP32 中间计算；如果 dtype 不适用，写明 N/A 原因。
- 必须覆盖当前 `design_plan.md` 激活的 `tiling_family` 及其适用子分支；其它族或不适用子分支必须在 N/A 原因中说明。示例：Vector `elewise` 覆盖对齐/非对齐/尾块，`broadcast` 覆盖 `OneDim`/多维/尾块，`reduction` 覆盖 `FullLoad`/`Split`；Cube 覆盖对齐/尾块/大 shape。
- 对 `reduction + postElementwiseUsesReducedInput=yes`，`performance_cases` 必须至少覆盖一个 `rowResidentFastPath=yes` 的 full-load 典型 shape；若存在 fallback，也要覆盖一个 `fallbackTilingPattern` 对应 shape。
- 对 `implementation_family=MIX`，`performance_cases` 必须覆盖当前 `fusion_subtype` 的主要路径：单 MatMul epilogue 覆盖 epilogue 标量/flag、MatMul aligned/tail、宽 N、多 tile、C tile 接近 UB 上限，并覆盖设计中的 `cv_handoff_mode`；双 MatMul/Attention 覆盖 s1/s2/d tail、workspace ping-pong、大 shape、Softmax 非对齐。
- `reason` 必须写中文，说明该 case 代表的性能风险或典型场景。
- Phase 4 只能从 `performance_cases` 中选择 msprof 采集目标；不得临时只选第一个可运行 case。

**向量切分分支覆盖**：
- 若 `design_plan.md` 中 `implementation_family=Vector`，必须读取 `../op-dev/shared/tiling_family_patterns.md`，并把 `test-cases.md` 的 `VECTOR_TILING_BRANCH_COVERAGE` 落到具体 cases。
- `elewise`：覆盖对齐、非对齐、尾块，以及每条数据类型计算路径。
- `broadcast`：覆盖当前算子适用的 `OneDim`、多维广播、非尾轴 `stride=0`、非对齐尾块；不适用子分支写 N/A 原因。
- `reduction`：覆盖当前算子适用的 `AR`、`ARA`、`FullLoad`、`Split`、全轴归约；若 `postElementwiseUsesReducedInput=yes`，补 `rowResidentFastPath` 与 fallback 覆盖；若带索引路径适用，补带索引用例；不适用子分支写 N/A 原因。
- `conversion`：小通道转置覆盖 `C <= 16`、`N` 尾块、`repeats` 接近 255；不适用子分支写 N/A 原因。
- 非 Vector 算子不套用上述规则，继续按现有 Cube/MIX/MatMul 测试策略生成。

**MIX / C-V 融合专项**：
- 若 `implementation_family=MIX`，必须读取 `../op-dev/shared/mix_fusion_patterns.md` 和 `design_plan.md` 中的 `fusion_subtype`。
- `mix_single_matmul_epilogue`：至少覆盖 aligned、M/N/K 非 16 对齐、小矩阵、宽 N（超过单次 Vector N tile 或不是 baseN 整倍）、M/N 多 tile、C tile 接近 UB 上限、bias 有/无（如适用）、epilogue 标量边界（如 `alpha=0/1/负值/默认值`，按算子语义筛选）。若 `cv_handoff_mode=gm_fallback`，必须有一个 case 专门验证 GM 输出后 `DataCopyPad` 分块读回/写出和 bias 只加一次。
- `mix_dual_matmul_activation`：覆盖两个 MatMul 的 M/N/K tail、中间激活正负/零值、workspace ping-pong 至少两轮、dtype cast 路径。
- `mix_dual_bmm_softmax`：覆盖 `s2` 非 64 对齐、`d` 非 16 对齐、`d <= 64` 与 `d > 64`、`s1` tail、`scale_value` 边界、head/group 组合、最大性能 case。
- `run_tests.py` 的 CPU golden 必须按 float32 中间精度实现 MatMul/Softmax/累积，再 cast 到输出 dtype；大矩阵性能 case 可用解析式或固定随机种子，不能跳过精度 golden。

**Cube MatMul 动态 / 非对齐专项**：
- 如果 `implementation_family=cube` 且接口是 `A[M,K] x B[K,N] -> C[M,N]`，`test_config.json` 必须支持每个 case 独立的 `a_shape/b_shape/c_shape` 或 `input_shapes/output_shapes`，不能把 shape 写成全局常量。
- `src/main.cpp` 必须从 CLI 接收 `--m --k --n` 或等价 shape 参数，并按 case 创建 ACL tensor；不得在 C++ 测试入口硬编码单一 shape。
- `run_tests.py` 生成 golden 时优先用解析式 pattern，避免大矩阵 CPU `np.matmul`。推荐 pattern：`ones`、`zeros_a`、`zeros_b`、`row_col_ramp`。
- 至少覆盖 7 类 shape：aligned、M/N/K 非 16 对齐、小矩阵、小矩阵 tail、极小 `1x1`、大 shape、大 shape tail。可直接使用这些回归样例：
  - `[1024,256] @ [256,640]`
  - `[1023,257] @ [257,639]`
  - `[64,64] @ [64,64]`
  - `[65,33] @ [33,17]`
  - `[1,1] @ [1,1]`
  - `[10240,256] @ [256,6400]`
  - `[8191,257] @ [257,2049]`

#### 3.2 `src/main.cpp`

基于 `assets/aclnn_test_common/src/main_template.cpp` 填写：

- 先把 `{{op_name_lower}}` 换成 snake_case 算子名（例：`add`），`{{OpName}}` 换成 PascalCase（例：`Add`）
- `OpParams` 结构（与 <OpName>.json 签名一致）
- `ParseArgs(argc, argv, params)` 从命令行读 case 参数；每个 input/output 都必须按 `test_config.json` 的 `param_name`（未填时用 `name`）解析 `--<param_name>`、`--<param_name>-shape`、`--<param_name>-dtype` 这类由 `run_tests.py` 生成的 flag，输出 tensor 至少解析 shape/dtype
- 所有算子自定义参数解析分支必须插在模板最终的 `unknown argument` 分支之前；不得删除未知参数失败逻辑，否则 `param_name` 拼错或漏解析会静默进入错误测试
- `main`：读入 → 设备内存 → aclTensor → 两阶段调用 → 写出 → 清理
- 读取输入 bin 时使用 `ReadBinFileExact(path, expected_bytes, data)`，不要直接用 `ReadBinFile()` 后继续拷贝；缺文件、短文件、字节数不匹配必须返回 `FAILED`，空 tensor 的 `expected_bytes=0` 仍允许通过
- 写 actual 输出时检查 `WriteBinFile(...)` 返回值，失败必须返回 `FAILED`，避免 Python 侧把缺失/半写输出误判成精度问题

单 case 执行，CLI 驱动；shape/dtype/case 粒度循环由 run_tests.py 驱动。

#### 3.3 生成后工程的 `scripts/run_tests.py` 的 `reference_impl()`

`assets/aclnn_test_common/scripts/run_tests.py` 已在 Step 2 复制过来；先按以下规则修改：

- 使用 test-cases.md 的 "算子标杆" 节描述的 CPU 参考实现
- 默认用 float32 中间计算，返回 dict（键为输出名称）；若算子语义明确要求数学参考值而不是复刻某个框架 kernel 的 fp32 舍入细节，可按下条例外处理
- 激活函数 golden 例外：对 `GELU approximate=tanh` / `Sigmoid` / `Swish` / `Softplus` 等含 `tanh` / `exp` / `log` 且有尾部饱和或近零输出的函数，默认用 float64 计算数学参考值，再由测试框架按输出 dtype 比较；不要把 NumPy float32 `tanh` / `exp` 的饱和舍入细节当作算子数学语义，除非用户明确要求复刻框架 fp32 kernel 行为
- 若代码实现阶段改写了公式（例如 `Tanh` 改成稳定 `Exp + Div` 形式），必须同步复核 `reference_impl()`、`test_config.json.performance_cases[].reason` 和报告文字，避免保留旧实现描述
- 精度阈值（CANN 社区标准，MERE/MARE ≤ threshold，从 test-cases.md 读）：FLOAT32 ≤ 2^-13 (≈1.22e-4) / FLOAT16 ≤ 2^-10 (≈9.77e-4) / BFLOAT16 ≤ 2^-7 (≈7.81e-3) / HiFLOAT32 ≤ 2^-11 / INT 精确匹配。模板内置 BF16 的 uint16 存取和 float32 比较转换；FLOAT8 E4M3 需要按目标 CANN/框架实际编码补充打包/解包逻辑后再启用。
- 多输入不同 shape / dtype 时，优先通过 `input_shapes/output_shapes/input_dtypes/output_dtypes` 驱动；不要在 `run_tests.py` 中写死某个 case。
- 默认输入生成是确定性的；需要特殊随机分布时，仍要从 `case.seed`、`case.cli_args` 或显式 case 字段派生，保证失败 case 可复现。
- 若算子需要特殊输入分布（如三角 mask、索引张量、互斥 flag、稀疏 pattern）或 C++ 入口需要特殊 CLI，允许修改 `run_tests.py` 的数据生成 / `build_cmd()`，但修改后仍必须从 `test_config.json` 读取参数，并保留现有 `comparison_report.json` 输出协议。
- 整数和 bool 输出必须按原始 dtype 精确比较，不得先转 float32 后比较；空 tensor case 若算子支持，也应正常生成报告而不是让 `np.max` 崩溃。

`run_tests.py` 只负责：
- 逐 case 生成输入数据
- 调用 C++ 可执行文件
- 对比精度并生成 `output/comparison_report.json`
- 为 `op-compile-debug` 性能采集提供同源命令生成入口：`python3 scripts/run_tests.py --prepare-case <case_id> --print-command --executable ./output/<exe> --output-dir ./output`

### Step 4: 测试工程自检

- [ ] `run.sh` 可执行（`chmod +x`）
- [ ] `run.sh` 保留本地 conda/现有 Python 自动发现逻辑，并用选中的 `$PYTHON_BIN` 执行 `scripts/run_tests.py`
- [ ] `scripts/test_config.json` 至少 30 case
- [ ] `scripts/test_config.json` 包含 `performance_cases`，且至少覆盖 tiny/small、medium、large、最大或 xlarge、非对齐/尾块、主要数据类型计算路径
- [ ] `scripts/run_tests.py` 的 `validate_config()` 能通过：inputs / outputs / cases / performance_cases 非空，case id 唯一，shape/dtype/seed 合法，performance_cases 指向真实 case；总 case 少于 5 时 performance_cases 覆盖全部 case
- [ ] 多输入不同 shape/dtype 的算子已使用 `input_shapes/output_shapes/input_dtypes/output_dtypes` 或等价字段，`run_tests.py` 不含某个 case 的硬编码 shape
- [ ] Vector 算子已覆盖 `tiling_family_patterns.md` 要求的族分支，或在 test_config/test-cases 中记录 N/A 原因
- [ ] MIX 算子已覆盖 `fusion_subtype` 对应专项；单 MatMul epilogue 已覆盖 `cv_handoff_mode` 对应路径，或在 test_config/test-cases 中记录 N/A 原因
- [ ] `src/main.cpp` 签名与 `<OpName>.json` 一致
- [ ] `scripts/run_tests.py` 的 `reference_impl()` 覆盖所有输出
- [ ] `scripts/run_tests.py --prepare-case <代表 case id> --print-command` 能为每个 `performance_cases` 条目生成可执行命令
- [ ] `src/CMakeLists.txt` 链接正确的 aclnn 符号

## DoD 检查点

- [ ] `<OpName>_AclNNInvocation/` 目录结构完整
- [ ] `run.sh` / `src/main.cpp` / `src/common.cpp` / `scripts/test_config.json` / `scripts/run_tests.py` 都存在
- [ ] `test_config.json` 用例数 ≥ 30
- [ ] 自检项全通过
- [ ] 未生成 `<OpName>_OfficialBaseline/`；官方基线留给 `op-dev` Phase 6
