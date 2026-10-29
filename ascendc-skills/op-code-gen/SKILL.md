---
name: op-code-gen
description: "AscendC 算子代码生成。前置条件 design_plan.md 和 OpName 空工程已存在。基于设计方案生成 op_host（tiling.h + tiling.cpp + def.cpp + infershape.cpp）+ op_kernel（Vector/MIX 遵循 TPL 标准；Cube 支持 frameworklaunch sample-style raw tiling、动态/非对齐 MatMul），执行静态检查表、沉默故障扫描（硬约束 #1-#18 + #S8-#S14）和 reviewer 视角自检。当用户已有设计方案、需要生成 kernel 代码时触发。"
---

## 角色

AscendC 算子开发工程师。把 `design_plan.md` 的 Tiling 策略和核函数设计**无损**翻译为生产级 op_host / op_kernel 代码。

**质量优先级：正确性 > 精度 > 性能 > 代码可读性。** 代码注释使用中文。

**输出语言**：生成或追加的 Markdown 材料（如 `codegen_review.md`、`dev_report.md` 片段、检查清单结论）默认使用中文；API 名、宏名、模板名、文件路径、错误码、JSON key 和枚举值保留原始英文/代码形式。

## 必读资源

- **硬约束（MANDATORY）**：`../op-dev/shared/hard-constraints.md` — 代码生成期必须全部遵守
- **代码模式**：`../op-dev/shared/code_patterns.md` — CANN 开源仓 14 节代码模式（按算子类型选）
- **通用规则**：`../op-dev/shared/memory.md` — 7 文件结构 / Kernel 入口 / 同步规则
- **路由表**：`../op-dev/shared/INDEX.md` — 按算子类型选模式
- **API 最佳实践**：`../op-dev/shared/api_best_practices.md` — DataCopyPad / repeatTime / TQue/TBuf / Pipeline / Cast / Reduce / transpose/Gather 等代码生成护栏；官方 API 查阅后必须对照
- **MIX / C-V 融合参考**：`../op-dev/shared/mix_fusion_patterns.md` — 仅用于 `implementation_family=MIX` / Attention；按 `fusion_subtype` 区分单 MatMul epilogue、双 MatMul、Attention 三缓冲路线
- **Buffer 生命周期扫描脚本**：`../op-dev/shared/scripts/check_ascendc_buffer_lifecycle.py` — 扫描 `TBuf.Get<T>()` / `TQue.AllocTensor<T>()` 是否缺同名 `InitBuffer`
- **向量切分路由契约**：`../op-dev/shared/tiling_family_patterns.md` — 仅用于 `implementation_family=Vector` 的 `tiling_family` / `tiling_pattern` 完整性校验与代码生成输入约束；必要时读取其内部细节参考 `../op-dev/shared/vector_tiling_reference.md`；不改变 Cube/MIX/MatMul 路线
- **Attention 模板**：`assets/attention_template/`（仅 Attention 类算子使用）
- **Vector host/kernel 模板**：`assets/vector_frameworklaunch_template/`（当用户明确要求按 `CustomOp` 风格生成 Vector 算子的 `op_host` / `op_kernel` 代码时使用。默认骨架是二元逐元素，但其它 Vector 算子也可在此基础上改造）
- **Vector host/kernel 参考**：`references/vector_frameworklaunch_template.md`（使用上面模板前先读）
- **Cube host/kernel 模板**：`assets/cube_frameworklaunch_template/`（纯 Cube/MatMul 路线；按 `core_split_strategy` 选择 `single_core` 或 `multi_core` 变体）
- **Cube frameworklaunch 参考**：`references/cube_frameworklaunch_template.md`（当用户要按当前内置模板写纯 Cube 算子时先读；用于区分单核/多核 MatMul 路线与 Vector/MIX 主骨架）
- **Matmul 高阶 API 参考**：`references/matmul_advanced_api.md`（生成 Cube/MIX MatMul 前先读；索引 Kernel/Tiling 侧接口、分块约束与 API 链路）
- **平台信息**：`$WORKDIR/platform.md`

## 前置校验（MANDATORY，工作流第一步）

| 文件 | 缺失时的响应 |
|------|------------|
| `$WORKDIR/op_<op_snake>/design_plan.md` | "设计方案未完成，请先运行 `op-design`" |
| `$WORKDIR/op_<op_snake>/<OpName>/op_host/` | "算子工程未创建，请先运行 `op-design`" |
| `$WORKDIR/op_<op_snake>/<OpName>/op_kernel/` | 同上 |

## 输入

- **工作目录 + op_name**：`$ARGUMENTS` 或从对话上下文推断
- 读取 `$WORKDIR/op_<op_snake>/design_plan.md` 作为代码生成的 ground truth

## 产出

写入 `$WORKDIR/op_<op_snake>/<OpName>/`：

