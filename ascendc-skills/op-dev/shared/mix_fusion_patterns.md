# MIX / C-V 融合模式参考

本文沉淀两个官方样例的可泛化规则：

- `MatmulLeakyReluCustom`：单 MatMul + Vector epilogue，MatMul C 输出直接落到 `VECIN` / LocalTensor 后做激活。
- `FlashAttentionScore`：双 BMM + Softmax + BMM2，host 侧 OOP tiling，kernel 侧 GM workspace ping-pong + 三缓冲流水。

读取时机：

- `op-design` 设计 `implementation_family=MIX` 或用户描述 C/V 融合、MatMul 后处理、Attention/FlashAttention。
- `op-code-gen` 生成 MIX 或 Attention 代码前。
- `op-perf` 分析 MIX 性能瓶颈时。

## 目录

- MIX 子类型
- 单 MatMul + Vector Epilogue
- 双 MatMul / Attention 融合
- BlockDim 与同步
- 生成前检查清单

## 1. MIX 子类型

`design_plan.md` 必须写 `fusion_subtype`，代码生成按它选路线；当 `fusion_subtype=mix_single_matmul_epilogue` 时还必须写 `cv_handoff_mode=vecin_gettensorc|gm_fallback` 和选择依据：

| `fusion_subtype` | 典型公式 | 首选模式 |
|---|---|---|
| `mix_single_matmul_epilogue` | `Y = act(MatMul(A, B) + bias)`、`MatMul + cast/scale/elementwise` | 默认 MatMul C 为 `VECIN`，`Iterate` + `GetTensorC` 取 LocalTensor 后 Vector 处理；验证失败或 UB/语义不满足时 `gm_fallback` |
| `mix_dual_matmul_activation` | `Y = MatMul(act(MatMul(X,W1)), W2)` | 两个 MatMul 对象 + GM workspace 交接 + `SyncAll` 或 pipeline |
| `mix_dual_bmm_softmax` | `O = Softmax(QK^T * scale) V` | Attention 模板：两个 `TCubeTiling` + `SoftMaxTiling` + 三缓冲流水 |
| `mix_pipeline_generic` | 多个 Cube/Vector stage 交替，不能归入上面三类 | 显式 stage DAG + workspace + 同步表，禁止猜测生成 |

缺 `fusion_subtype` 时，`op-code-gen` 必须停止并要求回到 `op-design` 补齐；单 MatMul epilogue 缺 `cv_handoff_mode` 时同样停止。不要把所有 MIX 都套 `attention_template`，也不要把单 MatMul epilogue 当纯 Cube。

## 2. 单 MatMul + Vector Epilogue

适用：MatMul 结果每个 tile 能直接进入 UB 做一次或少数几次 Vector 后处理，例如 LeakyRelu、Relu、Gelu 近似、scale、cast、clamp、bias 后激活。

Host tiling 必填：

- `TilingData` 包含 `TCubeTiling cubeTilingData` 和 epilogue 标量/flag，如 `alpha`、`activationType`、`outDtypeKey`。
- `design_plan.md` / `operator_definition.md` 写明 `cv_handoff_mode=vecin_gettensorc`；若写 `gm_fallback`，按下方 GM 中转回退条件生成，不套本快路径。
- `MatmulApiTiling` 或 `MultiCoreMatmulTiling` 的 `SetCType` 必须使用 `TPosition::VECIN`，dtype 与 kernel `MatmulType` 的 C 类型一致；常见为 fp32 累加输出。
- A/B/Bias 的 `SetAType` / `SetBType` / `SetBiasType`、transpose、dtype、format 必须和 kernel `MatmulType` 完全一致。
- 多核时明确 `SetDim(...)`、`SetBlockDim(...)`、`usedCoreNum`、`singleCoreM/N`、`baseM/baseN`、tail 规则和 GM offset 反算。
- `SetTilingKey` 用于区分 SoC、dtype、是否需要 `SetLocalWorkspace`、epilogue 变体。

Kernel 主链路：

