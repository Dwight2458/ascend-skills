# AscendC API 最佳实践

> 适用：`op-design`、`op-code-gen`、`op-compile-debug`、`op-perf` 在选择、生成、修复或优化 AscendC API 用法时读取。
>
> 本文是公共 API 使用规则入口，不替代官方 API 文档。遇到签名、参数类型、SOC 支持或行为差异时，必须按 `op-code-gen` 的“API 查阅（官方文档优先 + API 变体强检）”规则，先查官方 API 文档、示例和实现，再用本文做一致性校验。

## 0. 官方 API 来源与联网策略

官方 API 首选来源为 `https://gitcode.com/cann/asc-devkit`。需要查 API 签名、参数限制、SOC 支持、示例或实现时，先尝试准备该仓库；网络不可用或仓库不可达时，不中断流程，保持原方式使用当前 CANN 安装目录中的本地官方文档、头文件和示例。

参考 CANNBot `ops-direct-invoke/init.sh` 的做法：安装 / 初始化阶段准备 `asc-devkit`，让后续 skill 使用稳定路径查 `docs/api/context/`（旧目录）或 `docs/api/`（新版多级目录）和 `examples/`。本 skill 不做交互式安装，统一通过准备脚本输出可复用路径。

```bash
# Resolve OP_DEV_SKILL_DIR from the installed op-dev skill path; do not hardcode a user home path.
OP_DEV_SKILL_DIR="<op-dev-skill-dir>"
eval "$("$OP_DEV_SKILL_DIR/shared/scripts/prepare_asc_devkit.sh" --exports)"
```

默认缓存目录为 `${ASC_DEVKIT_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/ascend-ops}/asc-devkit`，可用 `ASC_DEVKIT_DIR` 覆盖。脚本的行为：

- 若 `ASC_DEVKIT_DIR` 已设置且可用，优先使用该目录。
- 否则优先使用当前工作目录下已有的 `asc-devkit/`。
- 否则使用 `${ASC_DEVKIT_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/ascend-ops}/asc-devkit`。
- 若本地没有可用目录且网络可用，执行 `git clone https://gitcode.com/cann/asc-devkit.git`。
- 若设置了 `ASC_DEVKIT_REF`，clone 后尝试 checkout 指定 ref；未设置时使用仓库默认分支。
- 若网络不可用、clone 失败或文档目录不存在，设置 `ASC_DEVKIT_STATUS=fallback`，继续沿用原来的本地 CANN 文档 / 头文件 / 示例 / 编译验证流程。

查阅顺序：

1. 若 `ASC_DEVKIT_STATUS=ready`，优先在 `$API_DOC_DIR`、`$EXAMPLE_DIR`、`$IMPL_DIR` 中搜索 API 文档、示例和实现。`API_DOC_DIR` 可能是旧版 `docs/api/context`，也可能是新版 `docs/api`，搜索必须递归。
2. 若网络不可用、clone 失败或仓库不可达，沿用当前 CANN 安装目录、本地官方文档、头文件、示例和实际编译结果。
3. 本文件只做一致性校验和经验护栏；不得用本文替代官方 API 来源。

## 1. 快速决策表

| 场景 | 优先接口 / 模式 | 关键规则 |
|---|---|---|
| GM ↔ UB 搬运 | `DataCopyPad` | 非严格 32B 对齐或不确定对齐时必须用；CopyIn / CopyOut 保持一致 |
| 严格 32B 对齐搬运 | `DataCopy` 或 `DataCopyPad` | 只有确认 `blockLen`、GM offset、UB offset 均满足对齐时才允许 `DataCopy` |
| MTE 搬运 buffer | `TQue<VECIN/VECOUT>` | `DataCopy` / `DataCopyPad` 后必须 `EnQue`，计算前必须 `DeQue` |
| 纯 Vector 计算 buffer | `TBuf<VECCALC>` | 只用于计算中间值；`.Get<T>()` 前必须有同名 `InitBuffer(buf, bytes)`；不能承接 GM ↔ UB DMA 同步 |
| DoubleBuffer | `InitBuffer(que, 2, size)` | DoubleBuffer 由 `InitBuffer` 的 `num` 控制，不由 `TQue` 模板 `depth` 控制 |
| 小行多行合并 | `DataCopyPad.blockCount > 1` | 单行搬运明显小于 16KB 时，优先评估合并多行，UB offset 用 aligned length |
| 跨行复用 side input | `TQue` 搬入后保留 `LocalTensor` | `weight/gamma/beta/scale` 等能跨行复用时，每个 core 优先只搬一次；`TBuf` 只能用于同步后的计算驻留，不能直接承接 DMA |
| 单行标量操作 | `Adds` / `Muls` | 避免 `Duplicate + Add/Sub/Mul/Div` 产生额外 buffer 和指令 |
| 多行广播操作 | `BinaryRepeatParams` | `src1RepStride=0` 实现右操作数广播，`repeatTime` 必须分批 ≤ 255 |
| 逐行 Reduce | Level 2 `ReduceMax/ReduceSum(dst, src, tmp, count)` | `count` 用有效长度，tmp dtype 与 T 一致 |
| 跨行 Reduce | Pattern `ReduceMax/ReduceSum<T, Pattern::Reduce::AR/RA>` | `srcShape` 使用对齐长度；推荐显式传 `sharedTmpBuffer`；tmp 空间必须 `InitBuffer` 预留 |
| FP16/BF16 中间计算 | `Cast` 到 FP32 后计算 | 归约、累加、倒数、`Rsqrt/Sqrt`、`Exp` 默认升 FP32 |
| 小通道 transpose | `TransDataTo5HD + Gather` | 当前只作为 `C <= 16` 小通道路径；`Gather` 不直接处理 `uint8` |
| Compare / ArgMax / ArgMin | `Compare` + padding | `count` 对应字节数必须 256B 对齐，不足时用极值 padding |

### 1.1 API inventory 融入协议

本文沉淀了常用 AscendC API 的可复用经验，只保留 `api_best_practices.md` 一个入口。具体 API 签名、参数、示例和版本限制以 `asc-devkit`（联网可用时）或当前 CANN 本地官方资料为准；按以下流程接入：

1. 先提取当前代码的 API inventory：

```bash
rg -n "\b(DataCopyPad|DataCopy|InitBuffer|AllocTensor|FreeTensor|EnQue|DeQue|Get<|Cast|Compare|Select|Exp|Ln|Tanh|Abs|Min|Max|Mins|Maxs|Reduce|Add|Sub|Mul|Div|Adds|Muls|Gather|TransData)\b" op_host op_kernel
```

2. 按命中 API 对照本文快速决策表、第 2-11 节和第 13 节经验汇总。
3. 在 `codegen_review.md` 写 API 约束证据表。没有代码证据的 API 检查项视为 FAIL。

证据表最小字段：