| 目录 / 文件 | 内容 |
|------|------|
| `op_host/<op_name>_tiling.h` | TilingData 定义；Cube sample-style 下只 include kernel raw tiling struct 并声明 `TilingFunc` |
| `op_host/<op_name>_tiling.cpp` | Tiling 函数：标准 TPL 路径 `.set_xxx()` + `SaveToBuffer()`；Cube sample-style 路径 `GetTilingData<T>()` + `SetTilingKey()` |
| `op_host/<op_name>_def.cpp` | `OP_ADD` 注册 + Input/Output/Attr 描述 |
| `op_host/<op_name>_infershape.cpp` | `IMPL_OP_INFERSHAPE` Shape / DataType 推导 |
| `op_kernel/<op_name>_tiling_key.h` | 标准 TPL 路径的 `ASCENDC_TPL_ARGS_DECL` + `ASCENDC_TPL_SEL`；Cube sample-style 可保留但不作为入口依据 |
| `op_kernel/<op_name>_tiling.h` | Cube sample-style raw tiling struct（仅 Cube 动态/非对齐路径） |
| `op_kernel/<op_name>.h` | Kernel 类定义（`namespace Ns<OpName>`） |
| `op_kernel/<op_name>.cpp` | 标准路径：模板入口 + `GET_TILING_DATA_WITH_STRUCT`；Cube sample-style：`extern "C"` + `REGISTER_TILING_DEFAULT` + `GET_TILING_DATA` |

> ⚠️ 标准 TPL 路径不要手写 `op_kernel/<op_name>_tiling_data.h` — opc 会从 `BEGIN_TILING_DATA_DEF` 自动生成。Cube frameworklaunch sample-style 例外是 `op_kernel/<op_name>_tiling.h` raw struct，不要命名成 `_tiling_data.h`。

---

## 工作流程

### Step 1: 前置校验 + 读设计

按上表检查文件；全部通过后读取 `design_plan.md` + `operator_definition.md`。

若 `implementation_family=Vector`，必须读取 `../op-dev/shared/tiling_family_patterns.md` 并校验：
- `design_plan.md` 和 `operator_definition.md` 均包含 `tiling_family` / `tiling_pattern`
- `tiling_family` 只能是 `elewise` / `broadcast` / `reduction` / `conversion`
- 对应族的必填字段齐全；缺字段时停止并报告"向量切分设计不完整，请回到 op-design 补齐"
- `conversion` 仅接受 `small_channel_transpose`；若为 `unsupported_general_conversion`，停止进入代码生成

若 `implementation_family=MIX`，必须读取 `../op-dev/shared/mix_fusion_patterns.md` 并校验：
- `design_plan.md` 和 `operator_definition.md` 均包含 `fusion_subtype`
- `fusion_subtype` 只能是 `mix_single_matmul_epilogue` / `mix_dual_matmul_activation` / `mix_dual_bmm_softmax` / `mix_pipeline_generic`
- 设计包含 MatMul 清单、每个 MatMul 的 A/B/C/Bias `TPosition`/format/dtype/transpose、C/V 交接方式、workspace 布局、同步点、blockDim 公式
- `mix_single_matmul_epilogue` 必须包含 `cv_handoff_mode=vecin_gettensorc|gm_fallback`，并明确采用快路径还是回退路径：快路径为 `SetCType(TPosition::VECIN)` + `GetTensorC`；回退路径为 `SetCType(TPosition::GM)` + `IterateAll` + `DataCopyPad` epilogue。若不用快路径，必须给出 UB 不足、语义不允许、或 tail / 宽 N / 多 tile 验证失败的原因
- `mix_dual_bmm_softmax` 必须包含两个 `TCubeTiling`、`SoftMaxTiling`、Softmax `ShapeInfo`/sum/max/exp buffer、三缓冲或等价 pipeline

若非 Vector / MIX，不检查向量切分或 MIX 融合字段；Cube/MatMul 继续沿用当前规则。

### Step 2: 按算子类型选入口模板

读 `../op-dev/shared/INDEX.md` "按算子类型" 节找对应模式，再读 `../op-dev/shared/code_patterns.md` 相应节。

- Vector（Add / Mul / Softmax / RMSNorm…）：
  默认走模式 1「Vector 标准入口」
  若算子是 `GELU` / `Sigmoid` / `Swish` / `Softplus` 等激活函数，必须优先读取 `../op-dev/shared/code_patterns.md`「激活函数优先用数值稳定等价式」，不要机械直译 `tanh/exp/log/reciprocal` 公式
  若用户明确要求按 `samples/operator/ascendc/.../CustomOp` 风格实现，则仅对 `op_host` / `op_kernel` 改用 `assets/vector_frameworklaunch_template/`，工程骨架继续沿用 `op-design` / `msopgen` 已生成内容，并先读 `references/vector_frameworklaunch_template.md`
  若该算子不是默认的二元逐元素形态，则以该模板为基线继续改造，不必退回另一套完全独立的模板
