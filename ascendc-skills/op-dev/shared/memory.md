# 通用记忆

> 算子设计与开发的通用知识速查表。基于官方编程指南（CANN 社区版 9.0.0-beta.1）。
> 需要完整代码时查 `code_patterns.md`，需要决策指导时查 `experience.md`。

## 目录

- 算子类型
- 文件结构
- Tiling 策略设计
- 核函数设计
- 调试方法

---

## 算子类型

| 类型 | Kernel 入口 | 核心宏/API |
|------|------------|-----------|
| Vector | `template <uint32_t ...> __global__ __aicore__` | GET_TILING_DATA_WITH_STRUCT + if constexpr |
| Cube | `template <uint32_t ...> __global__ __aicore__` + KERNEL_TYPE_AIC_ONLY | GET_TILING_DATA_WITH_STRUCT + if constexpr + REGIST_MATMUL_OBJ |
| MIX | `template <uint32_t ...> __global__ __aicore__` + KERNEL_TYPE_MIX_AIC_1_2 | 同 Cube + `fusion_subtype` 路由；可为 `VECIN + GetTensorC` epilogue、GM workspace pipeline、或双 BMM/Attention |

> ⚠️ kernel `.cpp` **不得**写 `REGISTER_TILING_DEFAULT(OpNameTilingData)`（展开含 sizeof，与前向声明冲突）。`GET_TILING_DATA_WITH_STRUCT` 一个宏够。

## 文件结构

> 文件组织服务于算子需求，根据复杂度自由组织，按需拆分或合并。infershape 保留不省略。

### 组织原则

