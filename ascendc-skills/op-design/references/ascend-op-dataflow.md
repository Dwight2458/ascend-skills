---
name: ascend-op-dataflow
description: 当用户提供算子数学公式 markdown（或等价张量公式描述）时，生成“数学公式到 AscendC API 的映射”和“Kernel 执行流程”两节内容。
---

# Ascend 算子数据流

## 目录

- 概述
- 编程范式增强
- 适用范围检查
- 需要提取的输入信息
- 生成流程
- 与主 Skill 对齐的交付格式
- MIX 路径同步决策
- 芯片与架构假设
- 核间同步判定
- 常见错误与修复动作
- 校验清单
- 输出目标

## 概述

当用户提供算子的数学公式并希望转换为以下两部分时，使用本技能：

- `数学公式到 AscendC API 的映射`
- `Kernel 执行流程`（描述算子在硬件侧的真实数据流与执行路径）

本技能面向 Ascend 算子：将数学公式映射为“硬件感知”的数据流与 AscendC API 调用。首要任务是识别算子的真实执行路径：可能是 `Vector` 侧、`Cube` 侧，或混合路径。

## 编程范式增强

当用户关注“公式到 API 映射”和“Kernel 执行过程”时，默认采用以下表达框架：

1. Scalar 负责地址计算、循环控制与指令发射。
2. 指令进入对应队列：`MTE Queue`（搬运）、`Vector Queue`、`Cube Queue`。
3. 同队列顺序执行，不同队列可并行执行。
4. 阶段依赖通过事件同步表达：`set/wait`。

建议在文档中显式写出三类队列内容：
- 搬入单元指令队列（典型 `MTE2`，如 `GM -> UB`）
- 计算单元指令队列（`Vector` 或 `Cube`）
- 搬出单元指令队列（典型 `MTE3`，如 `UB -> GM`）

并显式写出两类同步语义：
- 写后读：`EnQue(set) -> DeQue(wait)`
- 读后写：`FreeTensor(set) -> AllocTensor(wait)`

## 适用范围检查

当算子公式可分解为可识别的 Ascend 执行原语与数据搬运阶段时，使用本技能。

执行路径可能是：

$$
\mathrm{GM} \rightarrow \mathrm{UB} \rightarrow \mathrm{Vector} \rightarrow \mathrm{UB} \rightarrow \mathrm{GM}
$$

或：

$$
\mathrm{GM} \rightarrow \mathrm{L1} \rightarrow \mathrm{L0A/L0B} \rightarrow \mathrm{Cube} \rightarrow \mathrm{L0C} \rightarrow \mathrm{GM}
$$

也可能是依据芯片架构与数学语义推导出的其他混合路径。

常见场景包括：

- `DataCopy`
- `Broadcast`
- 向量逐元素算子，如 `Add`、`Mul`、`Sub`、`Div`
- 简单的 layout 驱动 gather/scatter
- 基于拷贝的 concat
- Cube 侧矩阵计算或格式变换驱动的阶段
- `SetFlag` / `WaitFlag` 在 `MTE2`、`Vector`、`MTE3` 之间的同步

以上列表并不穷尽。出现新数学原语时，不要直接判定超出范围。先检查本地 CANN / AscendC API 仓库是否已有匹配 API，以及该 API 属于哪类执行资源。

若公式存在以下问题，则停止并说明本技能不适用：

- 语义过于不完整，无法确定张量对齐或执行顺序
- 需要重型算法级 lowering，超出“公式到数据流映射”工作流
- kernel 设计依赖公式文档中缺失且本地 Ascend 资源也无法补齐的信息

## 需要提取的输入信息

在开始写作前，先从用户文档提取：

1. 所有输入/输出张量及 shape
2. 公式中出现的所有中间张量
3. 每个张量使用的索引空间
4. 按真实执行顺序排列的操作链
5. 哪些中间量必须落地，哪些应留在 `UB`
6. 每个原语可能使用的执行资源：`Vector`、`Cube` 或混合路径

重点关注索引空间不一致问题。常见模式：

- 源张量按输入原始空间索引
- 辅助张量按输出派生空间或中间空间索引

除非公式明确说明，否则不要假设两个张量在最高维上天然对齐。

## 生成流程

### Step 1：对每个公式原语做分类

将数学公式拆解为原语步骤，例如：

