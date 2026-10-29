# Codegen Static Checks

Use this reference in op-code-gen Step 6 after code generation and before reviewer self-check.

## 目录

- [Host 侧检查](#host-侧检查)
- [Kernel 侧检查](#kernel-侧检查)
- [沉默 / 隐性故障扫描](#沉默--隐性故障扫描)

## Host 侧检查

逐项扫描生成的 host 代码。判定条件成立时，按动作修正后重扫。

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| SetBlockDim | Tiling 函数缺 `SetBlockDim` | 按家族补齐：Vector / 多核 Cube 用动态核数；单核 Cube 用 `context->SetBlockDim(1)` |
| TilingData 序列化 | 标准 TPL 路径缺 `SaveToBuffer` + `SetDataSize`；或 Cube sample-style 路径仍调用 `SaveToBuffer` | 标准路径添加；Cube sample-style 改用 `context->GetTilingData<T>()` |
| 返回值 | Tiling 函数未返回 `ge::GRAPH_SUCCESS`/`GRAPH_FAILED` | 修正 |
| OP_ADD 注册 | def.cpp 缺 `OP_ADD(OpName)` | 添加 |
| 多 SoC 展开一致 | `def.cpp` 的 `AddConfig` 条数 != `target_soc_shorts` 长度；或 CMakeLists `SUPPORT_COMPUTE_UNIT` 值不完全匹配 | 按 `target_soc_shorts` 重新展开（见 SKILL.md Step 3.5） |
| `.run` 包命名 | CMakeLists 仍会生成 `custom_opp_${SYSTEM_INFO}.run`，或未配置 `<op_snake>_opp_${SYSTEM_INFO}.run` | 修正 CPack / `npu_op_package` 配置；Add 必须生成 `add_opp_ubuntu_aarch64.run` 这类算子独立包名 |
| DataType/Format 一致 | Input/Output 两列表长度不一致 | 对齐 |
| Workspace 设置 | 缺 `GetWorkspaceSizes` | 添加 |
| Tiling 函数签名 | 非 `static ge::graphStatus TilingFunc(gert::TilingContext *context)` | 修正 |
| namespace | Tiling 不在 `namespace optiling` / OpDef 不在 `namespace ops` | 修正 |
| 多核并行 | 声称多核实现但 `blockDim` 硬编码 1，或未按家族使用 `GetCoreNumAiv/Aic()` / `SetDim(...)` | Vector 与多核 Cube 改动态分配；单核 Cube 允许 `SetBlockDim(1)` 但需在设计中显式声明 single-core |
| 除零保护 | Host 侧除法 / 取余缺 `if (divisor == 0)` | 添加 |
| 数组越界 | shape 维度访问无边界检查 | 添加校验 |
| 指针保护 | `GetAttrPointer` 返回值未检查就解引用 | 添加空指针检查 |
| 变量初始化 | 类成员变量或局部变量未初始化 | 添加初始化 |
| GM 偏移类型 | 用 int32_t | 改 int64_t |
| 非对齐核数裁剪 | 非对齐场景未按 32B 对齐后的总块数裁剪核数（或核数可为 0） | 改为 `coreNum = min(platformCoreNum, alignBlockNum)` 且 `coreNum >= 1` |
| 非对齐大小核参数 | 非对齐场景缺少 `small/big core` 参数（含 tail）导致尾核覆盖错误 | 在 tiling 中补齐 `smallCoreDataNum`、`bigCoreDataNum`、`tileDataNum`、`tailBlockNum`、`small/bigTailDataNum` |
| UB 预算遗漏 int8 临时缓冲 | int8 路径包含额外 Cast/中间张量，但 `tileDataNum` 计算未计入 | 将临时 TBuf 计入 `ubDataNumber` 后重算 `tileDataNum` |
| 返回值检查 | Host 侧函数返回值被忽略 | 添加返回值校验 |
| 算术溢出保护 | `int32 * int32`、`int32 + int32` 未提升到 int64 存结果；`size_t` 乘法可能绕回 | 先 cast 到 int64/uint64 再算，或用 `__builtin_mul_overflow`；Host 侧涉及 shape 乘积（M*N*K、totalElems 等）尤其注意 |
| TPL / Cube sample-style 入口一致 | 标准路径：1. 存在 `op_kernel/<op>_tiling_key.h` 且含 `ASCENDC_TPL_ARGS_DECL`；2. 不存在 `_tiling_data.h`；3. `op_host/<op>_tiling.h` 用 `BEGIN_TILING_DATA_DEF`；4. kernel `.cpp` 不写 `REGISTER_TILING_DEFAULT`。Cube sample-style：1. 存在 `op_kernel/<op>_tiling.h` raw struct；2. host `tiling.h` include 它；3. kernel `.cpp` 写 `REGISTER_TILING_DEFAULT` + `GET_TILING_DATA`；4. 不依赖模板 entry | 按所选路径补齐，禁止混用 |
| SetTilingKey 值匹配 entry | 标准 TPL 路径：`SetTilingKey` 必须匹配 `ASCENDC_TPL_SEL`。Cube sample-style：`SetTilingKey(1)` 必须匹配 kernel `TILING_KEY_IS(1)` | 对齐；违反可能运行期 361001 |
| 向量切分字段一致性 | `implementation_family=Vector` 但 `tiling_family/tiling_pattern` 缺失，或代码访问了 design_plan 未定义的 tiling 字段 | 回到设计字段补齐，或调整代码仅消费已定义字段 |
| AR row-batch tiling 完整性 | `rowBatchMerge=yes` 但 host 未写入 `rowBatchRows` / tail rows / `rLengthAlign` / UB 预算相关字段，或未约束 `DataCopyPad.blockCount` 与 `repeatTime <= 255` | 补齐 row-batch tiling 字段和 UB 方程；若无法满足，改为 `rowBatchMerge=no` 并写明原因 |
| Side input 常驻设计一致性 | `sideInputResident=yes` 但 host 未记录常驻输入列表、对齐长度、bytes 或每 core 读取策略 | 补齐常驻输入 tiling/report 字段；若 input 随 row 变化或 UB 不足，改为 `sideInputResident=no` 并说明 |
| MIX 融合字段一致性 | `implementation_family=MIX` 但缺 `fusion_subtype`，或 host/kernel 未体现设计中的 MatMul 清单、C/V 交接方式、workspace 布局、同步点 | 回到设计补齐，或按 `../../op-dev/shared/mix_fusion_patterns.md` 重写对应路径 |
| MIX MatMul TPosition 对齐 | host `SetCType/SetAType/SetBType/SetBiasType` 与 kernel `MatmulType` 的 `TPosition`/format/dtype/transpose 不一致；单 MatMul epilogue 快路径未同时使用 host `SetCType(TPosition::VECIN)` 和 kernel `MatmulType<TPosition::VECIN,...>`；GM fallback 未同时使用 host `SetCType(TPosition::GM)` 和 kernel `MatmulType<TPosition::GM,...>` | 同步修改 host tiling 与 kernel MatmulType；只改一侧视为 FAIL |
| MIX 多 MatMul tiling 完整性 | TilingData 中 `TCubeTiling` 数量与 `REGIST_MATMUL_OBJ` 注册数量不一致，或某个 MatMul host `GetTiling` 未写入 | 补齐每个 MatMul 的 host `GetTiling`、TilingData 字段和 kernel 注册 |
| MIX workspace 公式 | design_plan 声明 GM workspace ping-pong，但 host `GetWorkspaceSizes` 缺公式或 kernel workspace offset 与公式不一致 | 按每核布局、ping-pong 倍数、对齐单位和 blockDim/核数重算 |

## Kernel 侧检查

逐项扫描生成的 kernel 代码。判定条件成立时，按动作修正后重扫。

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| 函数签名 | 缺 `__global__ __aicore__` 或入参顺序非（输入→输出→workspace→tiling） | 修正 |
| GM_ADDR | 指针入参未用 `GM_ADDR` 宏 | 替换 |
| GET_TILING_DATA | 缺调用 | 添加 |
| REGISTER_TILING | 缺 `REGISTER_TILING_DATA_CLASS` 注册 | 添加 |
| 同步配对 | SetFlag 无配对 WaitFlag 或模板参数不一致 | 修正 |
| PIPE_ALL | 用了 `pipe_barrier(PIPE_ALL)` | 改精确 barrier（PIPE_MTE2/MTE3/V） |
| namespace | Kernel 类未在 `namespace Ns<OpName>` | 添加 |
| Tiling 头文件 | `<op_name>_tiling.h` 不在 op_host/ | 移位 |
| 非对齐大小核偏移修正 | 小核 `globalBufferIndex` 未减去大小核差值，导致核间数据重叠/跳段 | 按 `globalBufferIndex -= (bigCoreDataNum - smallCoreDataNum) * (blockIdx - tailBlockNum)` 修正 |
| 非对齐尾 tile 处理 | 每轮都按 `tileDataNum` 处理，最后一块未切换到 `tailDataNum` | 在最后一轮切换 `processDataNum = tailDataNum` |
| 非对齐搬运 API | 非对齐数据仍使用 `DataCopy` | 改为 `DataCopyPad`（并补齐 `blockLen/stride/pad` 参数） |
| int8 计算路径缺失 | int8 直接走普通 Add 路径，未做中间类型提升 | 增加 int8 专用路径（中间提升 + 回写），避免精度/溢出异常 |
| std:: 数学函数 | kernel 中使用 `std::min/max/abs/sqrt/exp/log` | 改为 AscendC API（`Min/Max/Abs/Sqrt/Exp/Ln` 等） |
| repeatTime 溢出 | 高维切分 API 的 `repeatTime > 255` | 拆分为多批次下发，单批 `<=255` |
| Compare 对齐不足 | Compare 输入长度非 256B 整数倍 | 先做 padding 后再 Compare |
| TBuf 初始化完整性 | 存在 `buf.Get<T>(...)`，但可达路径上找不到 `pipe.InitBuffer(buf, ...)` / `pipe->InitBuffer(buf, ...)` / `pipe_->InitBuffer(buf, ...)` | 为该 `TBuf` 补 `InitBuffer`；按最大访问元素数和 dtype 计算 bytes，并计入 UB 预算 |
| TQue 初始化完整性 | 存在 `queue.AllocTensor<T>()`，但找不到 `InitBuffer(queue, ...)` | 补队列初始化；若开启 DoubleBuffer 用 `InitBuffer(queue, 2, bytes)`，并按 `num` 计入 UB 预算 |
| Init 条件一致性 | `InitBuffer` 在条件分支内，但 `.Get()` / `.AllocTensor()` 不受同等条件保护 | 移动初始化或增加 early return，使初始化路径和使用路径一致 |
| API 临时空间预留 | Reduce / Transpose / Gather 等 API 使用 tmpBuffer / offset buffer，但未 `InitBuffer` 或大小无法证明 | 按 API reference 计算 tmp size 并补入 UB 规划；更新 `codegen_review.md` 证据表 |
| Reduction full-load 重复读 x | `rowResidentFastPath=yes`，但 kernel 中 reduce 阶段和 output 阶段分别从 GM 读取同一行主输入 | 改为 row-resident fast path：`CopyInRow` 一次搬入 x/side inputs，reduce 后复用 UB 中 `xLocal`/`xFp32` 计算输出；只有 fallback path 允许二次读取 |
| Reduction full-load fast path 未瘦身 | `rowResidentFastPath=yes`，但 fast path 与 fallback 共用同一个通用类 / `template<bool ROW_RESIDENT>`，或 fast-path TilingData 含分发、诊断、fallback 字段 | 拆成独立 full-load fast class / entry 与 fallback class / entry；精简 fast-path TilingData；hot path 使用局部变量并在 `codegen_review.md` 留证据 |
| AR row-batch 未落实 | `rowBatchMerge=yes`，但 kernel 仍每行一次 CopyIn，或 `DataCopyPad.blockCount` 恒为 1，或 UB 行 offset 用了 `rLength` | 改为多行 `DataCopyPad` CopyIn；UB offset 用 `rLengthAlign`；逐行 reduce 的 `count` 仍用有效 `rLength`；CopyOut 按真实输出布局规划 |
| Side input 常驻未落实 | `sideInputResident=yes`，但 `weight/gamma/beta/scale/bias` 在每行循环内重复从 GM 搬入 | 在 core 主循环前用 `TQue` CopyIn 常驻输入一次，`EnQue/DeQue` 后保留 LocalTensor 并在所有 row/rowBatch 中复用；若语义不能复用，回到设计修改 |
| UB bank conflict 优化破坏长度纪律 | 为规避 bank conflict 调整 padding/stride 后，`DataCopyPad.blockLen`、Reduce `count` 或 CopyOut 有效长度使用了 padding 后长度 | 恢复有效长度 / 对齐长度分离；重新核对 UB 预算和 stride 单位 |
| MIX `GetTensorC` 同步 | 使用 `GetTensorC` 消费 MatMul C，但 `Iterate`/`GetTensorC` 同步模板参数与等待点不成链；异步路径缺 `WaitIterateAll` / `WaitGetTensorC` | 按 `matmul_advanced_api.md` 补齐同步；同步路径直接用 `<true>`，异步路径显式等待 |
| MIX GM fallback 可见性 | 单 MatMul epilogue GM fallback 中，`IterateAll(cGm)` 后 Vector 立即 `DataCopyPad` 读 C，但缺 `WaitIterateAll`、MTE3/V 可见性同步或等价等待；或 CopyIn/CopyOut 一端仍用裸 `DataCopy` 处理非对齐 tail | 补齐 MatMul 输出可见性等待；GM↔UB 双向统一 `DataCopyPad`，按 `mUse/nUse/rowStride` 处理 tail |
| MIX Softmax ShapeInfo | `SoftmaxFlashV2` 输入、sum、max、exp tensor 缺 `SetShapeInfo`，或 Softmax tiling shape 与实际输入 shape 不一致 | 补 `ShapeInfo` / 原始 shape，并同步 host `SoftMaxTiling` |
| MIX HardEvent 生命周期 | `AllocEventID` 后未 `ReleaseEventID`，或 `SetFlag/WaitFlag` 模板参数/事件 ID 不匹配 | 修正成对关系；`FetchEventID` 不释放，`AllocEventID` 必释放 |

## 沉默 / 隐性故障扫描

读取 `../../op-dev/shared/hard-constraints.md` 逐条对照：

- [ ] grep 全文无 `std::` / `malloc` / `GlobalTensor::SetValue` / 处理非对齐数据的 `DataCopy`（约束 #7）
- [ ] grep 全文无 Kernel 内 `for` + `GetValue/SetValue` 的标量循环（约束 #4）
- [ ] 所有高阶 API 调用处 `repeatTime` <= 255 或外层 `for` 已分批（约束 #8）
- [ ] 所有 `DataCopy(ub, gm, ...)` 后有配对 `EnQue` + `DeQue`（约束 #10）
- [ ] FP16 / BF16 输入的归约 / 累加 / 倒数 / Rsqrt / Exp 路径中间值已 `Cast` 到 FP32（约束 #11）
- [ ] 含 Compare / ArgMax / ArgMin 时，源数据 256B 对齐或已用 +/-inf 补齐（约束 #9）
- [ ] TPL / Cube sample-style 入口一致：标准 TPL 路径检查 `tiling_key.h` + `BEGIN_TILING_DATA_DEF` + 无 `REGISTER_TILING_DEFAULT`；Cube sample-style 检查 `op_kernel/*_tiling.h` raw struct + host include + kernel `REGISTER_TILING_DEFAULT` + `GET_TILING_DATA`
- [ ] SetTilingKey 值匹配：标准 TPL 匹配 `ASCENDC_TPL_SEL`；Cube sample-style 匹配 `TILING_KEY_IS(1)`
- [ ] Vector 算子 `tiling_family/tiling_pattern` 与 kernel/host 实际分支一致；非 Vector 不套用向量族规则
- [ ] MIX 算子 `fusion_subtype` 与生成路线一致：单 MatMul epilogue / 双 MatMul / Attention 不混用模板；单 MatMul epilogue 的 `cv_handoff_mode` 与代码中的 C `TPosition` / epilogue 读写路径一致
- [ ] MIX host MatMul tiling 与 kernel `MatmulType` 完全一致，尤其是 `TPosition::VECIN` / `TPosition::GM` 的 C 位置
- [ ] MIX 多 MatMul 的 `TCubeTiling` 字段、host `GetTiling`、kernel `REGIST_MATMUL_OBJ` 数量一致
- [ ] MIX workspace 布局、kernel offset 和 host `GetWorkspaceSizes` 公式一致；Softmax 路线的 `ShapeInfo` 与 `SoftMaxTiling` 一致
- [ ] 对 `reduction + postElementwiseUsesReducedInput + rowResidentFastPath`，主输入每行 GM 读取次数为 1；FP16/BF16 的 `x -> FP32` cast 结果在 reduce/output 阶段复用
- [ ] 对 `reduction + rowResidentFastPath=yes`，full-load fast path 与 fallback 分离，fast-path TilingData 无无关分发/诊断/fallback 字段，hot path 不依赖成员变量反复加载可局部化字段
- [ ] 对 `reduction + ar_full_load + rowBatchMerge=yes`，CopyIn 使用 `DataCopyPad.blockCount=rowsThisBatch`，UB 行偏移使用 `rLengthAlign`，Reduce / elementwise `count` 使用 `rLength`；CopyOut 按真实输出布局处理
- [ ] 对单行搬运 `< minDmaBytes` 但 `rowBatchMerge=no` 的向量归约，`codegen_review.md` 已记录未合并原因；不能静默保留逐行小 DMA
- [ ] 对 `sideInputResident=yes`，side input 每个 core 只搬入一次并跨 row/rowBatch 复用；若每行重复 CopyIn，必须有语义原因
- [ ] 如为规避 UB bank conflict 调整 padding、buffer 起始 offset 或 stride，已重新核对 `DataCopyPad` 有效长度、Reduce `count`、CopyOut tail 和 UB 总预算
- [ ] 每个 `TBuf` 只要出现 `.Get<T>()`，同名 buffer 必须在首次使用前有 `InitBuffer`
- [ ] 每个 `TQue` 只要出现 `.AllocTensor<T>()`，同名 queue 必须在首次使用前有 `InitBuffer`
- [ ] `InitBuffer` 分配字节数覆盖最大 `Get<T>(N)` / `AllocTensor<T>()` 访问范围，并按 32B 对齐计入 UB 预算
- [ ] 条件初始化和条件使用一致：例如 `if (myElems_ > 0) InitBuffer(...)` 时，`Process()` 必须在 `myElems_ == 0` 时 return
- [ ] Reduce / Transpose / Gather 等 API 的 tmpBuffer / offset buffer 已按 reference 要求预留，且 dst/tmp 不非法别名

必须运行轻量扫描脚本；脚本 FAIL 时先修复代码，再继续人工审查控制流和 buffer 大小：

```bash
OP_DEV_SKILL_DIR="<op-dev-skill-dir>"
python3 "$OP_DEV_SKILL_DIR/shared/scripts/check_ascendc_buffer_lifecycle.py" op_kernel
```

任一未过，修复后重扫。全部通过后进入 `codegen_review.md` 的证据驱动自检。