| API family | 代码命中 | 已检查章节 | 已检查约束 | 代码证据 | 结论 |
|---|---|---|---|---|---|
| TBuf/TQue | `buf.Get<T>()` / `queue.AllocTensor<T>()` | §4 / §13.3 | InitBuffer / bytes / 条件路径 | 文件行号 | PASS/FAIL |
| DataCopyPad/Pipeline | `DataCopyPad` / `EnQue` / `DeQue` | §3 / §5 / §13.4 / §13.5 | 对齐 / 同步配对 | 文件行号 | PASS/FAIL |

若本文与 `asc-devkit`、当前 CANN 官方文档、编译结果或运行现象冲突，以官方 API 来源和当前环境为准，并把差异记录到 `dev_report.md`。

## 2. API 黑名单与硬限制

### 2.1 生产代码禁用

| API / 写法 | 禁用原因 | 替代 |
|---|---|---|
| `GlobalTensor::SetValue()` | GM 单点写吞吐极低 | `LocalTensor::SetValue` + `DataCopyPad` 批量写回，或纯 Vector 路径 |
| `GlobalTensor::GetValue()` | GM 单点读吞吐极低 | `DataCopyPad` 搬入 UB 后处理；仅允许调试单点验证 |
| 非对齐 GM ↔ UB 使用 `DataCopy` | 结果错或尾块丢失 | `DataCopyPad` |
| Kernel 侧 `std::vector/new/malloc` | AI Core 无动态内存管理 | 静态数组、`TQue`、`TBuf`、编译期常量 |
| Kernel 侧 `std::abs/std::sqrt/std::exp/std::min` 等计算函数 | Kernel 侧不支持 C++ 标准库计算路径 | `AscendC::Abs/Sqrt/Exp/Min/Max` 或简单三元表达式 |
| Host 侧 include `kernel_operator.h` | Host/Kernel 头文件职责混乱，易触发编译错误 | Host 只 include tiling / register / ge 相关头 |

### 2.2 必查限制

- `repeatTime`：多数 Vector API 的 `repeatTime` 是 `uint8_t`，必须 `<= 255`。传入 256 会截断为 0，常见表现是 API 不执行且无报错。
- `Compare`：`count * sizeof(T)` 必须 256B 对齐。`ArgMax` padding 用极小值，`ArgMin` padding 用极大值。
- `DataCopyPad`：`blockCount` 最大值按官方 API 文档确认；A2/A3 常用设计里保守按 `<= 4095` 控制。
- `TQue` 数量：开启 DoubleBuffer 时每个 queue 占 2 个 buffer，A2/A3 典型最多 4 个 DoubleBuffer TQue。
- `TBuf.Get<T>()`：只返回已分配 UB 空间上的 `LocalTensor` 视图，不负责分配内存；使用前必须有同名 `InitBuffer`。
- `TQue.AllocTensor<T>()`：使用前必须有同名 `InitBuffer(queue, num, bytes)`；`AllocTensor/FreeTensor` 还要配对。
- Reduce Pattern 形式 2（不显式传 tmp）仍需要提前预留临时空间；默认推荐形式 1：显式传 `sharedTmpBuffer`。

## 3. DataCopy / DataCopyPad

### 3.1 选择规则

优先使用 `DataCopyPad`。只有以下条件全部满足时，才可使用 `DataCopy`：

- `blockLen` 对应字节数严格 32B 对齐；
- GM offset 和 UB offset 满足当前搬运接口要求；
- 该路径无尾块、无非对齐 shape、无不确定 dtype 分支；
- CopyIn 和 CopyOut 都经过同等对齐分析。

常用 32B 对齐元素数：

| dtype | 32B 对齐元素数 |
|---|---:|
| `half` / `bfloat16_t` | 16 |
| `float` / `int32_t` | 8 |
| `int8_t` / `uint8_t` | 32 |

### 3.2 有效长度和对齐长度

多行搬运时必须区分有效长度和 UB 对齐长度：

| 参数位置 | 用有效长度 `rLength` | 用对齐长度 `rLengthAlign` |
|---|---:|---:|
| `DataCopyPad.blockLen` | yes | no |
| Reduce API `count` | yes | no |
| `Sub/Exp/Div/Add` 的 `count` | yes | no |
| UB `rowOffset` | no | yes |
| buffer 大小 | no | yes |

典型错误是 UB 行偏移用 `rLength`，小 shape 单行能过，多行会错位。

### 3.3 stride 单位

`DataCopyPad` / `DataCopyExtParams` 的 stride 单位取决于操作数位置：

| 操作数位置 | stride 单位 |
|---|---|
| `GlobalTensor` / GM | byte |
| `LocalTensor` / UB | dataBlock，1 个 dataBlock = 32B |

UB → GM 多行 CopyOut 时，`srcStride` 是“上一块末尾到下一块开头的间隔”，不是行长度：

```cpp
copyParams.blockCount = rowsThisTile;
copyParams.blockLen = cols * sizeof(T);
copyParams.srcStride = (paddedColsT - cols) * sizeof(T) / 32;
copyParams.dstStride = 0;
DataCopyPad(yGm[gmOffset], yLocal, copyParams);
```

### 3.4 CopyIn / CopyOut 一致性

非对齐路径禁止一端 `DataCopyPad`、另一端 `DataCopy`。如果 CopyIn 是非对齐，CopyOut 也要按有效输出长度用 `DataCopyPad`。

### 3.5 小行多行合并搬运

当单行 `rowBytes = cols * sizeof(T)` 明显低于 DMA 高效区间（默认参考 16KB），且 UB 可以容纳多行输入、输出和中间 buffer 时，应优先生成多行合并搬运，而不是每行一次小 DMA。

多行 CopyIn：

```cpp
DataCopyExtParams copyParams;
copyParams.blockCount = rowsThisBatch;
copyParams.blockLen = cols * sizeof(T);                      // 有效字节数
copyParams.srcStride = gmPitchBytes - cols * sizeof(T);       // GM 侧按 byte；连续行时为 0
copyParams.dstStride = (colsAlign - cols) * sizeof(T) / 32;   // UB 侧按 32B dataBlock
DataCopyPad(xLocal, xGm[gmOffset], copyParams, padParams);
```

多行 CopyOut：

```cpp
DataCopyExtParams copyParams;
copyParams.blockCount = rowsThisBatch;
copyParams.blockLen = cols * sizeof(T);
copyParams.srcStride = (colsAlign - cols) * sizeof(T) / 32;   // UB 侧按 32B dataBlock
copyParams.dstStride = gmPitchBytes - cols * sizeof(T);       // GM 侧按 byte；连续行时为 0
DataCopyPad(yGm[gmOffset], yLocal, copyParams);
```

规则：