- 从 `GM` 读取 tile
- 经 `L1` 读取 tile
- broadcast
- 逐元素计算
- 矩阵 / cube 计算
- 写回 tile 到 `GM`
- 追加尾块

对每个原语记录：

- 源张量
- 目标张量
- 数据流方向
- 索引空间
- 可能的执行资源

在映射 API 前，先确认目标芯片并读取其规格。

如果用户请求中未明确芯片，需先在本地补齐后再定稿数据流：

- 从本地环境或用户给定目标识别芯片型号
- 读取对应的 platform config `.ini`
- 基于芯片规格判断该算子应描述为 `Vector`、`Cube` 或混合路径

若芯片属于本地技能已覆盖的 Ascend 家族，先使用对应技能与本地 platform config 确认规格，再进行后续映射。

完成分类后，优先尝试将每个原语直接映射到已有 AscendC API，而非先做低层拆分。

优先使用官方 CANN / AscendC 文档与头文件：

- 若环境提供官方 API 文档仓库，先搜索其 API 文档
- 再搜索公开头文件
- 仅当文档与头文件不足以确认语义时，再用测试/示例补充调用模式证据
- 若无独立文档仓库，则从 `ASCEND_TOOLKIT_HOME` / `ASCEND_HOME_PATH` 等环境变量定位本地 CANN/AscendC 安装
- 然后优先搜索该安装下的文档与 include 目录
- 仅在需要额外确认时，再参考本地测试、示例或其他材料

推荐搜索模式：

```text
1. 定位本地 AscendC 文档与头文件
2. 按操作名在 API 文档中检索
3. 按 API 符号在公开头文件中检索
4. 若文档和头文件不足，再参考测试/示例确认语义与调用方式
5. 判断匹配 API 属于 Vector 路径、Cube 路径或混合路径
6. 仅当不存在合适 API 时，才将原语拆解成更细的硬件侧 API
```

当出现新原语时，示例处理方式：

- 若公式包含 gather 风格访问，搜索 `Gather`
- 若公式包含 compare-select 或 mask 语义，搜索本地 AscendC 对应向量 API
- 若公式包含 reshape 类布局变换，先判断是否仅地址/视图变化，还是必须真实拷贝
- 若公式包含矩阵累加语义，搜索匹配的 Cube 侧 API 与内存路径
- 若目标芯片变化，在定稿数据流前重新核对平台规格

不要把映射硬编码为 `Add` / `Mul` / `Broadcast`。只要本地仓库显示存在更直接且语义匹配的 AscendC API，就优先使用。

### Step 2：构建 API 映射章节

将 API 映射章节写成表格，列至少包含：

- `数学步骤`
- `数据流`
- `AscendC API`
- `说明`

当算子存在多执行单元协同时，必须增加两列：

- `执行队列`
- `同步点`

`执行队列` 要求明确到至少以下粒度之一：
- `MTE2`（搬入）
- `Vector Queue`
- `Cube Queue`
- `MTE3`（搬出）

`同步点` 要求明确 `set/wait` 关系或等价边界：
- `EnQue(set) -> DeQue(wait)`
- `FreeTensor(set) -> AllocTensor(wait)`
- `WaitIterateAll`（异步 Matmul 的消费前等待）

默认映射如下：

- `GM -> UB` 读取：`AscendC::DataCopy(dstUb, srcGm, ...)`
- `UB -> GM` 写回：`AscendC::DataCopy(dstGm, srcUb, ...)`
- 同步：`AscendC::SetFlag<...>(...)` 与 `AscendC::WaitFlag<...>(...)`

以上是默认项，不是排他列表。若本地仓库显示存在更直接 API，应优先使用直接 API，不要强行拆分。

对于 concat 类公式，先判断语义是：

- 真正的算子 concat
- 还是“直接拷贝追加到输出张量”

如果是拷贝追加，应映射为 `DataCopy`，不要映射为 `AscendC::Concat`。

### Step 3：构建 Kernel 执行流程章节

Kernel 执行流程必须写成伪代码风格执行流，不写成可编译代码。

规则：

- 使用 `for ... in ...` 结构
- 注释行先描述行为
- 下一行给出对应 AscendC API 调用
- 注释中显式写出数据流方向，例如：
  - `# 加载 X tile, GM -> UB`
  - `# 广播 mulData, UB -> Vector -> UB`
  - `# 加载 A/B tile, GM -> L1 -> L0A/L0B`
  - `# 执行矩阵计算, L0A/L0B -> Cube -> L0C`
  - `# 写出输出 tile, UB -> GM`