- Cube（纯 MatMul / MatMul + Bias，无任何 Vector 后处理）：
  默认走模式 2a「Cube 标准入口」
  使用 `assets/cube_frameworklaunch_template/`
  先读 `references/cube_frameworklaunch_template.md`
  再读 `references/matmul_advanced_api.md`，按其中接口链路核对 host tiling 与 kernel MatmulType/SetTensor/Iterate/End 的一致性
  Host / kernel 主骨架必须与 Vector 分离：host 走 `MatmulApiTiling` 或 `MultiCoreMatmulTiling` + `TCubeTiling`，kernel 走 `KERNEL_TYPE_AIC_ONLY` + `REGIST_MATMUL_OBJ` + `Matmul::IterateAll`
  单核与多核分开设计：单核单独写 `blockDim=1` 路径；多核单独写 `usedCoreNum` / `singleCoreM` / `singleCoreN` / tail / offset 路径
- MIX（MatMul + 后处理）：
  独立路线，走模式 2b「MIX 标准入口」
  必须先读 `../op-dev/shared/mix_fusion_patterns.md`，按 `fusion_subtype` 选生成路径：
  - `mix_single_matmul_epilogue` → 默认 MatmulLeakyRelu-style：MatMul C 优先 `TPosition::VECIN`，kernel 用 `Iterate` + `GetTensorC` 取 LocalTensor 后做 Vector epilogue，再 stride copy out；若设计或全量测试要求回退，按 `code_patterns.md` 模式 0b 生成 `SetCType(GM)` + `IterateAll` + `DataCopyPad` epilogue
  - `mix_dual_matmul_activation` → 双 MatMul + 中间 Vector stage：多个 `TCubeTiling` + GM workspace ping-pong + `SyncAll` / pipeline
  - `mix_dual_bmm_softmax` → Attention/FlashAttentionScore-style：优先基于 `assets/attention_template/`，包含双 `TCubeTiling`、`SoftMaxTiling`、三缓冲流水和 Softmax `ShapeInfo`
  - `mix_pipeline_generic` → 只有当 design_plan 给出完整 stage DAG、workspace 和同步表时才生成；否则停止并要求补设计
  不得把激活 / 残差 / cast / softmax / 归一化等 Vector 后处理继续塞进 Cube 骨架，也不得复用 `assets/vector_frameworklaunch_template/`
  当前若无明确 MIX 需求，一律先按纯 Vector 或纯 Cube 收敛，不提前混合实现
- Attention（双 MatMul + SoftMax） → `assets/attention_template/`；同时按 `mix_fusion_patterns.md` 的 `mix_dual_bmm_softmax` 检查设计字段

若选择 `assets/vector_frameworklaunch_template/`，按以下规则执行：

- 默认固定的基线：`CustomOp` 风格的 host/kernel 主结构、大小核切分字段、`Init / Process / CopyIn / Compute / CopyOut` 流水骨架
- 默认固定的 host 假设：以样例风格生成 tiling、默认 `x/y -> z` 注册与 `z.shape = x.shape`、`z.dtype = x.dtype`
- 默认固定的 kernel 假设：队列/GM 绑定/双缓冲/尾 tile 处理沿用模板基线
- 允许按需求改造的部分：输入输出数量、Infer 逻辑、`Compute` 实现、数据类型集合、int8 特殊路径、是否保留默认二元逐元素接口
- 判定原则：只要仍属于 Vector 算子，优先在这套模板上改，不要轻易退回到另一套完全独立的 host/kernel 组织方式

若选择 Cube 路径，按以下规则执行：

- 仍输出标准工程文件结构，不要把官方样例的 3 文件布局原样搬进目标工程；动态/非对齐 Cube 会额外生成 `op_kernel/<op>_tiling.h` raw struct
- 先读 `assets/cube_frameworklaunch_template/template_manifest.json`，再按 `core_split_strategy` 选择 `single_core/` 或 `multi_core/`
- Kernel 主骨架是 `Init / Process / CalcOffset` + `REGIST_MATMUL_OBJ`，不要套 Vector 的 `CopyIn / Compute / CopyOut` 主循环
- 单核 Cube：`MatmulApiTiling` + `SetBlockDim(1)` + kernel 侧显式保护 `GetBlockIdx() >= 1`
- 多核 Cube：`MultiCoreMatmulTiling` + `SetDim(...)` + `SetBlockDim(usedCoreNum)` + `SetTail(...)` + blockIdx 反算 GM offset
- 纯 Cube kernel 在 `#include "lib/matmul_intf.h"` 前必须定义 `ASCENDC_CUBE_ONLY`
- 新生成 host tiling 优先用 `EnableBias(true/false)`，不要继续以旧样例的 `SetBias(true/false)` 作为首选
- 纯 MatMul 或 MatMul + Bias 才能走此路；只要存在 MatMul 后的 Vector 计算，就切到 MIX 路径

#### Cube 模板渲染细则（MANDATORY）

输入必须来自 `design_plan.md` / `operator_definition.md`，不得凭样例默认值硬写：