- `blockLen` 始终用有效字节数，UB 行偏移和 buffer size 始终用 `colsAlign`。
- `blockCount` 必须受当前 API 限制约束；A2/A3 设计可先保守按 `<=4095`，最终以官方文档为准。
- `padParams.rightPadding` 不要依赖过大 padding；padding 会参与 Reduce/Compare 时必须显式填安全值，并让后续 API `count` 只覆盖有效长度。
- 如果合并多行后导致 `repeatTime > 255`，应在 kernel 内分批计算，而不是退回每行小 DMA。
- 当 shape 行数太少、GM pitch 不规则、UB 被常驻 buffer 占满或语义不允许合并时，必须在 `design_plan.md` / `codegen_review.md` 说明原因。

## 4. TQue / TBuf / Buffer

### 4.1 TQue 和 TBuf 选择

| 需求 | 用法 |
|---|---|
| GM → UB / UB → GM 搬运 | `TQue<VECIN/VECOUT>`，用 `AllocTensor -> DataCopyPad -> EnQue -> DeQue -> FreeTensor` |
| 纯计算中间 buffer | `TBuf<VECCALC>`，用 `Get<T>()` 获取，无需 `FreeTensor` |
| in-place Tensor 操作 | 查官方 API 对 `TQue` `depth=0/1/2` 的要求，不凭经验改 |

`TBuf` 不提供 MTE2/MTE3 与 Vector 的队列同步。把 `TBuf` 用作 GM ↔ UB DMA buffer，常见结果是 NaN、随机值、偶发精度错。

### 4.2 DoubleBuffer

- `TQue` 模板 `depth` 表示可连续 `EnQue/DeQue` 的队列深度；DoubleBuffer 由 `pipe.InitBuffer(que, 2, size)` 的 `num=2` 开启。
- 非连续入队的普通场景，模板 `depth=1` 通常即可。
- 只有涉及 MTE 搬运且搬运开销不可忽略时才优先 DoubleBuffer；纯 `TBuf` 计算 buffer 不因 DoubleBuffer 获益。
- 开启 DoubleBuffer 后，UB 预算按两份 queue buffer 计算，不能只按一份。

### 4.3 TBuf / TQue 生命周期硬规则

`TBuf` / `TQue` 的声明不等于 UB 空间已经可用。必须满足：

| 使用动作 | 前置条件 | UB 预算 |
|---|---|---|
| `buf.Get<T>(N)` | `pipe.InitBuffer(buf, bytes)` / `pipe->InitBuffer(buf, bytes)` / `pipe_->InitBuffer(buf, bytes)` | `bytes >= AlignUp(N * sizeof(T), 32)` |
| `queue.AllocTensor<T>()` | `InitBuffer(queue, num, bytes)` | `bytes` 覆盖单份 tile；DoubleBuffer 按 `num` 计入总 UB |
| Reduce / Transpose / Gather tmp buffer | API reference 指定 tmp size 后 `InitBuffer(tmpBuf, bytes)` | tmp / offset / workspace 全部计入总 UB |

条件初始化必须和条件使用一致。例如：

```cpp
if (myElems_ > 0) {
    pipe_->InitBuffer(xFp32Buf_, alignedElems * sizeof(float));
}

void Process() {
    if (myElems_ == 0) {
        return;
    }
    LocalTensor<float> x = xFp32Buf_.Get<float>(alignedElems);
}
```

常见错误：

```cpp
TBuf<TPosition::VECCALC> xFp32Buf_;
LocalTensor<float> x = xFp32Buf_.Get<float>(alignedElems); // 错：没有 InitBuffer
```

正确写法：

```cpp
TBuf<TPosition::VECCALC> xFp32Buf_;
pipe_->InitBuffer(xFp32Buf_, alignedElems * sizeof(float));
LocalTensor<float> x = xFp32Buf_.Get<float>(alignedElems);
```

代码生成和修复阶段必须运行轻量扫描：

```bash
OP_DEV_SKILL_DIR="<op-dev-skill-dir>"
python3 "$OP_DEV_SKILL_DIR/shared/scripts/check_ascendc_buffer_lifecycle.py" op_kernel
```

该脚本只能抓“完全缺 InitBuffer”的硬伤；buffer size、条件路径、UB 总预算仍需人工在 `codegen_review.md` 中给出证据。

### 4.4 API 临时空间预留

一些高阶 API 除输入输出 Tensor 外还需要临时空间，遗漏后可能编译通过但运行期出现 AICORE error、随机值、NaN、全 0 或偶发精度失败。

必须预留的典型对象：

| API 类型 | 临时空间 | 规则 |
|---|---|---|
| Level 2 Reduce | `tmpBuffer` | dtype 与 API 要求一致；`dst/src/tmp` 不非法别名 |
| Pattern Reduce | `sharedTmpBuffer` 或框架自动 tmp | 推荐显式传 `LocalTensor<uint8_t>`；即使框架自动使用也要 `InitBuffer` 预留 |
| Transpose / Gather | offset / tmp buffer | 按本文 §10 / §13.10 和官方文档计算并计入 UB |

设计和代码生成时，`design_plan.md` / `codegen_review.md` 必须能说明这些临时空间的来源、大小和复用关系。

### 4.5 UB 常驻复用与 bank conflict 触发

跨多行复用的小输入优先常驻 UB：

- 适用对象：`weight`、`gamma`、`beta`、`bias`、`scale`、offset table、lookup table 等。
- 触发条件：同一 core 内多行或多 tile 复用，且常驻后 UB 仍能容纳当前 tile 的输入、输出、FP32 tmp 和 API tmp。
- 生成方式：在主循环前通过 `TQue` CopyIn 常驻输入一次，经 `EnQue/DeQue` 完成 MTE↔V 同步后保留 `LocalTensor`；计算阶段直接复用，不要每行重新从 GM 搬入。
- `TBuf` 不能直接承接 GM↔UB DMA；只有在已经通过队列同步拿到有效数据后，才可作为计算常驻或手动切分复用空间。
- 证据要求：`codegen_review.md` 记录常驻输入大小、生命周期、每 core GM 读取次数，以及没有跨 row 语义变化。

UB bank conflict 不作为 correctness 规则，但在性能优化和 codegen review 中应作为触发项：

- 如果 profiling 显示 MTE 不是瓶颈、Vector cycle 或 `aiv_scalar_time` 偏高，且 UB 访问 stride 固定，检查是否存在 bank conflict。
- 优先尝试的低风险策略：行 stride 增加 256B padding、错开多个 live buffer 的起始 offset、调整 `colsAlign` 或 rowBatchRows。
- 不能为了规避 bank conflict 破坏 `DataCopyPad.blockLen` 有效长度、Reduce `count` 有效长度、或输出有效长度。
- 修改 padding / stride 后必须重新验证 UB 预算、CopyIn/CopyOut stride 单位和所有 tail case。

## 5. Pipeline 同步

`DataCopy` / `DataCopyPad` 是异步 DMA。搬运后直接计算会读到未完成数据，表现为输出随机、全 0 或偶发错误。

推荐同步模式：

