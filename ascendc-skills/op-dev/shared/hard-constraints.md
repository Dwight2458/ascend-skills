# AscendC 算子硬约束清单

> **适用范围**
> - **必读**：`op-code-gen`（生成代码时）、`op-compile-debug`（修复精度失败时对照扫描）
> - **选读**：`op-design`（设计阶段参考，避免违约）、其他子 skill 可选

违反即为错误，必须修正。

> **编号约定**
> - **显式错误类**用纯数字编号 `#1` ~ `#18`（违反则编译失败 / 报错）
> - **沉默故障类**用 `S` 前缀编号 `#S8` ~ `#S14`（违反则编译过、运行无报错、但结果错——事故率最高的一类）
>
> 两套编号互不冲突，引用时严格区分（例如 `#8` 是显式错误类的"流水范式"，`#S8` 是沉默故障类的"RepeatTime ≤ 255"）。

---

## 显式错误类（违反则编译失败 / 报错）

1. **文件命名**：所有生成的文件必须以算子名（snake_case）为前缀，如 `flash_attention_score_def.cpp`。禁止使用无前缀的文件名（如 `def.cpp`、`tiling.cpp`）。
2. **官方 API**：代码中使用的 API 必须是官方 Ascend C 基础 API 或高阶 API。禁止使用未经验证的非官方接口。官方 API 首选来源为 `https://gitcode.com/cann/asc-devkit`：联网可用时先通过本 shared 目录下的 `scripts/prepare_asc_devkit.sh` clone / 更新该仓库后查阅；网络不可用、clone 失败或仓库不可达时，保持原方式，使用当前 CANN 安装目录中的本地官方文档、头文件和示例交叉验证。API 用法不确定时，执行“**官方文档优先，API 变体强检**”：先在官方 API 文档目录枚举 API 全部变体并核对参数/限制，再与官方示例代码和官方实现参考交叉验证。
3. **矩阵乘法**：矩阵乘法必须使用 Matmul 高阶 API（`matmul::Matmul`）。
4. **代码写法**：禁止用标量计算或手写循环实现 CUBE 或者 Vector。
5. **联网限制**：联网信息仅用于交叉验证与补充说明，禁止直接复制外部实现代码；最终实现需与本地工程结构和约束保持一致。
6. **多核并行**：算子必须使用多核并行执行（blockDim > 1）。通过 `GetCoreNumAiv()`（Vector）或 `GetCoreNumAic()`（Cube/MIX）获取可用核数，按 `min(总任务量, 可用核数)` 分配。单核执行会浪费 95%+ 的硬件算力——昇腾芯片有 20-48 个核，blockDim=1 意味着只用了 1 个核空转其余。仅当输出区域无法保证 64B 缓存行对齐（存在多核 False Sharing 风险）时，才允许 blockDim=1，并需在代码注释中说明原因。
7. **API 黑名单**：禁止在生产代码中使用以下 API——`GlobalTensor::SetValue()` / `GetValue()`（效率极低，用 DataCopyPad 搬运替代）、`DataCopy` 处理非对齐数据（用 DataCopyPad 替代）。仅允许 `GetValue()` 用于调试单点验证。
8. **流水**：默认使用 `CopyIn -> Compute -> CopyOut` 流水范式；循环次数 `>=2` 且搬运时间不可忽略时，必须开启 DoubleBuffer（`InitBuffer(..., 2, ...)`）。
9. **执行步骤**：按照如下的工作流程每执行一步后检查是否有输出件，最后要检查核心输出件是否完整。
10. **数据流设计必填项**：`design_plan.md` 必须包含 `4 数学公式到 AscendC API 的映射` 和 `5 Kernel 执行流程` 两节。缺任一节视为设计不完整，**禁止进入 Phase 2**。
11. **Kernel 标准库限制**：Kernel 侧禁止使用 `std::min/max/abs/sqrt/exp/log` 等标准库数学函数；必须改为 AscendC 对应 API 或简单标量分支。
12. **repeatTime 上限**：凡涉及高维切分 API（Add/Sub/Mul/Div/Cast/Duplicate/Compare 等），`repeatTime` 必须 `<=255`。超过时必须分批循环下发，禁止直接传入。
13. **Compare 对齐约束**：Compare 相关路径必须满足 256B 对齐；不足部分在 UB 中显式 padding 后再比较。
14. **GM<->UB 搬运一致性**：生产代码中 GM<->UB 搬运统一使用 DataCopyPad；CopyIn 与 CopyOut 必须保持一致，禁止一端 DataCopyPad、另一端 DataCopy 混用。
15. **基础性能阈值**：设计和实现应满足两项最低目标——单次 GM<->UB 搬运优先 `>=16KB`，A2 设备 GM 地址优先 512B 对齐；若不满足，必须在 `design_plan.md` 给出原因与收益权衡。
16. **核间同步判定**：仅当存在“跨核共享数据依赖”（如 coreA 写、coreB 读，或多核归并同一输出）时，才允许使用 `ffts_cross_core_sync` / CrossCore 同步原语；若每核 workspace 与输出区独占，禁止引入跨核同步（避免不必要开销与死锁风险）。
17. **UB Buffer 生命周期**：Kernel 内所有 `TBuf` / `TQue` 使用前必须完成 `InitBuffer` 初始化；所有 `TBuf.Get<T>()`、`TQue.AllocTensor<T>()` 都必须能追溯到同名 buffer / queue 的 `InitBuffer(...)`，并计入 UB 预算。
18. **API 临时空间预留**：Reduce / Transpose / Gather 等 API 如需要 `tmpBuffer` 或框架自动临时空间，必须显式预留 UB 空间并计入 `InitBuffer` / UB 预算；禁止依赖未声明的隐式空间。