```cpp
Matmul<MatmulType<GM, ND, A>, MatmulType<GM, ND, B>,
       MatmulType<VECIN, ND, C>, MatmulType<GM, ND, Bias>> mm;
REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.cubeTilingData);
pipe.InitBuffer(outQueue, 1, baseM * baseN * sizeof(C));

mm.SetTensorA(aGm[offsetA]);
mm.SetTensorB(bGm[offsetB]);
mm.SetBias(biasGm[offsetBias]);
while (mm.template Iterate<true>()) {
    LocalTensor<C> cLocal = outQueue.AllocTensor<C>();
    mm.template GetTensorC<true>(cLocal, false, true);
    VectorEpilogue(cLocal, cLocal, ...);
    outQueue.EnQue(cLocal);
    outQueue.DeQue<C>();
    DataCopy(cGm[offsetC], cLocal, copyParams);
    outQueue.FreeTensor(cLocal);
}
mm.End();
```

生成护栏：

- `SetCType(TPosition::VECIN, ...)` 与 kernel `MatmulType<TPosition::VECIN,...>` 必须同时出现；只改一侧视为 FAIL。
- `GetTensorC` 取到的 LocalTensor 必须由 `TQue<VECOUT|VECIN, 1>` 或明确的 `TBuf` 管理，`.AllocTensor` / `.Get` 前必须 `InitBuffer`。
- `Iterate<true>` 可以直接消费 `GetTensorC<true>`；若设计选择异步 `Iterate<false>` / `GetTensorC<false>`，必须写明并生成 `WaitIterateAll` / `WaitGetTensorC` 等同步点。
- Vector epilogue 写回 GM 应优先用 stride `DataCopy` / `DataCopyPad`，不得逐元素 `SetValue`。
- 如果 MatMul C tile 无法安全放入 UB，必须切到 workspace 交接模式，不得硬套 `VECIN`。

GM 中转回退条件：

- `VECIN + GetTensorC(LocalTensor)` 是单 MatMul epilogue 首选路径，但不是无条件硬约束。若全量测试暴露 tail、宽 N、多 tile 下的 C tile local 布局或 MatMul Iterate 顺序不稳定，可回退到 `SetCType(TPosition::GM)` + `IterateAll(cGlobal)`。
- 回退后 Vector epilogue 必须独立扫描当前 core 的 C block：用 `DataCopyPad` 从 GM 读回 UB，显式执行 `bias/activation/cast`，再用 `DataCopyPad` 写回 GM。此路径多一次 GM 往返，性能低于理想直连，但正确性优先。
- 触发回退时必须把 `cv_handoff_mode` 更新为 `gm_fallback`，并在 `development_record.md` / `optimization_report.md` 记录失败 case 类型和原因，避免 op-perf 后续反复把同一不稳定 `GetTensorC` 直连优化重新应用。

## 3. 双 MatMul / Attention 融合

适用：BMM1 结果需要 Softmax/激活后作为 BMM2 输入，或两个 MatMul 中间有较大 Vector 阶段。

Host tiling 推荐 OOP 化，阶段固定为：

1. `GetShapeAttrsInfo`：解析 B/S/H/N/G/D 等输入和 attr，写 `InputParams`。
2. `GetPlatformInfo`：读取 `aivNum`、`aicNum`、UB/L1/L0C。
3. `DoOpTiling`：计算 `s1BaseSize`、`s2BaseSize`、`dBasicBlock`、`nRatio`、`totalSize`、`splitFactorSize`。
4. `DoLibApiTiling`：分别生成 `bmm1TilingData`、`bmm2TilingData`，Attention 还生成 `SoftMaxTiling`。
5. `GetWorkspaceSize`：按每核 ping-pong 区域乘 `aivNum` 或实际使用核数，再加系统/保留空间。
6. `PostTiling`：`SetDataSize`、`SetBlockDim(CalcTschBlockDim(actualUsedAivNum,aicNum,aivNum))`、`SetTilingKey`。

TilingData 结构推荐：

```cpp
BEGIN_TILING_DATA_DEF(OpTilingData)
    TILING_DATA_FIELD_DEF_STRUCT(InputParams, inputParams);
    TILING_DATA_FIELD_DEF_STRUCT(MultiCoreParams, multiCoreParams);
    TILING_DATA_FIELD_DEF_STRUCT(CoreParams, coreParams);
    TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, bmm1TilingData);
    TILING_DATA_FIELD_DEF_STRUCT(TCubeTiling, bmm2TilingData);
    TILING_DATA_FIELD_DEF_STRUCT(SoftMaxTiling, softmaxTilingData);
END_TILING_DATA_DEF;
```

Kernel 入口固定要点：