```cpp
LocalTensor<T> x = inQueue.AllocTensor<T>();
DataCopyPad(x, xGm[gmOffset], copyInParams, padParams);
inQueue.EnQue(x);

LocalTensor<T> xIn = inQueue.DeQue<T>();
LocalTensor<T> y = outQueue.AllocTensor<T>();
Compute(y, xIn);
outQueue.EnQue(y);
inQueue.FreeTensor(xIn);

LocalTensor<T> yOut = outQueue.DeQue<T>();
DataCopyPad(yGm[gmOffset], yOut, copyOutParams);
outQueue.FreeTensor(yOut);
```

`PipeBarrier<PIPE_ALL>()` 只作为诊断或局部兜底。若临时加 `PipeBarrier` 后结果正确，根因通常是缺少 `EnQue/DeQue` 或 queue 生命周期错误；正式修复应回到队列同步。

## 6. repeatTime / repeatTimes

使用任何 Vector API 前必须查函数原型。若 `repeatTime` 是 `uint8_t`：

- Host Tiling 必须约束单次 `tileRows` / `R_chunk_size` / `repeatTime <= 255`；
- Kernel 侧余量超过 255 时用 loop 分批，每批 `batchRepeat <= 255`；
- `repeatTime=256` 会被截断为 0，表现为该 API 空操作。

常受影响的 API：

| 类别 | API |
|---|---|
| 二元运算 | `Add` / `Sub` / `Mul` / `Div` / `Max` / `Min` |
| 一元运算 | `Exp` / `Log` / `Sqrt` / `Abs` / `Neg` |
| 标量运算 | `Adds` / `Muls` / `Divs` |
| 比较/逻辑 | `Compare` / `And` / `Or` / `Xor` / `Not` |

## 7. Precision / Cast

### 7.1 RoundMode

| 转换方向 | RoundMode | 说明 |
|---|---|---|
| `half -> float` | `CAST_NONE` | 低精度到高精度 |
| `bfloat16_t -> float` | `CAST_NONE` | 低精度到高精度 |
| `float -> half` | `CAST_ROUND` | 高精度到低精度，需舍入 |
| `float -> bfloat16_t` | 优先查官方文档；通常用舍入模式 | 不同 API 变体可能有差异 |
| `int32_t -> float` | `CAST_NONE` | 整数到浮点 |
| `half -> int32_t` | 按 spec 选择 `CAST_ROUND` / `CAST_CEIL` / `CAST_FLOOR` | 量化或 index 场景 |

### 7.2 混合精度

FP16 / BF16 输入输出的以下路径默认升 FP32 中间计算：

- `ReduceSum` / `ReduceMean` / 方差 / Norm；
- 累加、点积、均值、倒数；
- `Rsqrt` / `Sqrt` / `Exp` / Softmax；
- 大范围 Add/Sub，除非 spec 明确输入同量级且误差阈值允许。

标准链路：

```text
half/bfloat16_t 输入 -> Cast(FP32) -> 中间计算(FP32) -> Cast(原 dtype) -> 输出
```

## 8. Arithmetic / Broadcast

### 8.1 单行标量操作

对单行 `x - scalar`、`x / scalar`、`x * scalar + bias`，优先用：

- `Adds(dst, src, -scalar, count)` 替代 `Duplicate + Sub`；
- `Muls(dst, src, invScalar, count)` 替代 `Duplicate + Div`。

这样可以减少广播 buffer 和指令数。需要读标量时，标量应来自 UB 中 Reduce 结果；禁止用 `GlobalTensor::GetValue` 读 GM。

### 8.2 多行广播操作

多行复用同一个右操作数时，用 `BinaryRepeatParams.src1RepStride=0`：

```cpp
Sub(dst, src0, src1, mask, repeatTime,
    {1, 1, 1, dstRepStride, src0RepStride, 0});
```

关键点：

- `src1RepStride=0` 表示每个 repeat 都读同一行 / 同一向量；
- `dstRepStride`、`src0RepStride` 按 alignedCols 对应 dataBlock 计算；
- `repeatTime` 超过上限时按批处理。

## 9. Reduce

### 9.1 接口选择

| 场景 | 接口 | 要点 |
|---|---|---|
| 逐行独立处理，如 Softmax / LayerNorm | Level 2 `ReduceMax/ReduceSum(dst, src, tmp, count)` | 无 32B 对齐要求；`count` 用有效长度 |
| 跨行批量 Reduce | Pattern `ReduceMax/ReduceSum<T, Pattern::Reduce::AR/RA>` | 输入 shape 使用对齐长度；显式传 `sharedTmpBuffer` |

### 9.2 Level 2 规则

- `tmpBuffer` dtype 必须与 T 一致，不能用 `uint8_t` tmp 传给 Level 2 `ReduceMax<T>`。
- `dst`、`src`、`tmpBuffer` 不能错误复用到会被 API 同时读写冲突的位置。
- `count` 传有效长度 `rLength`，不是 `rLengthAlign`。

### 9.3 Pattern 规则

- 推荐形式：显式传 `LocalTensor<uint8_t> sharedTmpBuffer`。
- `srcShape[] = {rows, alignedCols}`，其中 `alignedCols` 满足 32B 对齐。
- A2/A3 上 `srcInnerPad` 默认按 `true` 设计，除非官方文档和实测证明当前 API 变体支持其它值。
- `Pattern::Reduce::AR` 表示沿最后一维归约，输出每行一个值；`Pattern::Reduce::RA` 表示沿第一维归约，输出每列一个值。

### 9.4 with-index

`ArgMax` / `ArgMin` 路径要单独设计：

- AR full-load 可优先查 `ReduceMax(..., calIndex=true)` 等 index-enabled 变体；
- ARA with index 不默认套 `Pattern::Reduce::RA`，通常需要 `Compare + Select` 和 index buffer；
- `Compare` 参与时必须处理 256B 对齐。

## 10. transpose / Gather / 数据重排

当前公共规则只覆盖小通道 transpose，不覆盖通用 transpose。

推荐链路：

```text
CopyIn -> TransDataTo5HD -> Gather -> Cast/CopyOut
```

关键约束：

- `TransDataTo5HD` 每次按 16 行输入建模；`C < 16` 时，缺失行也要填有效地址（常用第 0 行）避免未知异常。
- `repeats == 1` 时，`dstRS` 和 `srcRS` 必须置 0；多 repeat 时按官方 API 要求设置 stride。
- `Gather` 不直接处理 `uint8`；小通道量化路线通常先走 `FP32 -> half -> TransDataTo5HD -> Gather(half) -> uint8`，具体 Cast/RoundMode 按 spec 和官方 API 查证。
- `offsetTable` 不要用 `SetValue` 按 `tileNA * C` 逐元素生成；若有周期性，先用少量 scalar 生成基础模式，再用 `Adds` 扩展。
- 多 tile CopyOut 建议 `VECOUT` queue 至少保持可支撑流水交错的深度；不要为省一个 slot 破坏流水。
- 输出 `curN * channelCount` 非严格 32B 对齐时，CopyOut 使用 `DataCopyPad`。

## 11. Host Runtime（直调 / 样例工程）