---

## 沉默故障类（违反则编译过、运行无报错、但结果错——事故率最高的一类）

> 编号使用 `S` 前缀（如 `#S8`）以与显式错误类区分。

**#S8. RepeatTime 不超 255**：所有高阶 API（`Add` / `Sub` / `Mul` / `Div` / `Cast` / `Duplicate` / `Brcb` 等）的 `repeatTime` 参数是 `uint8_t`，传入 ≥256 会**截断为 0**，整次调用变成空操作（无报错、无计算、输出保持初值）。Host Tiling 必须约束单次 tile 的 repeat 数 ≤ 255；Kernel 内余量 > 255 时必须 `for` 分批调用，每批 ≤ 255。

**#S9. Compare 256 字节对齐**：`Compare` 系列 API 要求源地址和长度 256B 对齐；ArgMax / ArgMin 不满 256B 的尾部需先用 ±inf（取极值方向决定）填充补齐再 Compare，否则结果为脏数据。

**#S10. EnQue / DeQue 严格配对**：`DataCopy`（GM ↔ UB）是异步 DMA 指令，搬运后**不能**直接对 LocalTensor 计算。必须 `tensor = queue.AllocTensor()` → `DataCopy(tensor, ...)` → `queue.EnQue(tensor)` → `tensor = queue.DeQue()` → 计算。少了 EnQue/DeQue 同步 = 读到未就绪数据 = 输出全 0 / 随机值。

**#S11. 低精度中间值升 FP32**：FP16 / BF16 输入做归约（Sum / Mean / Max）、累加、倒数（Reciprocal）、平方根（Rsqrt / Sqrt）、指数（Exp）等运算时，中间值必须先 `Cast` 到 FP32 计算，再 Cast 回原 dtype 输出。直接在 FP16/BF16 上算会触发尾数截断、误差累积 / 溢出，导致精度失败。