- 文件作用域声明 `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_MIX_AIC_1_2)`，再进入 templated kernel。
- `GET_TILING_DATA_WITH_STRUCT` 后取 `&tilingData.bmm1TilingData` / `&tilingData.bmm2TilingData`。
- 一次 `REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), bmm1, bmm1Tiling, bmm2, bmm2Tiling)` 注册多个 MatMul 对象。
- `GetUserWorkspace(workspace)` 只用于用户 workspace；MatMul 系统 workspace 用 `GetSysWorkSpacePtr()`。

Kernel 流水推荐：

```text
task i:     launch BMM1(i)
task i-1:   wait BMM1 -> Vec1(scale/softmax/cast) -> launch BMM2(i-1)
task i-2:   wait BMM2 -> Vec2(accumulate/div/cast/copyout)
```

三缓冲实现要点：

- `StageInfo[3]` 保存 taskId、ping-pong index、tail、offset、loopCount。
- 外层任务线性空间按 `B * N2 * G * S1Outer` 等维度展开，kernel 侧用除法/取余反算轴。
- 循环多跑 `+2` 轮 flush pipeline。
- GM workspace 至少包含 BMM1 输出双缓冲、Vec1 输出复用区、BMM2 输出双缓冲；D 大时额外 Vec2 双缓冲。
- `WaitIterateAll` + `End` 必须在消费 BMM 结果前执行。
- `HardEvent` 的 `SetFlag/WaitFlag` 必须成对；`AllocEventID` 获取的事件必须释放，`FetchEventID` 不释放。

Attention / Softmax 专项：

- `SoftMaxTiling` 的 shape 必须与实际 `SoftmaxFlashV2` 输入 shape 一致。
- 调 `SoftmaxFlashV2` 前必须给输入、sum、max、exp tensor 设置 `ShapeInfo` 和原始 shape；缺失视为 FAIL。
- 非对齐 `s2` / `d` 必须用 `DataCopyPad`，并明确右 padding 和补零策略。
- FP16/BF16 输入时，Softmax、累积、除法等关键路径用 FP32 中间结果，最终输出再 cast。

## 4. BlockDim 与同步

MIX 的 `SetBlockDim` 不能简单套纯 Cube 或纯 Vector：

- 单 MatMul epilogue：按实际 MatMul tiling 和目标 SoC 设置。分离架构上常见做法是 `SetDim(aivNum)` 配给 MatMul tiling，`SetBlockDim(aicNum)` 启动组合；具体以设计中的 C/V 交接方式为准。
- 双 BMM/Attention：以 AIV 任务数为主计算 `actualUsedAivNum`，再用 `CalcTschBlockDim(actualUsedAivNum, aicNum, aivNum)` 折算 TSch blockDim，避免空核参与同步。
- 任何 `SyncAll` / CrossCore / HardEvent 同步路径都必须证明所有参与 block 会到达同一同步点；空核 early return 必须发生在同步域外，或同步前后对称。

## 5. 生成前检查清单

- [ ] `fusion_subtype` 已填写并能映射到唯一生成路线。
- [ ] `mix_single_matmul_epilogue` 已填写 `cv_handoff_mode=vecin_gettensorc|gm_fallback` 和选择依据。
- [ ] MatMul 数量、每个 MatMul 的 A/B/C/Bias `TPosition`、format、dtype、transpose 已列出。
- [ ] Host `SetAType/SetBType/SetCType/SetBiasType` 与 kernel `MatmulType` 一致。
- [ ] 每个 `TCubeTiling` 都在 TilingData 定义、host `GetTiling` 写入、kernel `REGIST_MATMUL_OBJ` 注册中出现。
- [ ] Vector stage 的输入来源明确：`GetTensorC` LocalTensor、GM workspace、或普通 GM 输入。
- [ ] Workspace 每核布局、总大小、ping-pong 倍数、对齐单位和系统/保留空间已写入设计。
- [ ] 非对齐搬运使用 `DataCopyPad`，stride 单位和 padding 语义已写清。
- [ ] `SoftmaxFlashV2` 使用时，`SoftMaxTiling`、`ShapeInfo`、sum/max/exp buffer 均已规划。
- [ ] `Iterate<false>` / `IterateAll<false>` 使用时，等待点和 `End()` 成链。
- [ ] 所有 TBuf/TQue 的 `InitBuffer` 覆盖最大访问范围，并计入 UB 预算。