本节主要用于 `<<<>>>` 直调或样例工程；msopgen registry-invoke 主线通常由框架管理。

- `aclrtGetDeviceInfo` 必须在 `aclrtSetDevice` 之后调用。
- 纯 Vector 算子获取 `ACL_DEV_ATTR_VECTOR_CORE_NUM`；纯 MatMul / Cube 算子获取 `ACL_DEV_ATTR_CUBE_CORE_NUM`；MIX 算子按实际 AIC/AIV 分工选择，无法确定时用平台信息和 `environment.json` 对齐。
- 禁止写死核数；blockDim 要按可用核数、shape 和 tiling 策略共同计算。

## 12. 各阶段使用方式

| 阶段 | 使用方式 |
|---|---|
| `op-design` | 设计 `Tiling`、UB、dtype 计算路径、Reduce / transpose / broadcast 路线时对照本文，提前把 API 限制写入 `design_plan.md` |
| `op-code-gen` | 生成代码前提取 API inventory，用本文检查 `DataCopyPad`、`repeatTime`、`TQue/TBuf`、`Cast`、Reduce、`Gather` 等调用；必须生成 API 约束证据表 |
| `op-compile-debug` | 遇到输出随机、全 0、hang、精度超差、编译 API 报错时，先按硬约束 #S8-#S14 扫描，再按本文定位 API 误用 |
| `op-perf` | 做 API 替换、DoubleBuffer、broadcast、Reduce、transpose 优化时，保证本文规则不被打破；优化后重新检查 API 证据表和 buffer 生命周期 |

## 13. API 使用经验汇总

本节汇总常见接口经验，作为当前 skill 的本地合并版规则。若需要 API 签名、完整示例或版本差异，直接查当前 CANN 官方 API 文档、官方示例和实现。

### 13.1 API quickref 决策树

| 问题 | 决策 |
|---|---|
| 需要 GM ↔ UB 搬运？ | 默认 `DataCopyPad`；只有严格 32B 对齐且无尾块时才考虑 `DataCopy` |
| 需要精度转换？ | 先按 dtype 方向选 `Cast` RoundMode；低到高用 `CAST_NONE`，高到低按 spec 舍入 |
| 需要 UB 缓冲区？ | 搬运用 `TQue + InitBuffer(queue, num, size)`；纯计算用 `TBuf + InitBuffer(buf, size)` |
| 输出全 0 / 随机 / 未初始化？ | 先查 `EnQue/DeQue`、`DataCopyPad` 参数、`TBuf/TQue InitBuffer`、tmpBuffer 预留 |
| FP16 / BF16 误差大？ | 归约、累加、倒数、`Rsqrt/Sqrt/Exp` 默认升 FP32 中间计算 |

### 13.2 Arithmetic API

**单行标量操作**：

- `x - scalar` 优先 `Adds(dst, src, -scalar, count)`。
- `x * scalar` 优先 `Muls(dst, src, scalar, count)`。
- `x / scalar` 优先先算 host/UB 标量倒数，再 `Muls(dst, src, invScalar, count)`；不要为单个标量额外 `Duplicate` 一整行。
- 标量来自 Reduce 结果时，留在 UB 内继续用 Vector API；禁止用 `GlobalTensor::GetValue()` 把 GM 单点读回。

**多行广播**：

- 多行共享右操作数时优先 `BinaryRepeatParams`，用 `src1RepStride=0` 复用同一行/向量。
- `dstRepStride`、`src0RepStride` 用 aligned cols 对应的 dataBlock 计算，不用有效 cols。
- `repeatTime` 超过上限时按行分批；不要为每行单独循环下发同一个二元 API。
- FP32 场景常见单 repeat mask 上限为 64 个元素；FP16/BF16 常见为 128 个元素。具体 mask 上限必须查当前 API 原型和官方文档，不能凭 dtype 猜。
- R 行广播时，`offset = startRow * alignedCols`；不能用有效 cols 计算 offset。
- R > 单次 repeat 上限时，优先按 `BATCH_SIZE` 分批，典型分批大小取 64/128/255 中能同时满足 mask、repeatTime、UB stride 的保守值。

**半精度加减法**：

- FP16/BF16 的 Add/Sub 若数值范围、抵消风险或误差阈值不确定，默认 `Cast -> FP32 -> Add/Sub -> Cast`。
- `Add/Sub<float>` 可根据官方文档确认 dst 与 src 是否允许别名；Reduce 类 API 不可类比。
- 半精度 Add/Sub 升精度通常需要 K=2 份 FP32 临时空间：`src0Fp32` 可兼作 dst，`src1Fp32` 单独预留。不要误按 K=1 预算。
- `Get<T>(len)` 的 `len` 是元素数，不是字节数；后续偏移用 `tensor[N]`，不是 `tensor[N * sizeof(T)]`。
- 只有 spec 明确输入同量级，且误差阈值能覆盖低精度单次运算误差时，才允许直接 `Add/Sub<half>` 或 `Add/Sub<bfloat16_t>`。

常见错误：

- `Duplicate(scalarBuf)` 后只为做 `x - scalar`，浪费 UB 和指令。
- 广播右操作数 stride 没置 0，导致每行读错标量/行。
- FP16 直接做大范围 Add/Sub，灾难性抵消导致精度失败。
- `mask > API 单次上限` 或 `repeatTime > 255`，导致编译错误、截断或空操作。
- `dst == tmpBuffer` 误套 Reduce 经验，Add/Sub 可别名不代表 Reduce 可别名。

### 13.3 Buffer API

**TQue**：

- `depth` 是队列深度，表示可连续 `EnQue/DeQue` 的次数；DoubleBuffer 由 `InitBuffer(que, 2, size)` 的 `num` 决定。
- 普通非连续入队场景 `depth=1` 通常即可；不要把 `depth=2` 当作 DoubleBuffer。
- Tensor 原地操作场景可能要求 `depth=0`；只有 API 文档或现有可靠样例明确要求时才使用，不能把 `depth=0` 当作普通队列优化。
- `InitBuffer(que, 2, size)` 时每个 queue 占 2 份 UB buffer；A2/A3 常见 event/buffer 资源下最多约 4 个 DoubleBuffer TQue，具体以平台和官方文档为准。
- `AllocTensor` / `FreeTensor` 必须配对，提前 return 和异常分支也要覆盖。

**TBuf**：

- `TBuf` 只适合纯 Vector 计算临时空间；不能承接 GM ↔ UB DMA 同步。
- `TBuf.Get<T>()` 无需 `FreeTensor`，但必须先 `InitBuffer`。
- 多个 `TBuf` 复用同一块 UB 时要证明生命周期不重叠；不能只因变量名不同就假定空间独立。

**DoubleBuffer**：

- 只对 MTE 搬运与 Vector 计算可流水交错的场景有收益。
- 纯 `TBuf` 计算 buffer 不因 DoubleBuffer 获益。
- UB 预算必须乘上 `num`，即 `InitBuffer(que, 2, size)` 计 2 份。