- 若涉及多执行单元协同，注释中额外标注“当前步骤所属队列”
- 若涉及阶段依赖，注释中额外标注“当前同步边类型”（写后读 / 读后写）

可行时，在 API 行中给出张量切片示意，例如：

```text
# 加载 X tile, GM -> UB
AscendC::DataCopy(xUb, xGm[mBase : mBase + rows, :, :])
```

若用户文档未给出循环次数、tiling 参数或 hard-event id，请保持抽象。优先保证“数据流正确”和“张量对齐正确”，不要编造实现细节。

对 `MIX` 路径，必须写清 `Cube -> Vector` 或 `Vector -> Cube` 的可见性边界：
- 若 `IterateAll<true>`：可直接进入后续消费
- 若 `IterateAll<false>`：必须先 `WaitIterateAll`

## Kernel 执行流程写作规范

风格如下：

```text
for outer_tile in outer_tiles:
    # 加载元数据, GM -> UB
    AscendC::DataCopy(...)

    for compute_tile in current_outer_tile:
        # 加载输入 tile, GM -> UB
        AscendC::DataCopy(...)

        # 变换 / 广播, UB -> Vector -> UB
        AscendC::Broadcast(...)

        # 等待输入就绪
        AscendC::SetFlag<...>(...)
        AscendC::WaitFlag<...>(...)

        # 逐元素计算, UB -> Vector -> UB
        AscendC::Mul(...)
        AscendC::Add(...)

        # 等待向量计算完成
        AscendC::SetFlag<...>(...)
        AscendC::WaitFlag<...>(...)

        # 写出输出 tile, UB -> GM
        AscendC::DataCopy(...)
```

禁止：

- 将伪代码写成可编译 kernel 代码
- 编造精确 tiling 常量
- 编造不存在的 API
- 除非文档明确需要，否则不要使用 `PipeBarrier` 作为阶段性全栅栏

## 与主 Skill 对齐的交付格式（第 4/5 节）

本参考文件可直接约束 `design_plan.md` 的第 4 节和第 5 节写法，避免多处重复维护。

### 第 4 节（数学公式到 AscendC API 的映射）强制模板

基础列：
- `数学步骤`
- `数据流`
- `AscendC API`
- `说明`

多执行单元协同（`MTE/Vector/Cube`）时追加列：
- `执行队列`
- `同步点`

表头模板：

```markdown
| 数学步骤 | 数据流 | AscendC API | 执行队列 | 同步点 | 说明 |
|---|---|---|---|---|---|
| ... | ... | ... | ... | ... | ... |
```

强制覆盖项：
1. 输入搬运（至少一条 `GM -> UB`）。
2. 核心计算（Vector/Cube/MIX 对应 API）。
3. 输出搬运（至少一条 `UB -> GM`，或说明由 Matmul 直接写 GM）。
4. 若存在 Matmul 异步路径，必须写出 `WaitIterateAll` 的消费前等待点。
5. 若存在队列/内存复用，必须写出 `EnQue/DeQue` 与 `Alloc/Free` 的同步语义。

### 第 5 节（Kernel 执行流程）强制模板

至少包含：
1. 外层分核循环（按 `blockIdx/coreNum`）。
2. 内层 tile 循环（含尾块）。
3. 每阶段“注释 + API 行”。
4. 每阶段数据流向。
5. 每阶段所属队列（`MTE2` / `Vector|Cube` / `MTE3`）。
6. 每个同步边的依赖类型（写后读 / 读后写）。
7. 是否需要跨核同步的结论。

## MIX 路径同步决策（Cube 与 Vector 交接）

当流程包含 `Cube -> Vector` 或 `Vector -> Cube` 时，必须明确“可见性边界”。

### 决策规则

1. 若 Matmul 使用 `IterateAll<true>`（同步模式）：
   - 该调用返回后可直接进入后续消费阶段。
   - 文档中应注明“同步 Matmul 边界已保证可见性”。

2. 若 Matmul 使用 `IterateAll<false>`（异步模式）：
   - 在首次消费结果前必须执行 `WaitIterateAll`。
   - 未写该等待点视为流程不完整。

3. `PipeBarrier<PIPE_V>` 仅约束 Vector 管线，不等价于 Cube 与 Vector 之间的交接同步。