**#S12. TilingKey 走 TPL 路径**。每个算子包含 3 件套，各文件职责如下：

    **(a) `op_kernel/<op>_tiling_key.h`** — `#include "tiling/template_argument.h"` + `ASCENDC_TPL_ARGS_DECL(OpName, ...)` 声明各维度 bit 宽度与取值集合 + `ASCENDC_TPL_SEL(...)` 枚举要生成的 entry 组合。

    **(b) `op_kernel/<op>.cpp`** — `template <uint32_t ...> __global__ __aicore__ void <op>(...)` 入口 + `GET_TILING_DATA_WITH_STRUCT(OpNameTilingData, tilingData, tiling)` + `if constexpr (...)` 做编译期分派（单维用单 template 参数，多维按声明顺序用多 template 参数）。

    **(c) `op_host/<op>_tiling.h`** 用 `BEGIN_TILING_DATA_DEF` + `TILING_DATA_FIELD_DEF` + `END_TILING_DATA_DEF` + `REGISTER_TILING_DATA_CLASS`；`op_host/<op>_tiling.cpp` 用 `.set_xxx()` + `SaveToBuffer()` + `SetTilingKey(v)`。v 必须对应 `ASCENDC_TPL_SEL` 声明的某个 entry（单维直接用值；多维按声明顺序 + bit 宽度手动拼位，或用 `GET_TPL_TILING_KEY(...)`）。

    **强制约束**（违反必错，编译或运行期报错）：

    | 约束 | 违反症状 |
    |------|---------|
    | `op_kernel/<op>_tiling_key.h` 必须存在并含 `ASCENDC_TPL_ARGS_DECL` | kernel binary 只生成 entry=0；`SetTilingKey(非0)` → 运行期 361001 `BinaryGetFunctionByEntry failed, funcEntry=N`（plog 可见） |
    | `op_host/<op>_tiling.h` 必须用 `BEGIN_TILING_DATA_DEF` 注册 TilingData（不是 plain C++ struct） | opc 报 `'OpNameTilingData' does not refer to a value` / `do not registe tiling struct`，`GET_TILING_DATA_WITH_STRUCT` 无法展开 |
    | **不得**手写 `op_kernel/<op>_tiling_data.h`（opc 从 `BEGIN_TILING_DATA_DEF` 自动生成） | opc 报 `redefinition of 'OpNameTilingData'` |
    | `op_kernel/<op>.h` **不得** `#include "<op>_tiling_data.h"`（会把你不小心遗留的同名手写头拉进来；或 auto-gen 头在 PRECOMPILE 期不可见）。用 **前向声明** `struct OpNameTilingData;`，字段访问放在 `.cpp` 经 `GET_TILING_DATA_WITH_STRUCT` 展开后进行 | PRECOMPILE 期 `fatal error: 'OpNameTilingData' file not found`；或方法签名引用不完整类型编译失败 |
    | **不得**在 kernel `.cpp` 的 `__global__` 函数体里写 `REGISTER_TILING_DEFAULT(OpNameTilingData)`（其非 DBG 展开为 `TILING_STRUCT_SECTION_INIT` 含 `sizeof(T)`，要求完整类型，而前向声明下类型不完整）。`GET_TILING_DATA_WITH_STRUCT` 一个宏就够。仅 CANN 开源仓类型的算子（含手写 `op_kernel/<op>_tiling.h` 提供完整 plain C++ class）才能配合 `REGISTER_TILING_DEFAULT` | 编译期 `invalid application of 'sizeof' to an incomplete type` |
    | `SetTilingKey(v)` 的 v 在 `ASCENDC_TPL_SEL` 声明范围内 | 运行期 361001 `BinaryGetFunctionByEntry failed, funcEntry=v` |

**#S13. TBuf / TQue 初始化完整性**：所有 `TBuf` 在调用 `.Get<T>()` 前，必须先经 `pipe.InitBuffer(buf, bytes)` / `pipe->InitBuffer(buf, bytes)` / `pipe_->InitBuffer(buf, bytes)` 初始化；所有 `TQue` 在调用 `.AllocTensor<T>()` 前，必须先经 `InitBuffer(queue, num, bytes)` 初始化。`bytes` 必须覆盖后续最大访问范围：`TBuf.Get<T>(N)` 需满足 `bytes >= AlignUp(N * sizeof(T), 32)`；`TQue.AllocTensor<T>()` 需覆盖单份 tile，DoubleBuffer 时按 `num` 计入 UB 预算。若 `InitBuffer` 位于条件分支内，所有 `.Get()` / `.AllocTensor()` 使用路径必须受同等条件保护。违反后可能编译通过，但运行期出现 AICORE error、随机值、NaN、全 0 或偶发精度失败。

**#S14. API 临时空间必须预留**：Reduce / Transpose / Gather 等 API 如需要 `tmpBuffer`、offset buffer 或框架自动临时空间，必须按 API 文档计算并用 `InitBuffer` 显式预留；使用 `tmpBuf.Get<T>()` 前必须能追溯到对应 `InitBuffer(tmpBuf, bytes)`。遗漏临时空间常表现为运行期错误、UB 越界、随机值或精度异常。

---

## 相关扫描工具

- **代码生成期扫描**：`op-code-gen` SKILL.md 的「静态检查表 + 沉默故障扫描」章节
- **精度失败期扫描**：`op-compile-debug` SKILL.md 的「精度失败 → 对照硬约束逐条命中」流程
- **精度症状定位**：`precision_debug.md`（同目录）