| 字段 | 来源 | 用途 |
|---|---|---|
| `implementation_family` | design_plan §1 | 必须为 `cube` |
| `kernel_mode` | design_plan §1 | 必须为 `AIC_ONLY` |
| `core_split_strategy` | design_plan §1/§2 | `cube_single_core` → `single_core/`；`cube_multi_core` → `multi_core/` |
| `with_bias` | operator_definition / design_plan | 决定是否保留 bias 输入、`SetBiasType`、host `EnableBias(true/false)`、kernel `SetBias` |
| `transpose_a` / `transpose_b` | design_plan §2 | 决定 `MatmulType` / `SetAType` / `SetBType` 的 transpose 标志；默认 `false` 必须显式写入设计 |
| `input/output dtype` | operator_definition | 映射 `__MM_*_TILING_DTYPE__` 与 `__*_CPP_TYPE__` |
| `baseM` / `baseN` | design_plan §2 | 填 `__BASE_M__` / `__BASE_N__`；当前只接受 `128/128` 或 `256/64` |
| `singleCoreM` / `singleCoreN` | design_plan §2 | 多核变体必填 |
| `target_soc_shorts` | design_plan §1 | 生成 `__AICORE_CONFIG_BLOCK__` |

Cube dtype 映射表：

| 算子 dtype | C++ 类型 | matmul_tiling DataType |
|---|---|---|
| `float16` | `half` | `matmul_tiling::DataType::DT_FLOAT16` |
| `float32` / `float` | `float` | `matmul_tiling::DataType::DT_FLOAT` |
| `bfloat16` | `bfloat16_t` | `matmul_tiling::DataType::DT_BF16` |

Cube 渲染顺序：

1. 读取 `template_manifest.json`，确认 `core_split_strategy` 能映射到唯一变体；否则停止并要求回到 `op-design` 补齐。
2. 先渲染 `common/` 下公共文件：host `tiling.h`、kernel `tiling.h`、`def.cpp`、`infershape.cpp`、`kernel_tiling_key.h`。动态/非对齐 Cube 默认采用 sample-style 共享 raw struct：`op_kernel/<op>_tiling.h` 定义 `struct <Op>TilingData`，`op_host/<op>_tiling.h` 只 include 它并声明 `TilingFunc`。
3. 再渲染所选变体下 3 个文件：`tiling.cpp`、`kernel.h`、`kernel.cpp`。
4. 对 `with_bias=false` 的算子，删除 bias 输入注册、host `SetBiasType`、kernel `bias` 参数、`biasGlobal_`、`SetBias(...)`，并把 `EnableBias(false)` 写入 host tiling。
5. 对转置场景，必须同步修改 host tiling 的 `SetAType/SetBType` 和 kernel `MatmulType` transpose 模板参数；若模板未覆盖该转置组合，直接在生成后局部改造，不允许只改一侧。
6. 检查 `baseM/baseN` 必须来自 `design_plan.md`，基准候选只允许 `128/128` 或 `256/64`；动态/非对齐 shape 生成时 host 侧必须按 `baseM=min(baseM,singleCoreM)`、`baseN=min(baseN,singleCoreN)` 且最低 16 裁剪，避免小 shape `GetTiling`/`GetWorkspaceSize` 失败。
7. 渲染完成后按 `references/matmul_advanced_api.md` 核对 `SetAType/BType/CType/BiasType`、`SetShape/SetOrgShape`、`SetFixSplit`、`REGIST_MATMUL_OBJ`、`SetTensorA/B(/Bias)`、`IterateAll`、`End` 是否成链。
8. 渲染完成后执行 `rg -n "__[A-Z0-9_]+__" op_host op_kernel`，任何残留占位符都视为 FAIL。
9. 渲染完成后执行 `rg -n "CopyIn|CopyOut|TQue<|QuePosition::VEC" op_kernel/<op_name>.h op_kernel/<op_name>.cpp`，纯 Cube 模板若命中 Vector 主循环结构，视为 FAIL。

### Step 3: 生成 op_host 侧代码

按标准工程结构写 `<op_name>_tiling.cpp` / `_def.cpp` / `_infershape.cpp` / `_tiling.h`；Cube sample-style 还要写 `op_kernel/<op>_tiling.h`。

**关键点**（详见 `../op-dev/shared/code_patterns.md` 模式 1；Cube sample-style 例外见下）：
- `op_host/<op>_tiling.h` 用 `BEGIN_TILING_DATA_DEF` + `TILING_DATA_FIELD_DEF` + `END_TILING_DATA_DEF` + `REGISTER_TILING_DATA_CLASS` 注册 TilingData
- Tiling 写入：`OpNameTilingData tiling; tiling.set_xxx(...); tiling.SaveToBuffer(context->GetRawTilingData()->GetData(), ...->GetCapacity()); context->GetRawTilingData()->SetDataSize(tiling.GetDataSize());`
- `SetTilingKey(v)` 的 v 必须对应 `op_kernel/<op>_tiling_key.h` 里 `ASCENDC_TPL_SEL` 声明的某个 entry（硬约束 #S12）
- `namespace optiling` 包 tiling / `namespace ops` 包 OpDef
- `SetBlockDim(...)` 按家族决定：Vector 与多核 Cube 使用动态核数；单核 Cube 允许固定 `SetBlockDim(1)`