**批量搬运 + 逐行计算**：

- 多行 shape 下优先 `CopyInBatch(N 行) -> 逐行计算 -> CopyOutBatch(N 行)`，减少 MTE 调用。
- Host 侧 tiling 要同时约束 `tileRows`、`alignedCols`、`DataCopyPad.blockCount`、UB 总预算。
- 单行搬运小于 16KB 且 UB 有余量时，必须评估 `rowBatchMerge`；不采用时记录原因。
- `weight/gamma/beta/scale` 等跨行复用输入能放入 UB 时，优先每个 core 常驻一次，避免每行重复 GM 读取。
- 常驻 buffer 和 row-batch buffer 的生命周期必须不冲突；如果用同一大块 TBuf 手动切分，`codegen_review.md` 要列出 offset 和最大访问范围。

### 13.4 DataCopy / DataCopyPad API

**选择**：

- 生产代码默认 `DataCopyPad`。
- `DataCopy` 只在搬运长度、GM offset、UB offset、尾块和 dtype 分支都能证明严格 32B 对齐时使用。
- 非对齐 CopyIn 用了 `DataCopyPad`，CopyOut 也必须按有效长度用 `DataCopyPad`；禁止一端 Pad、一端裸 `DataCopy`。

**`DataCopyPadParams.isPad`**：

- 不关心尾部填充值时，通常 `{false, 0, 0, 0}`。
- 需要 Compare / Reduce / padding 参与计算时，必须显式指定填充值，避免尾部脏数据进入计算。
- `leftPadding/rightPadding` 按 padding 元素数配置；`blockLen` 仍按有效字节数配置，二者不要混用单位。
- GM → UB 且 `leftPadding=0/rightPadding=0/isPad=false` 时，dummy 常见为第一个元素值；如果后续只按有效长度计算，这通常无影响。
- GM → UB 且 `leftPadding/rightPadding` 非 0 但 `isPad=false` 时，dummy 可能是随机值；只要 padding 会进入后续 Compare/Reduce/Vector API，就必须 `isPad=true` 并给安全填充值。
- UB → GM 的非对齐 CopyOut 由接口丢弃 dummy；仍然要保证 `blockLen` 是有效输出字节数。

**`blockLen` 和 stride**：

- `DataCopyPad` 的 `blockLen` 用有效字节数，不用对齐后字节数。
- GM stride 通常按 byte 理解；UB stride 常按 dataBlock，1 dataBlock = 32B。具体以当前 API 变体官方文档为准。
- UB 多行 CopyOut 的 `srcStride` 是“上一块末尾到下一块开头的间隔”，不是行长度。
- `DataCopyParams` / `DataCopyExtParams` 字段数量和单位随 API 变体变化；遇到签名不确定时必须查官方文档，不要在不同结构体间照搬初始化列表。
- 多行 `blockCount` 要受 API 限制和 tiling 约束；A2/A3 常见设计保守控制在 `<=4095`，最终以当前 API 文档为准。

常见错误：

- 非 32B 对齐 shape 用 `DataCopy`，尾块丢失或读写脏数据。
- `blockLen` 写成 alignedCols，覆盖相邻行。
- row offset 用有效长度而不是 aligned length，导致第二行开始错位。
- CopyIn 指定 padding 值，但后续 Vector API 的 count 又用 aligned length，等价于把 padding 当有效数据参与计算。

### 13.5 Pipeline API

`DataCopy` / `DataCopyPad` 是异步 DMA，必须通过队列同步建立 MTE ↔ Vector 可见性。

推荐链路：

```text
AllocTensor -> DataCopyPad -> EnQue -> DeQue -> Compute -> EnQue -> DeQue -> DataCopyPad -> FreeTensor
```

规则：

- `EnQue` 标记 buffer 就绪并参与队列管理。
- `DeQue` 阻塞等待前一阶段完成，返回可安全计算/搬出的 LocalTensor。
- `PipeBarrier<PIPE_ALL>()` 只作诊断或局部兜底；正式修复优先回到 `TQue` 同步。
- 若加 `PipeBarrier` 后结果正确，优先怀疑缺 `EnQue/DeQue` 或 queue 生命周期错误。

常见误区：

- `DataCopyPad` 后直接 `Cast/Add/Exp`。
- `outQueue.EnQue(y)` 后没有 `DeQue` 就 CopyOut。
- `AllocTensor` 后忘 `FreeTensor`，循环中最终 hang 或资源耗尽。
- 把 `PipeBarrier<PIPE_ALL>()` 当正式同步方案。它能诊断同步问题，但会全流水线停顿；正式实现应优先用队列同步。
- 以为 `AllocTensor` 后数据可用。`AllocTensor` 只分配 UB，不等待 DMA。

### 13.6 Precision / Cast API

RoundMode 基本规则：

| 转换 | 默认选择 | 说明 |
|---|---|---|
| `half -> float` | `CAST_NONE` | 低到高，无需舍入 |
| `bfloat16_t -> float` | `CAST_NONE` | 低到高，无需舍入 |
| `float -> half` | `CAST_ROUND` | 高到低，需舍入 |
| `float -> bfloat16_t` | 查官方文档 | 不同 CANN 版本/变体可能有差异 |
| `int32_t -> float` | `CAST_NONE` | 整数到浮点 |
| `half -> int32_t` | 按 spec 选 `ROUND/CEIL/FLOOR` | index / quant 场景必须按语义 |

混合精度链路：

```text
half/bfloat16_t 输入 -> Cast(FP32) -> FP32 中间计算 -> Cast(输出 dtype)
```

默认升 FP32 的场景：

- ReduceSum / Mean / 方差 / Norm；
- 累加、倒数、除法、Rsqrt/Sqrt；
- Exp / Softmax；
- 大范围 Add/Sub 或存在灾难性抵消风险。

### 13.7 Reduce API

**接口选择**：

| 场景 | 接口 | 关键点 |
|---|---|---|
| 逐行处理 | Level 2 `ReduceMax/ReduceSum(dst, src, tmp, count)` | 无 32B 对齐要求；`count` 用有效长度 |
| 跨行批量 | Pattern `ReduceMax/ReduceSum<T, Pattern::Reduce::AR/RA>` | `srcShape` 用 `{rows, alignedCols}`；显式传 `sharedTmpBuffer` |

**Level 2**：

- `tmpBuffer` dtype 必须与 `T` 一致；`ReduceMax<float>` 不能传 `LocalTensor<uint8_t>` tmp。
- `count` 传有效长度，不传 aligned length。
- `dst/src/tmp` 不能放到 API 同时读写冲突的同一片 UB。
- `dst` 和 `tmpBuffer` 必须是不同 buffer；不要用 `tmpBuffer` 兼作输出，哪怕其它 Vector API 允许某些输入输出别名。

**Pattern**：