- op_host 核心为 `_tiling.h`（TilingData 定义，`BEGIN_TILING_DATA_DEF` 宏）+ `.cpp`（tiling + def + infershape），复杂时可拆分为独立文件
- **按需增加辅助 .h 文件**（common.h、tiling_base.h 等）
- 不绑定固定文件数量
- TilingData 头文件（`[op_name]_tiling.h`）放在 **op_host/** 目录

### 文件命名规则

**所有文件必须以算子名（snake_case）为前缀**：

```
op_host/
├── [op_name]_tiling.h          # TilingData 结构定义
├── [op_name]_tiling.cpp        # Tiling 实现
├── [op_name]_def.cpp           # 算子定义（OpDef + OP_ADD）
└── [op_name]_infershape.cpp    # InferShape + InferDataType

op_kernel/
├── [op_name].cpp               # Kernel 入口
└── [op_name].h                 # Kernel 类定义
# 注意：op_kernel/ 下不放 tiling.h，Kernel 通过 GET_TILING_DATA 宏获取 tiling 数据
```

### Vector 算子

**op_host/**:
- `[op_name]_tiling.h`：TilingData 定义（`BEGIN_TILING_DATA_DEF` + `REGISTER_TILING_DATA_CLASS`）
- `[op_name]_tiling.cpp`：Tiling 实现（SaveToBuffer + SetBlockDim + SetTilingKey）
- `[op_name]_def.cpp`：OpDef + OpAICoreConfig + OP_ADD
- `[op_name]_infershape.cpp`：InferShape + InferDataType

**op_kernel/**:
- `[op_name]_tiling_key.h`：`ASCENDC_TPL_ARGS_DECL` + `ASCENDC_TPL_SEL`（TPL 声明）
- `[op_name].h`：Kernel 类定义（`namespace Ns[OpName]`），对 TilingData 用**前向声明** `struct [OpName]TilingData;`
- `[op_name].cpp`（入口）：`template <uint32_t ...> __global__ __aicore__ void [op_name](...)` + `GET_TILING_DATA_WITH_STRUCT` + `if constexpr` 分派
- ⚠️ 不要手写 `[op_name]_tiling_data.h`，opc 从 `BEGIN_TILING_DATA_DEF` 自动生成

### Cube 算子

**与 Vector 的关键差异**:
- 入口改为 `extern "C"` + `KERNEL_TYPE_AIC_ONLY` + `GET_TILING_DATA` + `TILING_KEY_IS` + `REGIST_MATMUL_OBJ`
- 类定义增加 `#include "lib/matmul_intf.h"`、MatmulType 声明
- TilingData 嵌入 `TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, mmTiling)`
- Host Tiling 用 `MultiCoreMatmulTiling`，workspace = `GetLibApiWorkSpaceSize()` + `mmTiling.GetWorkspaceSize()`

### MIX 算子

**在 Cube 基础上**:
- 入口改为 `KERNEL_TYPE_MIX_AIC_1_2`
- 必须在设计中写 `fusion_subtype`，并按 `mix_fusion_patterns.md` 选路线
- 单 MatMul epilogue 默认优先 `SetCType(TPosition::VECIN)` + `Iterate` + `GetTensorC` + Vector 后处理；若全量测试证明 tail、宽 N、多 tile 下 C tile local 布局不稳定，允许按 `mix_fusion_patterns.md` 回退到 `SetCType(TPosition::GM)` + `IterateAll` + `DataCopyPad` epilogue
- 双 MatMul / Attention 常用 GM workspace ping-pong + `SyncAll()` / `HardEvent` / pipeline 同步

### 复杂算子（双 MatMul 级）

文件结构灵活组织，按需拆分，典型示例：

```
op_kernel/
├── [op_name].cpp            ← Kernel 入口
├── [op_name]_impl.h         ← 核心实现类
└── [op_name]_common.h       ← 公共工具（可选）

op_host/
├── [op_name].cpp            ← OpDef + TilingFunc（可合并或分离）
├── [op_name]_tiling.h       ← TilingData 定义
├── tiling_base.h            ← Tiling 计算类（可选）
└── tiling_type.h            ← 辅助类型（可选）
```

| 方面 | 简单 Cube | 复杂算子 |
|------|----------|---------|
| TilingData | 单个 TCubeTiling | 嵌套多个 TCubeTiling + 子结构 |
| MatMul 注册 | `REGIST_MATMUL_OBJ(pipe, ws, mm, tiling)` | `REGIST_MATMUL_OBJ(pipe, ws, mm1, t1, mm2, t2)` |
| Host Tiling | `MultiCoreMatmulTiling` | `MatmulApiTiling`（自行管理多核） |
| Workspace | 系统 + 单 MatMul | 系统 + 双 MatMul ping-pong + 中间结果 |

## Tiling 策略设计

### Tiling 设计 4 要素（所有算子必须逐项完成）

**要素 1：多核切分**
- [ ] 总任务量按哪个维度切分
- [ ] 每个 AI Core 处理的任务量
- [ ] 使用核数 = min(总任务量, 可用核数)

**要素 2：UB 切分**
- [ ] 单次处理的数据量
- [ ] 是否需要分 chunk 处理（数据超 UB 容量时）
- [ ] chunk 大小计算公式

**要素 3：Buffer 规划**
- [ ] Buffer 列表（inQueue/outQueue/tmpBuf/workBuf）及用途
- [ ] 各 Buffer 大小公式（字节数）
- [ ] 总 UB 使用量 ≤ 192KB（含 Double Buffer ×2、MatMul 内部预留 ~16KB）

**要素 4：分支覆盖**
- [ ] 数据类型分支（FP32/FP16/BF16/INT8）
- [ ] Shape 大小分支（大 shape/小 shape 阈值）
- [ ] 对齐分支（32B 对齐/非对齐）
- [ ] 边界情况（最小值/最大值/特殊值 NaN/Inf/±0）

### TilingData 定义

- 头文件 `[op_name]_tiling.h` 放在 **op_host/** 目录
- 使用 `BEGIN_TILING_DATA_DEF` / `TILING_DATA_FIELD_DEF` / `END_TILING_DATA_DEF` + `REGISTER_TILING_DATA_CLASS`
- 赋值用 `set_xxx()`，Host 侧必须 `SaveToBuffer` + `GetRawTilingData()` + `SetDataSize`
- 支持结构体嵌套（`TILING_DATA_FIELD_DEF_STRUCT`）
- Kernel 侧用 `GET_TILING_DATA(td, tiling)` 获取

### 分核与 BlockDim

blockDim 规定核函数在几个核上执行（逻辑核概念，范围 [1, 65535]）：

| 模式 | blockDim 设置 | 获取核数 API |
|------|-------------|-------------|
| 仅 Vector 计算 | 设为 Vector 核数 | GetCoreNumAiv() |
| 仅 Cube 计算 | 设为 Cube 核数 | GetCoreNumAic() |
| Vector/Cube 融合（MIX） | 设为组合数（2 AIV + 1 AIC = 1 组合） | GetCoreNumAic() |

- SetBlockDim 必须精确：只启动有工作的核数，避免空闲 core 导致 SyncAll hang
- 必须调 SetBlockDim + SetTilingKey

### 数据对齐（220x 架构）

| 存储单元 | 对齐要求 |
|---------|---------|
| Unified Buffer (UB) | 32Byte |
| L1 Buffer | 32Byte |
| L0A Buffer | 512Byte |
| L0B Buffer | 512Byte |
| L0C Buffer | 64Byte |
| BiasTable Buffer | 64Byte |
| Fixpipe Buffer | 64Byte |

- 搬运到 UB 的数据按 DataBlock 对齐
- 搬运到 L0A/L0B 按分形大小对齐，不足 1 个分形会异常

### UB 与 Buffer

- UB buffer 大小在 Host Tiling 侧计算：GetCoreMemSize 获取 UB 总量 → 减去固定 buffer → 除以 buffer 数量 → 对齐 → 取 min(计算值, 实际数据量) → 通过 TilingData 传给 Kernel
- buffer 大小**固定**不依赖 shape
- MatMul 内部也占 UB，总分配留余量（~16KB）

### Workspace

- 通过 `GetWorkspaceSizes` 设置 workspace 大小（即使为 0 也应设置）
- GM workspace 每核独立区域，需要 ping-pong 的分配 2 份
- 总 workspace = 每核占用 × 核数 + 系统预留（GetLibApiWorkSpaceSize）

### TilingKey（TPL 方式，硬约束 #S12）

- 用于区分不同 kernel 实现分支，编译期分派减少 icache miss 和 scalar 耗时
- `op_kernel/<op>_tiling_key.h` 用 `ASCENDC_TPL_ARGS_DECL` + `ASCENDC_TPL_SEL` 声明各维度 + 要生成的 entry 组合
- `op_kernel/<op>.cpp` 入口为 `template <uint32_t ...> __global__ __aicore__`，用 `if constexpr` 编译期分派
- Host 侧 `context->SetTilingKey(N)`，N 必须在 `ASCENDC_TPL_SEL` 声明范围内
- 多维按 `ASCENDC_TPL_ARGS_DECL` 声明顺序左移 bit 宽度拼位（或用 `GET_TPL_TILING_KEY(...)`）
- 违反 → 运行期 361001 `BinaryGetFunctionByEntry failed, funcEntry=N`
- 完整示例见 `code_patterns.md` 模式 1

### Host 侧 Tiling 要点

- Tiling 函数签名：`static ge::graphStatus TilingFunc(gert::TilingContext *context)`
- 返回值必须是 `ge::GRAPH_SUCCESS` 或 `ge::GRAPH_FAILED`
- def.cpp：OpAICoreConfig + ExtendCfgInfo("opFile.value", "[op_name]")
- infershape.cpp：IMPL_OP_INFERSHAPE 独立注册，namespace `ops`
- GetCoreMemSize 获取 UB/L1/L0C 大小

## 核函数设计

### 核函数签名规则

- 使用 `__global__ __aicore__` 函数类型限定符
- 指针入参用 `__gm__` 限定符，建议统一用 `GM_ADDR` 宏（`__gm__ uint8_t*`）
- 返回类型必须为 void
- 仅支持指针或 C/C++ 内置数据类型作为入参

### 编程范式（TPipe + TQue）

**矢量编程范式**：CopyIn → Compute → CopyOut，三个阶段通过 TQue 通信
- TPipe 统一管理内存和事件资源
- `InitBuffer(que, 2, size)` 开启 DoubleBuffer 实现流水并行
- AllocTensor 分配 → EnQue 入队 → DeQue 出队 → FreeTensor 回收
- TBuf：仅用于计算中间变量（VECCALC），不能做 DMA 操作

**矩阵编程范式**：**必须使用 Matmul 高阶 API（`matmul::Matmul`），禁止用标量计算或手写循环实现矩阵乘**
- CopyIn: SetTensorA/SetTensorB/SetBias
- Compute: Iterate/IterateAll（IterateAll 后**必须** WaitIterateAll + End 才能访问结果）
- CopyOut: GetTensorC
- 单 MatMul 用 `MultiCoreMatmulTiling`（自动多核），多 MatMul 用 `MatmulApiTiling`（手动分核）
- 注册：`REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.mmTiling)`

**融合编程范式（MIX）**：
- 单 MatMul epilogue 快路径：Cube `Iterate` → `GetTensorC` 得到 LocalTensor → Vector epilogue → CopyOut
- 单 MatMul epilogue 正确性回退：Cube `IterateAll` 写 GM → 等待 MatMul 输出可见 → Vector 用 `DataCopyPad` 分块读回/处理/写出；回退原因必须记录
- 多阶段 pipeline：Cube stage → GM workspace / LocalTensor 交接 → Vector stage → 下一 Cube/Vector stage；同步用 `SyncAll`、CrossCore 或 HardEvent，必须成对

### 同步控制（220x 架构）

**核内同步**：
- EventID 通过 AllocEventID（需释放）或 FetchEventID（不需释放）获取
- SetFlag 和 WaitFlag 必须成对使用，模板参数和事件 ID 必须完全一致
- 不允许连续设置同一个 EventID
- 不建议手动插入 TEventID 6 和 7（系统预留）

**核间同步**（AIC/AIV 之间）：
- 模式 0：所有 AIC 核间 或 所有 AIV 核间同步
- 模式 1：AI Core 内部 AIV 核之间同步
- 模式 2：AI Core 内部 AIC 与 AIV 之间同步
- CrossCoreSetFlag/WaitFlag 配合使用，flagId 范围 0-10，计数器最多 15 次
- 不允许连续设置同一个 flagId
- 不与 Matmul 高阶 API 同时使用（有 flagId 冲突风险）

### Kernel 侧要点

- Kernel 侧用 `GET_TILING_DATA(td, tiling)` 宏获取 TilingData
- 类在 `namespace Ns[OpName]` 中
- TilingData 以 const 指针传入 Init
- **Kernel 侧尽量避免标量计算**（Scalar pipeline 极慢，是性能最常见的瓶颈之一）→ 能在 Host Tiling 预计算的移到 Host 侧，Kernel 侧使用基础 API 或高阶 API 替代
- uint32_t 需先转 int32_t 再参与其他类型运算
- `pipe_barrier(PIPE_ALL)` 阻塞所有流水线 → 使用精确 barrier：`PIPE_MTE2`、`PIPE_MTE3`、`PIPE_V`

## 混合精度规则

- FP16/BF16 输入算子：内部关键计算升至 FP32，最终输出再 Cast 回原精度
- Cast RoundMode：half→float 用 `CAST_NONE`，float→half 用 `CAST_ROUND`
- ReduceSum/ReduceMax 等归约操作：使用 FP32 累加器，避免 FP16 误差累积
- exp(x) 溢出保护：Softmax 先减 max 再 exp（`exp(x - max)` 而非 `exp(x)`）
- log(x) 保护：添加 epsilon 防止 `log(0)`（如 `log(x + 1e-10)`）
- 大数吃小数：累加大量小值时先排序或分组，避免精度丢失

## 调试方法

- `AscendC::PRINTF("msg=%d\n", val)` — 标量打印
- `AscendC::DumpTensor(tensor, offset, count)` — Tensor dump
- msDebug 交互式调试

---

## 高阶API性能对比规则

**强制要求**：算子功能实现时，若存在对应高阶API接口，必须进行性能对比。

### 执行流程

1. **实现自定义算子**：不使用高阶API，按设计文档实现底层逻辑
2. **获取高阶API性能**：
   - PyTorch: `torch.nn.functional.xxx` 或 `torch.xxx`
   - AscendC高阶API: `ascendc::ReduceSum` / `ascendc::Softmax` 等
3. **性能采集**：
   - 自定义算子：`msprof op` → Task Duration(us)
   - 高阶API：aclnn调用或torch算子 + msprof
4. **输出到 compare.md**：
   ```markdown
   # <OpName> 性能对比报告

   ## 测试配置
   - Shape: [N, M, K]
   - Dtype: float32/float16
   - Device: Ascend910B3

   ## 性能数据

   | 模式 | Task Duration(us) | 说明 |
   |------|------------------|------|
   | 自定义算子 | XX.X | 底层实现 |
   | 高阶API | YY.Y | torch.nn/ascendc::xxx |

   ## 结论
   - 性能差异: XX.X vs YY.Y (提升/持平/下降)
   - 原因分析: ...
   ```

### 常见高阶API映射

| 自定义算子 | 高阶API |
|-----------|---------|
| L1Loss | `torch.nn.L1Loss` |
| Softmax | `ascendc::SoftmaxFlashV2` / `torch.nn.functional.softmax` |
| LayerNorm | `torch.nn.LayerNorm` |
| MatMul | `ascendc::matmul::Matmul` |
| ReduceSum | `ascendc::ReduceSum` |

### 适用场景

- **必须对比**：算子有明确的高阶API对应
- **可选对比**：算子为组合逻辑，无单一高阶API
- **不对比**：算子为全新功能，无任何参考实现

## GetValue限制（重要）

**AscendC框架限制**：`LocalTensor.GetValue()` 在NPU kernel中**不可用**。

### 问题表现

- GetValue在NPU执行时返回0，无法读取UB数据
- SetValue可写入，但后续GetValue读取返回0
- 这是编译器/运行时的限制，不是代码bug
- 官方文档未明确说明，但实测证实（CustomL1Loss reduction=1/2验证）

### 正确替代方案

**归约操作**：
- 使用高阶API：`WholeReduceSum` / `ReduceSum` / `WholeReduceMax`
- API直接输出到LocalTensor，无需中间GetValue
- 结果通过`DataCopy(dstGm, srcUb, count)`写到GlobalTensor

**示例**（错误 vs 正确）：
```cpp
// ❌ 错误：GetValue返回0
LocalTensor<float> sumUb = reduceBuf.Get<float>();
ReduceSum(sumUb[0], srcUb, tmpBuf, count);
float sum = sumUb.GetValue(0); // 返回0！

// ✅ 正确：直接DataCopy输出
LocalTensor<float> sumUb = reduceBuf.Get<float>();
WholeReduceSum<float>(sumUb, srcUb, MASK_PLACEHOLDER, 1, 1, 1, 8);
DataCopy(outGm, sumUb, 8); // 写到GM，Host侧读取
```

### 影响范围

- 所有需要scalar读取UB数据的场景
- 归约模式（sum/mean/max/min）
- 需要条件分支基于计算结果的场景

### 历史案例

- **CustomL1Loss reduction=1/2**: GetValue累加返回0 → 改用WholeReduceSum + DataCopy
- **教训**: 避免在NPU kernel中依赖scalar读取UB数据