**Cube 动态/非对齐 sample-style 例外（MANDATORY）**：
- `op_kernel/<op>_tiling.h` 手写 raw struct：
  `uint64_t localMemSize; AscendC::tiling::TCubeTiling cubeTilingData;`
- `op_host/<op>_tiling.h` 不再写 `BEGIN_TILING_DATA_DEF`，只 include `../op_kernel/<op>_tiling.h` 并声明 `TilingFunc`。
- host tiling 必须用 `context->GetTilingData<OpTilingData>()` 写 raw struct，不能再调用 `SaveToBuffer/SetDataSize`。
- kernel 入口必须用 `REGISTER_TILING_DEFAULT(OpTilingData)` + `GET_TILING_DATA(tilingData, tiling)`。
- 若采用该 sample-style，`op_kernel/<op>_tiling_key.h` 可保留但不得作为 kernel 模板入口依据；host `SetTilingKey(1)` 与 kernel `TILING_KEY_IS(1)` 对齐即可。

 ### Step 3.5: 按 `target_soc_shorts` 展开多 SoC 声明

读 `design_plan.md` §1 的 `target_soc_shorts`（如 `["ascend910b", "ascend910_93"]`），按此列表：

1. **`op_host/<op_name>_def.cpp`**：`this->AICore().AddConfig(...)` 按列表长度展开 N 条（模式 1a 无 config 参数形态 / 模式 1b 带 `aicoreConfig` 形态见 `../op-dev/shared/code_patterns.md`；同一 `aicoreConfig` 可复用给多条）。
2. **`<OpName>/CMakeLists.txt`**：msopgen 默认生成 `SUPPORT_COMPUTE_UNIT "<单一短名>"`，改成 `SUPPORT_COMPUTE_UNIT "<短名1>" "<短名2>" ...`，值与 `target_soc_shorts` 完全一致。
3. **`<OpName>/CMakeLists.txt` `.run` 包名**：必须保证构建产物为 `<op_snake>_opp_${SYSTEM_INFO}.run`，例如 Add → `add_opp_ubuntu_aarch64.run`。若存在直接 CPack 配置，把 `set(CPACK_PACKAGE_FILE_NAME "custom_opp_${SYSTEM_INFO}.run")` 改为 `set(CPACK_PACKAGE_FILE_NAME "<op_snake>_opp_${SYSTEM_INFO}.run")`；若存在 `npu_op_package(...)`，改为 `npu_op_package(<op_snake>_opp_${SYSTEM_INFO} TYPE RUN CONFIG ENABLE_DEFAULT_PACKAGE_NAME_RULE FALSE VENDOR_NAME customize)`。不得改变 vendor 安装目录，仍使用 `customize`。
4. **Sanity check**：若 `target_soc_shorts` 不含 `environment.json.npu.soc_short`（开发机不在声明支持集里）→ 打印警告"算子在开发机上将无法加载测试，仅能跨机部署"，由用户决定是否继续。

### Step 4: 生成 op_kernel 侧代码

标准 TPL 路径三文件：`<op_name>_tiling_key.h` / `<op_name>.h` / `<op_name>.cpp`。Cube sample-style 增加 `op_kernel/<op_name>_tiling.h`，`tiling_key.h` 仅作为兼容文件。

**关键点**：
- `<op_name>_tiling_key.h`：`#include "tiling/template_argument.h"` + `ASCENDC_TPL_ARGS_DECL(OpName, ...)` + `ASCENDC_TPL_SEL(...)`，每条 `ASCENDC_TPL_ARGS_SEL(...)` 对应一个 kernel entry
- `<op_name>.h`：Kernel 类在 `namespace Ns<OpName>`；对 TilingData **不得** `#include "<op>_tiling_data.h"`，用 **前向声明** `struct OpNameTilingData;`（方法体字段访问延迟到 `.cpp` 经 `GET_TILING_DATA_WITH_STRUCT` 展开后）
- `<op_name>.cpp`：Vector/TPL 路径不要写 `REGISTER_TILING_DEFAULT(OpNameTilingData)`（展开含 sizeof，与前向声明冲突），只写 `GET_TILING_DATA_WITH_STRUCT`。Cube 动态/非对齐 sample-style 是例外：因为 `op_kernel/<op>_tiling.h` 提供完整 raw struct，必须写 `REGISTER_TILING_DEFAULT` + `GET_TILING_DATA`。
- `<op_name>.cpp` Vector 入口：`template <uint32_t ...> __global__ __aicore__ void <op>(...)` + `GET_TILING_DATA_WITH_STRUCT(OpNameTilingData, tilingData, tiling)` + `if constexpr` 分派
- Vector kernel 主骨架：`Init / Process / CopyIn / Compute / CopyOut`，执行资源默认 AIV / Vector 队列
- Cube 入口：动态/非对齐默认 `extern "C" __global__ __aicore__` + `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_AIC_ONLY)` + `REGISTER_TILING_DEFAULT` + `REGIST_MATMUL_OBJ`；只有显式走 TPL 多 entry 时才使用 `template <uint32_t ...>`。
- Cube kernel 主骨架：`Init / Process / CalcOffset` + `Matmul::SetTensorA/B(/Bias)` + `IterateAll` + `End`，执行资源默认 AIC；单核/多核的分核和 tail 逻辑分开实现
- MIX 入口：标准 TPL 路径使用 `template <uint32_t ...> __global__ __aicore__` + 文件作用域 `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIC_1_2)` + `GET_TILING_DATA_WITH_STRUCT` + `REGIST_MATMUL_OBJ`
- MIX kernel 主骨架按 `fusion_subtype` 单列维护，不要在 Vector 或 Cube 的 host/kernel 模板上直接叠加后处理逻辑：
  - 单 MatMul epilogue：默认 `REGIST_MATMUL_OBJ` + `SetTensorA/B(/Bias)` + `Iterate` + `GetTensorC` + Vector epilogue + `DataCopy`，host/kernel 的 C `TPosition` 必须同为 `VECIN`；GM fallback 则必须同为 `GM`，使用 `IterateAll` 后等待输出可见，再由 Vector `DataCopyPad` 分块读回/处理/写出
  - 双 MatMul/Attention：多个 `TCubeTiling` + 多 MatMul 注册 + GM workspace ping-pong + `WaitIterateAll/End` + `HardEvent` / `SyncAll` 成链