- 形式 1：显式传 `sharedTmpBuffer`，推荐。
- 形式 2：框架自动申请临时空间，仍必须提前 `InitBuffer(tmpBuf, tmpSize)` 预留。
- `Pattern::Reduce::AR`：沿最后一维归约，输出每行一个值。
- `Pattern::Reduce::RA`：沿第一维归约，输出每列一个值。
- A2/A3 上 `srcInnerPad` 默认按 `true` 设计，除非官方文档和实测证明当前变体支持其它值。

**临时空间**：

- 使用官方 `GetReduceMaxMaxMinTmpSize` 等接口或文档公式计算 max/min tmp size。
- 追求正确性优先时用 max size；做 UB 压缩时必须证明 min size 足够。
- `tmpBuffer` 的生命周期必须覆盖 Reduce 调用；不要在 Reduce 还未完成时复用同一片 UB 给其它 API。
- Pattern Reduce 形式 2 看起来没有显式 tmp 入参，但仍需要框架可用的临时空间；必须在 `InitBuffer` / UB 预算里体现。

常见错误：

- tmpBuffer 类型不匹配。
- `rowOffset` 用 `rLength` 而不是 `rLengthAlign`。
- 非对齐数据强行用 Pattern 接口。
- `count` 传 `rLengthAlign`，把 padding 当有效元素。
- Pattern 形式 2 忘记预留临时空间。
- 用低阶 WholeReduce / 内部 API 替代高阶 Reduce，导致签名、同步或临时空间约束不可控。默认使用官方高阶 Reduce。

### 13.8 repeatTime / repeatTimes API 限制

规则：

- 任何 Vector API 使用前先查函数原型，确认 `repeatTime` / `repeatTimes` 类型和范围。
- 参数是 `uint8_t` 时，单次必须 `<=255`；传 256 会截断为 0，表现为空操作。
- Host 侧优先限制 tile 规模，确保单次 API 不超限。
- Kernel 侧余量超过 255 时用 loop 分批，每批 `<=255`。

处理模板：

```cpp
uint32_t remaining = repeatTimes;
uint32_t offset = 0;
while (remaining > 0) {
    uint8_t curRepeat = static_cast<uint8_t>(remaining > 255 ? 255 : remaining);
    // API(dst[offset], src[offset], ..., curRepeat, ...)
    remaining -= curRepeat;
    offset += curRepeat * elementsPerRepeat;
}
```

受影响的典型 API：`Add/Sub/Mul/Div/Max/Min`、`Adds/Muls/Divs`、`Exp/Log/Sqrt/Abs/Neg`、`Cast`、`Compare`、逻辑类 API。具体范围以官方文档为准。

### 13.9 Restrictions / 编译期限制

Kernel 侧禁用：

- `std::abs/std::min/std::max/std::sqrt/std::exp/std::log/std::pow/std::floor/std::ceil` 等标准库计算函数；
- `std::vector/new/malloc/free` 等动态内存；
- Host 侧头文件和 Kernel 侧头文件混用，例如 Host 侧 include `kernel_operator.h`；
- 生产代码中 `GlobalTensor::SetValue/GetValue`。
- Kernel 中大数组、递归或复杂对象构造也应视作风险；AI Core 侧用静态小数组、TQue/TBuf 和编译期常量表达。

常用替代：

| 禁用写法 | 替代 |
|---|---|
| `std::abs` | `AscendC::Abs(dst, src, count)` |
| `std::min/std::max` | 标量用三元表达式；向量用 `AscendC::Min/Max` |
| `std::sqrt` | `AscendC::Sqrt(dst, src, count)` |
| `std::pow` | `AscendC::Power(dst, src, count)` |
| `std::exp` | `AscendC::Exp(dst, src, count)` |
| `std::log/log2/log10` | `AscendC::Log/Log2/Log10(dst, src, count)` |
| `std::floor/ceil/round` | `AscendC::Floor/Ceil/Round(dst, src, count)` |
| `std::isnan/std::isinf` | 按算子 spec 做手动特殊值处理；不要直接调用标准库 |

类型与常量：

- API 模板参数、mask、shape 常量等若要求编译期常量，不能用运行期变量硬塞。
- dtype 语义名和 device C++ 类型要区分：kernel 端 BF16 用 `bfloat16_t`，不要依赖不稳定裸名 `bfloat16`。
- 标量常量要与目标 API dtype 匹配，避免隐式转换导致编译或精度问题。
- 跨 dtype 标量计算要显式转换，例如 `T inv = static_cast<T>(1.0) / sumVal`；不要让 `float` 中间变量在 `T=half/bfloat16_t` 路径里悄悄改变语义。
- 能用 `constexpr` 表达的 buffer 个数、block size、对齐元素数、repeat 上限，不要写成普通运行期 `const`。
- Host 侧和 Kernel 侧头文件隔离：Host tiling / def / infer 文件不要 include `kernel_operator.h`。

Compare 约束：

- `Compare` 相关源地址和长度按 256B 对齐设计。
- 不足 256B 的尾部要先 padding；ArgMax padding 极小值，ArgMin padding 极大值。

### 13.10 Transpose / Gather API

小通道 transpose 默认链路：

```text
CopyIn(DataCopyPad) -> TransDataTo5HD -> Gather -> Cast/CopyOut(DataCopyPad)
```

`TransDataTo5HD`：

- 每次按 16 行输入建模；`C < 16` 时缺失行也要填有效 LocalTensor 地址，常用第 0 行兜底。
- `repeats == 1` 时，`dstRS` 和 `srcRS` 必须置 0；多 repeat 时按官方 API 设置 stride。
- 输出布局可理解为 `[tileN, 16]`，只有前 `channelCount` 列有效；后续必须用 `Gather` 丢弃 padding 列。

`Gather`：

- 不直接处理 `uint8`；量化路线通常先转 `half` 或其它支持 dtype，再 Gather，最后 Cast 回目标 dtype。
- offset buffer 不要用 `SetValue` 逐元素生成。若 offset 有周期性，先生成基础模式，再用 Vector API（如 `Adds`）扩展。
- offset / tmp buffer 要 `InitBuffer` 预留并计入 UB。
- offset 表如果具有周期性，使用“少量 Scalar 生成基础模式 + Adds 向量扩展”，避免 `tileN * C` 次 `SetValue`。

CopyOut：

- 输出 `curN * channelCount` 非严格 32B 对齐时，用 `DataCopyPad`。
- 小通道 transpose 多 tile 流水中 `VECOUT` 队列 depth 不要缩成 1；至少按 reference 经验保留 `depth >= 2` 或证明当前实现不会出现 CopyOut 与后续 Compute 交错卡死。
- 多 tile 交错时，`VECOUT` queue depth / buffer 数要支撑流水，不能为省 slot 破坏 `EnQue/DeQue` 配对。
- 小通道 transpose 经验不自动覆盖大通道或通用 transpose；超过覆盖范围时必须回到官方样例 / 文档重新设计。

反模式：