### 可直接复用的描述模板

- `MM1 采用 IterateAll<true>，返回后结果可被 Vector 阶段直接读取。`
- `MM1 采用 IterateAll<false>，在 Vector 读取前执行 WaitIterateAll，保证 Cube 结果可见。`

## 芯片与架构假设

不要硬编码为某个固定芯片。必须先识别真实目标芯片，再查询本地规格与 API 环境。

当芯片已知时：

- 读取对应 platform config `.ini`
- 识别相关执行资源与存储层级
- 基于算子语义与芯片规格推导数据流，不要套固定模板

`Vector` 数据流只是常见情况之一，不是唯一情况。

API 名称与风格应以本地环境为准：

- 本地 CANN 安装下的 platform config（通常位于 `ASCEND_TOOLKIT_HOME` 或 `ASCEND_HOME_PATH`）
- 若环境提供官方 API 文档仓库，优先使用其 AscendC API 文档与公开头文件
- 否则使用本地已安装 AscendC 文档与头文件
- 测试与示例仅作补充，不应作为主要依据

## 核间同步判定（CrossCore / ffts_cross_core_sync）

默认策略：先判定是否真的存在跨核依赖，再决定是否加入跨核同步。

必须加跨核同步的典型场景：
1. core A 写共享 workspace，core B 读该数据。
2. 多核共同归并同一输出区域（如 split-K 后归并）。
3. 算法存在“全核到齐再进入下一阶段”的栅栏语义。

通常不应加跨核同步的场景：
1. 每核处理独占任务区间（输入/中间/输出互不重叠）。
2. 依赖仅发生在单核流水内部，可由队列与事件解决。

可直接写入文档的判定结论模板：
- `本算子每核 workspace 与输出区独占，无 core 间生产-消费依赖，因此无需 ffts_cross_core_sync。`
- `本算子存在跨核共享中间结果消费，需在生产-消费边界加入 ffts_cross_core_sync（或等价 CrossCore 同步原语）。`

### 快速判定流程（建议直接写入设计文档）

```text
Q1: 是否存在“core A 写、core B 读”？
  - 否 -> 进入 Q2
  - 是 -> 需要跨核同步（ffts_cross_core_sync 或等价原语）

Q2: 是否存在多核归并同一输出（split-K/reduce）？
  - 否 -> 一般不需要跨核同步
  - 是 -> 需要跨核同步 +（必要时）原子/归并策略
```

## 常见错误与修复动作（队列/同步）

1. 错误：只写 API 顺序，不写执行队列。
   修复：为每步补上 `MTE2/Vector/Cube/MTE3` 队列归属。

2. 错误：`EnQue/DeQue` 只当容器，不写 `set/wait`。
   修复：在映射表或流程中显式标注 `EnQue(set) -> DeQue(wait)`。

3. 错误：写了 `AllocTensor/FreeTensor`，但未表达读后写语义。
   修复：补充 `Free(set) -> Alloc(wait)` 的复用边。

4. 错误：MIX 流程使用异步 Matmul，却未写 `WaitIterateAll`。
   修复：在消费边界增加 `WaitIterateAll`，并在文档说明该同步点。

5. 错误：核独占场景误用跨核同步。
   修复：移除 `ffts_cross_core_sync`，保留核内队列/事件同步。

## 校验清单

定稿前请检查：

1. Kernel 执行流程中每个张量都能在输入输出描述或公式描述中找到
2. Kernel 执行流程中的每个 API 与映射表一致
3. 没有混用输入空间和输出空间索引
4. `mulData` / `addData` / 辅助张量使用了正确对齐空间
5. 除非语义确实匹配，否则不要把 `Concat` 映射到 `AscendC::Concat`
6. 最终流程与算子的真实数据搬运和选定执行资源一致
7. 目标芯片规格来自本地检查而非猜测
8. 非默认数学原语所选 API 必须有本地 AscendC 仓库依据，而非主观猜测
9. 已给出跨核同步判定结论：说明“为何需要或不需要 `ffts_cross_core_sync`”
10. `MIX` 路径已明确 `Cube/Vector` 交接边界（同步或等待）

## 输出目标

最终结果应呈现为正式的 NPU 数据流说明：

- API 映射章节是紧凑的映射表
- Kernel 执行流程章节是清晰的伪代码（注释 + API 行）
- 重点体现数据搬运、索引对齐与 API 语义