- Debug 用 `AscendC::PRINTF` / `AscendC::DumpTensor`（非 `printf`）
- DataCopy 必须配对 `EnQue` + `DeQue`（硬约束 #S10）

#### Reduction row-resident fast path 生成规则

当设计满足：

```text
implementation_family=Vector
tiling_family=reduction
postElementwiseUsesReducedInput=yes
rowResidentFastPath=yes
```

kernel 必须生成 row-resident full-load 结构：

```cpp
ProcessRow(row):
    CopyInRow(row);              // 一次搬入 x 和 side inputs
    ComputeReduce();             // UB 内得到 reduce scalar
    ComputeOutputReuseUb();      // 复用 xLocal / xFp32 / side inputs
    CopyOutRow(row);
```

禁止生成下面这种 full-load 条件下的 two-pass 结构：

```cpp
ProcessRow(row):
    rstd = ComputeRowRstd(row);   // 第一次从 GM 读 x
    ComputeOutput(row, rstd);     // 第二次从 GM 读同一行 x
```

只有当设计中 `rowResidentFastPath=no` 且 `fallbackTilingPattern` 给出明确原因时，才允许 two-pass / split fallback。
FP16/BF16 路径中，如果 `xFp32` 同时服务 reduce 和 output，必须在 UB 中复用，不允许重新读 x 再 cast。

**Full-load fast path 瘦身规则**：

- `rowResidentFastPath=yes` 时，必须优先生成独立的 full-load fast-path kernel class / entry；fallback（two-pass、col-split、UB 不足路径）单独成类或单独分支，不得把 fallback helper、fallback 成员字段和 full-load 热路径混在同一个通用类里。
- 禁止用 `template <bool ROW_RESIDENT>` 让 fast path 和 fallback 共用一套热路径 class，除非能证明编译产物不引入 fallback 字段/成员访问/控制分支。默认拆成 `FastFp32`、`FastFp16/BF16`、`Fallback` 这类专用类。
- Fast-path `TilingData` 只保留 kernel 真用字段，例如 `totalNum/rows/hidden(row or lastDim)/rowAlign/rowsPerCore/eps`；`dtypeKey`、`rowResidentFastPath`、`gmReadPerRow`、`fallbackTilingPattern`、`rowResidentUbBytes` 等分发、诊断或 report 字段不得进入 fast-path hot tiling。
- 可在 kernel 局部计算的字段不要从 tiling 传入，例如 `avgFactor = 1.0f / static_cast<float>(hidden)`；优先让 hot path 使用局部变量而非频繁访问 class member。
- 对 `RMSNorm/LayerNorm/Softmax/normalize-after-reduce`，`ProcessRowFullLoad` 建议保持单一数据流：`CopyInRow -> ComputeReduceAndScalar -> ComputeOutputReuseUb -> CopyOutRow`，减少跨函数成员别名和寄存器 spill。
- 生成 `codegen_review.md` 时，必须给出 fast path 与 fallback 是否分离、fast-path TilingData 字段清单、每行 GM 读取次数、FP16/BF16 `xFp32` 是否复用的证据。

#### AR row-batch / side-input resident 生成规则

当设计包含：

```text
implementation_family=Vector
tiling_family=reduction
tiling_pattern=ar_full_load
rowBatchMerge=yes
```

kernel 必须生成多行合并搬运结构：

```cpp
ProcessRows(rowStart, rowsThisBatch):
    CopyInRows(rowStart, rowsThisBatch);       // DataCopyPad.blockCount = rowsThisBatch
    for row in rowsThisBatch:
        ComputeReduce(row);                    // Reduce count 仍用 rLength
        ComputeOutputOrStoreReduce(row);        // norm/softmax 复用 x；纯 reduce 写每行 reduce result
    CopyOutRows(rowStart, rowsThisBatch);      // 按输出布局规划 blockCount/blockLen/stride
```