- 逐像素 `DataCopyPad(blockLen=channelCount)`，DMA setup 成本远大于有效负载。
- 默认套通用 transpose API，小通道场景下内部开销可能远大于计算本身。
- 直接 `float -> half -> uint8` 导致量化 off-by-1；需要先按 spec 做 round，再 Cast。
- 跨 tile 手写一次性 event，容易把流水写成死锁；优先用 `TQue` 管理。

### 13.11 Host Runtime API

适用于直调、样例工程、测试工程；registry-invoke 主链路通常由框架管理。

初始化顺序：

```text
aclInit -> aclrtSetDevice -> aclrtCreateStream -> aclrtGetDeviceInfo / malloc / launch -> sync -> destroy stream -> reset device -> aclFinalize
```

规则：

- `aclrtGetDeviceInfo` 必须在 `aclrtSetDevice` 后调用。
- 纯 Vector 获取 `ACL_DEV_ATTR_VECTOR_CORE_NUM`。
- 纯 Cube / MatMul 获取 `ACL_DEV_ATTR_CUBE_CORE_NUM`。
- MIX 按 AIC/AIV 实际分工选择；直调样例可用 `ACL_DEV_ATTR_AICORE_CORE_NUM`，工程主线仍以 `platform.md` / `environment.json` 为准。
- 测试工程和直调样例禁止写死核数；host tiling / blockDim 要按 runtime 查询和 shape 共同决定。
- 调用链顺序必须是 `aclInit -> aclrtSetDevice -> aclrtGetDeviceInfo / malloc / stream / launch`；在 `aclrtSetDevice` 前查 device info 是错误顺序。
- 任何 ACL 返回值都要检查；失败时按已分配资源逆序释放，避免后续错误掩盖根因。
- 910B 类设备可能出现 Vector Core 数量是 AI Core 数量 2 倍的情况；纯 Vector 算子写死 AI Core 数会低估并行度。

### 13.12 调试映射

| 症状 | 优先检查 |
|---|---|
| 输出全 0 | CopyOut 是否执行；`VECOUT` 是否正确；`EnQue/DeQue` 是否配对；`TBuf/TQue InitBuffer` 是否缺失 |
| 输出随机 | DataCopy 同步、非对齐 DataCopy、UB 越界、tmpBuffer 未预留 |
| 修改代码输出不变 | 二进制 / kernel cache / OPP 安装是否更新 |
| FP16 失败 FP32 通过 | Cast 链路、RoundMode、FP32 中间计算 |
| 大 shape 失败小 shape 通过 | repeatTime 截断、rowOffset 对齐、tile tail、DataCopyPad blockCount |
| 运行期 AICORE error | UB buffer size、tmp 空间、GM/UB 越界、Compare 256B、非法 API 组合 |

### 13.13 全量 API 经验检查清单

生成、审查、调试或优化 AscendC 代码时，至少逐项过一遍：

**API inventory / reference**

- [ ] 已用 `rg` 提取 API inventory，并按本文快速决策表、第 2-11 节和第 13 节完成命中 API 检查。
- [ ] `codegen_review.md` 已包含 API 约束证据表，且每项都有代码行证据。
- [ ] 本文经验与官方文档 / 当前 CANN 编译结果冲突时，以官方文档和当前环境为准，并记录差异。

**DataCopy / DataCopyPad**

- [ ] 非严格 32B 对齐路径统一使用 `DataCopyPad`。
- [ ] CopyIn / CopyOut 对齐策略一致。
- [ ] `blockLen` 用有效字节数；UB row offset / buffer size 用对齐长度。
- [ ] padding 会参与计算时已显式指定安全填充值。
- [ ] GM / UB stride 单位已按 API 变体核对。

**Buffer / Pipeline**

- [ ] 每个 `TBuf.Get<T>()` 前有同名 `InitBuffer`。
- [ ] 每个 `TQue.AllocTensor<T>()` 前有同名 `InitBuffer`。
- [ ] `InitBuffer` bytes 覆盖最大访问范围，DoubleBuffer 按 `num` 计入 UB。
- [ ] `TQue depth=0/1/2` 的选择有 API 文档或可靠样例依据，没有把 `depth` 当 DoubleBuffer 开关。
- [ ] `AllocTensor/FreeTensor` 配对，提前 return 分支也覆盖。
- [ ] `DataCopyPad -> EnQue -> DeQue -> Compute` / `Compute -> EnQue -> DeQue -> DataCopyPad` 配对完整。
- [ ] `PipeBarrier<PIPE_ALL>` 没有作为常规同步方案长期保留。
- [ ] 单行搬运明显小于 16KB 时，已评估多行 `blockCount` 合并；不采用时有设计原因。
- [ ] 跨行复用 side input 已评估 UB 常驻；常驻大小、生命周期和每 core GM 读取次数有证据。
- [ ] 若性能瓶颈集中在 Vector/UB 访问且 MTE 不高，已检查 bank conflict 可能性；任何 padding/stride 优化都重新核对有效长度与对齐长度。

**Arithmetic / repeat**

- [ ] 单行标量操作优先 `Adds/Muls`，避免 `Duplicate` 广播。
- [ ] 多行广播用 `src1RepStride=0`，offset 用 `startRow * alignedCols`。
- [ ] `repeatTime` / mask 上限已按 API 原型确认；超过上限已 host 限制或 kernel 分批。
- [ ] 半精度 Add/Sub 默认升 FP32，除非 spec 明确输入同量级。

**Precision / Reduce**

- [ ] Cast RoundMode 与转换方向一致。
- [ ] 低精度 Reduce/Exp/Rsqrt/累加/倒数路径升 FP32。
- [ ] Level 2 Reduce 的 `tmpBuffer` dtype 与 T 一致。
- [ ] Reduce 的 `dst`、`src`、`tmpBuffer` 没有违反 API 别名限制，尤其 `dst != tmpBuffer`。
- [ ] Pattern Reduce 的 `srcShape` 用 aligned length，且 tmp 空间已 `InitBuffer`。
- [ ] Reduce count 用有效长度，不把 padding 当有效元素。

**Restrictions / Transpose / Runtime**

- [ ] Kernel 无 `std::` 数学函数、动态内存、生产 `SetValue/GetValue`；数学操作已替换为 AscendC API 或基础表达式。
- [ ] dtype 标量、常量和中间变量使用显式类型转换，避免 `half/bfloat16_t` 路径隐式变成 `float` 语义。
- [ ] Compare 路径满足 256B 对齐或已 padding。
- [ ] 小通道 transpose 的 `TransDataTo5HD` 不足 16 行已填有效地址，`repeats==1` stride 置 0。
- [ ] 小通道 transpose 多 tile CopyOut 路径没有把 `VECOUT` depth 缩到 1。
- [ ] `Gather` 不直接处理 `uint8`，offset/tmp buffer 已预留。
- [ ] Host runtime 在 `aclrtSetDevice` 后查 device info，并按算子类型选择 Vector/Cube/AI Core 核数。