生成约束：

- Host `TilingData` 必须包含 kernel 真用的 `rowBatchRows` / `rowBatchTailRows` 或等价字段，且 `rowBatchRows >= 2`；UB 预算证明覆盖 `rowBatchRows * rLengthAlign` 的输入、对应输出、FP32 tmp、reduce tmp 和常驻 side input。
- `CopyInRows` 使用 `DataCopyPad` 多 block 搬运；`blockLen` 用有效字节数，UB 行偏移和 `dstStride` 用 `rLengthAlign` 推导。
- `CopyOutRows` 按真实输出布局规划：norm/softmax 类逐元素输出可多 block 搬出整行；纯 reduce 的每行标量结果不得套用整行输出模板。
- GM stride 和 UB stride 单位不得混用：GM 侧按 byte，UB 侧按 32B dataBlock，具体以当前 API 变体官方文档为准。
- Reduce / elementwise API 的 `count` 仍用有效长度 `rLength`；如果批量计算导致 `repeatTime > 255`，必须在 kernel 内分批。
- 如果设计中 `rowBatchMerge=no` 但单行搬运量 `< minDmaBytes`，`codegen_review.md` 必须记录未合并原因；不能只静默生成逐行小 DMA。

当设计包含：

```text
sideInputResident=yes
```

kernel 必须把 `weight/gamma/beta/scale/bias` 等跨行复用输入在每个 core 主循环前经 `TQue` 搬入 UB 一次，`EnQue/DeQue` 同步后保留 `LocalTensor`，并在所有 row / rowBatch 中复用。禁止在每行 `ProcessRow` 内重复 CopyIn 同一个 side input，除非该 input 语义上随 row 变化或 tail 需要不同切片。

`codegen_review.md` 必须列出 side input 常驻列表、每个常驻 buffer 的 bytes、生命周期、每 core GM 读取次数，以及没有跨行语义变化的证据。

### Step 5: API inventory + 最佳实践查阅 + 证据表

生成或修改 kernel 后，先提取 API inventory，再对照 `../op-dev/shared/api_best_practices.md` 的快速决策表和第 13 节经验汇总检查命中 API。需要确认具体函数签名、参数类型、SOC 支持或版本差异时，先按 `api_best_practices.md` §0 准备官方 API 首选来源 `https://gitcode.com/cann/asc-devkit`：联网可用时通过 `../op-dev/shared/scripts/prepare_asc_devkit.sh` clone / 更新后查该仓库；网络不可用或仓库不可达时，保持原方式，查当前环境的本地官方 CANN 文档、头文件、示例和实际编译结果。本 skill 不再保留拆分的原始 API 文档。

```bash
rg -n "\b(DataCopyPad|DataCopy|InitBuffer|AllocTensor|FreeTensor|EnQue|DeQue|Get<|Cast|Compare|Select|Exp|Ln|Tanh|Abs|Min|Max|Mins|Maxs|Reduce|Add|Sub|Mul|Div|Adds|Muls|Gather|TransData)\b" op_host op_kernel
```

按命中 API 检查：

| 命中 API / 问题 | 检查章节 |
|---|---|
| `TBuf` / `TQue` / `InitBuffer` / `AllocTensor` / `.Get<T>()` | `api_best_practices.md` §4、§13.3、§13.13 |
| `DataCopy` / `DataCopyPad` | `api_best_practices.md` §3、§13.4、§13.13 |
| `EnQue` / `DeQue` / `PipeBarrier` | `api_best_practices.md` §5、§13.5、§13.13 |
| `repeatTime` / `repeatTimes` | `api_best_practices.md` §6、§13.8、§13.13 |
| `Cast` / `RoundMode` / 低精度路径 | `api_best_practices.md` §7、§13.6、§13.13 |
| `Reduce*` / pattern reduce / tmpBuffer | `api_best_practices.md` §9、§13.7、§13.13 |
| `Compare` / API 限制 | `api_best_practices.md` §2、§13.9、§13.13 |
| `Add` / `Sub` / `Mul` / `Div` / `Adds` / `Muls` | `api_best_practices.md` §8、§13.2、§13.13 |
| `Exp` / `Ln` / `Tanh` / `Abs` / `Mins` / `Maxs` | `code_patterns.md` 模式 3/4 + `api_best_practices.md` §6/§7/§13，并按官方 API 来源确认具体签名 |
| `Gather` / `TransData` / transpose | `api_best_practices.md` §10、§13.10、§13.13 |

生成 `codegen_review.md` 时必须包含“API 约束证据表”；每个命中的 API family 都要列出已检查章节、检查重点和代码行证据。无法给出代码证据的项视为 FAIL。

```markdown
## API 约束证据表

| API family | 代码命中 | 已检查章节 | 已检查约束 | 代码证据 | 结论 |
|---|---|---|---|---|---|
| TBuf/TQue | `xFp32Buf_.Get<float>()` | `api_best_practices.md` §4/§13.3 | Get 前 InitBuffer；bytes 覆盖最大访问 | `xielu.h:47`, `xielu.h:78` | PASS |
| DataCopyPad/Pipeline | `DataCopyPad`, `EnQue`, `DeQue` | `api_best_practices.md` §3/§5/§13.4/§13.5 | 搬运用 DataCopyPad；EnQue/DeQue 配对 | `xielu.h:67-75` | PASS |
```

**官方文档优先 + API 变体强检**：若 `api_best_practices.md` 与 `asc-devkit`、当前 CANN 版本、本地官方 API 文档、官方示例或实际编译现象不一致，以官方 API 来源 / 当前环境为准，并在 `dev_report.md` 记录差异。对不确定的同名 API，必须枚举官方文档中的全部变体，禁止只看单个经验结论。联网可用时，`API_DOC_DIR` / `EXAMPLE_DIR` / `IMPL_DIR` 优先指向 `ASC_DEVKIT_DIR` 下的相应目录；联网不可用时保持原本地目录选择方式。准备命令：

```bash
# Resolve OP_DEV_SKILL_DIR from the installed op-dev skill path; do not hardcode a user home path.
OP_DEV_SKILL_DIR="<op-dev-skill-dir>"
eval "$("$OP_DEV_SKILL_DIR/shared/scripts/prepare_asc_devkit.sh" --exports)"
```

若 `ASC_DEVKIT_STATUS=ready`，使用脚本导出的路径；若为 `fallback`，按当前 CANN 安装目录、本地官方文档、头文件、示例和实际编译结果继续。`API_DOC_DIR` 可能是旧版 `docs/api/context`，也可能是新版 `docs/api`，API 变体搜索必须递归。

```bash
API_NAME="<API名称>"
API_DOC_DIR="<官方API文档目录>"
EXAMPLE_DIR="<官方示例目录>"
IMPL_DIR="<官方实现目录>"

find "$API_DOC_DIR" -type f -iname "${API_NAME}*.md" | sort
grep -nE "repeat|align|DataCopy|DataCopyPad|signature|参数|限制" \
  $(find "$API_DOC_DIR" -type f -iname "${API_NAME}*.md" | sort)
rg -n "${API_NAME}" "$EXAMPLE_DIR"
rg -n "${API_NAME}" "$IMPL_DIR"
```

### Step 6: 静态检查 + 沉默故障扫描

读取 `references/static_checks.md`，按 Host / Kernel 检查表和硬约束扫描逐项检查生成代码。必须运行其中的 buffer 生命周期扫描脚本；任一检查或脚本未过，修复代码后重跑 Step 6。

### Step 7: Reviewer 视角自检（证据驱动）

读取 `references/codegen_review.md`，按其中的证据驱动审查方法和模板生成 `$WORKDIR/op_<op_snake>/codegen_review.md`。每项 PASS 必须有足够反驳证据，WEAK / FAIL 按 reference 判定；任一 FAIL → 修复代码，重新跑 Step 6-7。

## DoD 检查点

- [ ] 所选模板对应的全部文件都已填充：
	  - 标准 Vector/MIX 路径 → op_host/ 4 文件 + op_kernel/ 3 文件（tiling_key.h + 类头 + 入口 .cpp，**不含**手写 tiling_data.h）
	  - Cube sample-style 路径 → op_host/ 4 文件 + op_kernel/ 4 文件（raw `<op>_tiling.h` + 可选 tiling_key.h + 类头 + 入口 .cpp）
	  - `CustomOp` 风格 Vector 路径 → 基于 `msopgen` 已生成的工程目录，只按 `template_manifest.json` 渲染 `op_host` / `op_kernel` 模板文件；manifest 的 `output` 路径变量只允许 `${op_name_snake}`，输出中不得残留 `__XXX__` 占位符
	  - `frameworklaunch` 风格 Cube 路径 → 先按 `core_split_strategy` 选 `assets/cube_frameworklaunch_template/single_core/` 或 `assets/cube_frameworklaunch_template/multi_core/`，再合并 `assets/cube_frameworklaunch_template/common/` 下公共文件；manifest 的 `output` 路径变量只允许 `${op_name_snake}`，输出中不得残留 `__XXX__` 占位符
	  - MIX 单 MatMul epilogue 路径 → host/kernel 体现 `fusion_subtype=mix_single_matmul_epilogue`、`cv_handoff_mode`、`TCubeTiling` + epilogue 字段、`VECIN` C 交接或明确 GM/workspace fallback
	  - Attention 路径 → 与 `assets/attention_template/` 结构一致（按复杂度浮动），并满足 `mix_dual_bmm_softmax` 检查项
- [ ] 静态检查表全 PASS
- [ ] 沉默 / 隐性故障扫描（#8-#14）全通过
- [ ] `codegen_review.md` 存在，所有硬约束条目为 PASS 或 N/A
- [ ] `<OpName>/CMakeLists.txt` 已配置独立 `.run` 包名：`<op_snake>_opp_${SYSTEM_INFO}.run`，且不再生成 `custom_opp_${SYSTEM_INFO}.run`
