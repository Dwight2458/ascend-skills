# Matmul 高阶 API 参考

本文是给 `op-design` / `op-code-gen` 使用的 Cube / MIX MatMul 接口索引，不替代原始 API 文档。生成代码前如果接口签名、约束或平台支持有疑问，必须回到官方 Matmul 文档和官方 API 文档查同名 API 的全部变体。

## 目录

- 适用范围
- Kernel 侧主链路
- Tiling 侧主链路
- 分块与分核约束
- 生成检查清单
- 完整接口目录索引

## 1. 适用范围

用于以下路线：

- 纯 Cube：MatMul 或 MatMul + Bias，kernel 只跑 AIC / Matmul 高阶 API。
- MIX：MatMul 后需要 AIV 后处理时，只复用本文的 MatMul API 约束；AIC/AIV 分工、同步与可见性必须在 MIX 设计中单列。

不用于纯 Vector 算子。纯 Vector 不应引入 `matmul::Matmul`、`TCubeTiling` 或 `REGIST_MATMUL_OBJ`。

## 2. Kernel 侧主链路

纯 Cube kernel 必须在包含 Matmul 接口前声明：

```cpp
#ifndef ASCENDC_CUBE_ONLY
#define ASCENDC_CUBE_ONLY
#endif
#include "lib/matmul_intf.h"
```

基本链路：

1. 定义 `MatmulType<POSITION, FORMAT, TYPE, ISTRANS, LAYOUT, IBSHARE, SRCPOS>`，A/B/C/Bias 的位置、format、dtype、transpose 必须与 host tiling 完全一致。
2. 用 `REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.cubeTilingData)` 绑定 Matmul 对象与 `TCubeTiling`。
3. `SetTensorA(...)`、`SetTensorB(...)`、可选 `SetBias(...)` 绑定输入。
4. 默认使用 `IterateAll(cGm)` 直接输出到 GM。
5. 若使用异步 `IterateAll<false>`，必须在消费结果或结束前 `WaitIterateAll()`。
6. 每个 Matmul 对象本轮计算结束必须调用 `End()`，尤其是同一 kernel 内切换多个 Matmul 对象时。

常用 Kernel API：

| API | 用途 | 生成规则 |
|---|---|---|
| `REGIST_MATMUL_OBJ` | 注册 Matmul 对象、workspace 和 tiling | 纯 Cube / MIX 的 AIC 分支必须使用 |
| `Init` | 初始化 Matmul 对象 | 若不用注册宏，需显式 Init；模板默认用注册宏 |
| `SetTensorA` / `SetTensorB` | 设置 A/B，支持 GM 或 LocalTensor | transpose 参数必须与 tiling 的 `SetAType/SetBType` 一致 |
| `SetBias` | 设置 Bias | 仅 `with_bias=true` 保留；否则删除 Bias 输入与调用 |
| `DisableBias` / `ClearBias` | 动态关闭或清理 Bias | 只有设计明确需要动态 bias 才用；纯无 bias 优先不生成 Bias 逻辑 |
| `IterateAll` | 一次完成 Matmul 并写出 C | 纯 Cube 默认路径 |
| `WaitIterateAll` | 等待异步 `IterateAll<false>` | 异步路径强制配对 |
| `Iterate` + `GetTensorC` | 逐 tile 计算并取 C | 仅当需要 C 留在 VECIN/LocalTensor 或做分阶段处理时使用 |
| `AsyncGetTensorC` / `WaitGetTensorC` | 异步取 C | 必须显式等待后才能消费 |
| `SetTail` | 设置当前 core/tile 的 M/N/K 尾块 | 多核 Cube tail 必须显式处理 |
| `SetOrgShape` | 设置原始 M/N/Ka/Kb | 多核 offset 或 Ka/Kb 不同场景应设置 |
| `SetSingleShape` | 设置单核处理形状 | 多核或特殊 tiling 需要与 host 侧 `SetSingleShape` 对齐 |
| `SetLocalWorkspace` | 给 Matmul 临时 UB | 只有 tiling/platform 要求 local tmp buffer 时使用 |
| `SetWorkspace` | 设置 workspace | 设计要求外部 workspace 时使用 |
| `SetBatchNum` / `IterateBatch` / `WaitIterateBatch` / `IterateNBatch` | batch MatMul | 只在 BatchMatMul 路线使用 |
| `SetQuantScalar/Vector`、`SetAntiQuantScalar/Vector`、`SetTensorScaleA/B` | 量化/反量化/scale | int8/fp8 等量化路线才允许引入 |
| `SetHF32` | HF32 控制 | 仅 float32 且设计明确需要时使用 |
| `SetSparseIndex` | 稀疏 MatMul | 仅稀疏路线使用 |

纯 Cube 默认不要出现 Vector 主循环结构：`CopyIn`、`CopyOut`、`TQue<...VEC...>`、`QuePosition::VEC`。

## 3. Tiling 侧主链路

选择 tiling 类：

- 单核 Cube：`matmul_tiling::MatmulApiTiling`
- 多核 Cube：`matmul_tiling::MultiCoreMatmulTiling`
- Batch MatMul：`matmul_tiling::BatchMatmulTiling`

基本链路：

1. 构造 tiling 对象，通常传 `platform_ascendc::PlatformAscendC`。
2. 设置 A/B/C/Bias 类型：`SetAType`、`SetBType`、`SetCType`、`SetBiasType`。
3. 设置形状：`SetShape(m, n, k)` 与 `SetOrgShape(...)`。
4. 多核设置：`SetDim(...)`、必要时 `SetSingleShape(singleM, singleN, singleK)`。
5. 固定分块：按设计调用 `SetFixSplit(baseM, baseN, -1)`。
6. Bias：优先用 `EnableBias(true/false)`；旧样例里的 `SetBias(true/false)` 不作为新模板首选。
7. Buffer：默认 `SetBufferSpace(-1, -1, -1)`，需要 BT 空间时使用四参版本。
8. 调 `GetTiling(tiling.cubeTilingData)`，失败返回 `GRAPH_FAILED`。

常用 Tiling API：

| API | 用途 | 生成规则 |
|---|---|---|
| `SetAType` / `SetBType` | 设置 A/B 的位置、CubeFormat、DataType、transpose | 必须与 kernel `MatmulType` 和 `SetTensorA/B` transpose 一致 |
| `SetCType` | 设置 C 的位置、format、dtype | 纯 Cube 默认 C 在 GM，format ND |
| `SetBiasType` | 设置 Bias 的位置、format、dtype | 仅 `with_bias=true` 使用 |
| `SetShape` | 设置本次 M/N/K | 可用 `-1` 交给内部结合原始 shape 选择，但生成模板默认写实值 |
| `SetOrgShape` | 设置原始 M/N/K 或 M/N/Ka/Kb | offset 和 Ka/Kb 不同场景必须写清 |
| `SetSingleShape` | 设置单核 M/N/K | 多核设计必须给出 `singleCoreM/N` 来源 |
| `SetDim` | 设置参与 MatMul 的核数 | 纯 Cube 的 `SetBlockDim` 应与 tiling 实际使用核数一致；不要把单核伪装成多核 |
| `SetFixSplit` | 固定 `baseM/baseN/baseK` | 候选只允许 `128/128/-1` 或 `256/64/-1`；动态/非对齐 shape 必须按实际 `singleCoreM/N` 裁剪到 `max(16,min(candidate,singleCore*))` |
| `SetBufferSpace` | 设置 L1/L0C/UB/BT 空间 | `-1` 表示使用平台默认空间 |
| `EnableBias` | 开关 Bias | 新生成代码优先使用 |
| `GetTiling` | 生成 `TCubeTiling` | 返回 `-1` 必须失败退出 |
| `MatmulGetTmpBufSize` / `MultiCoreMatmulGetTmpBufSize` / `BatchMatmulGetTmpBufSize` | 查询 Matmul 所需 L1/UB/L0C | 做 UB/L0C 预算或调参时使用 |

`GetTiling` 失败时优先查日志关键词 `MatmulApi Tiling`；成功日志通常含 `MatmulTiling`。

## 4. 分块与分核约束

`SetFixSplit(baseM, baseN, baseK)` 约束：

- 当前只允许 `baseK = -1`。
- `baseM * baseN * sizeof(C_TYPE) <= L0CSize`。
- `baseM <= ceil(singleM / 16) * 16`。
- `baseN <= ceil(singleN / C0_size) * C0_size`。
- C0 size：`half/bfloat16_t=16`，`float=8`，`int8_t=32`，`int4b_t=64`。

本 skill 当前只允许两组候选：

- `baseM = 128, baseN = 128`：默认均衡分块。
- `baseM = 256, baseN = 64`：M 方向更大、N 方向更细，适合 N 偏小或希望减少 N 方向尾块的场景。

`SetDim` / `SetBlockDim` 规则：

- 单核 Cube：`MatmulApiTiling` + `SetBlockDim(1)`，kernel 侧保护 `GetBlockIdx() >= 1`。
- 多核 Cube：`MultiCoreMatmulTiling` + `SetDim(...)` + `SetBlockDim(usedCoreNum)`，kernel 侧用 `blockIdx` 反算 `mIdx/nIdx` 和 GM offset。
- 动态/非对齐多核 Cube 默认：`singleCoreM=min(512,AlignUp(M,16))`、`singleCoreN=AlignUp(N,16)`、`usedCoreNum=min(ceil(M/singleCoreM)*ceil(N/singleCoreN), GetCoreNumAic())`，kernel 必须 `SetTail(mUse,nUse,-1)`。
- `SetDim(...)` 表示 Matmul 内部参与核数，实际使用核数可能被 tiling 裁剪；若能从 `TCubeTiling` 取得实际 core 数，应以实际值设置 `SetBlockDim`。
- MIX 的 AIC/AIV 核数、同步和数据交接不复用纯 Cube 规则，必须单列。

## 5. 生成检查清单

设计阶段必须写入 `design_plan.md`：

- `implementation_family=cube`、`kernel_mode=AIC_ONLY`、`core_split_strategy=cube_single_core|cube_multi_core`
- A/B/C/Bias 的 `TPosition`、`CubeFormat`、`DataType`、transpose。
- `with_bias`；无 bias 时 host 与 kernel 都不得残留 Bias 调用。
- `M/N/K` 解析方式、`SetShape`、`SetOrgShape`。
- 多核时的 `SetDim`、`singleCoreM/N`、tail 规则、offset 反算。
- `baseM/baseN` 只能是 `128/128` 或 `256/64`，并说明选择依据。
- 是否需要 `SetLocalWorkspace` 或 tmp buffer size 查询。

代码生成后必须扫描：

```bash
rg -n "__[A-Z0-9_]+__" op_host op_kernel
rg -n "CopyIn|CopyOut|TQue<|QuePosition::VEC" op_kernel
rg -n "SetBias\\(|EnableBias|SetAType|SetBType|SetCType|SetFixSplit|REGIST_MATMUL_OBJ|IterateAll|End\\(" op_host op_kernel
```

第一条必须无输出；第二条纯 Cube 必须无 Vector 主循环命中；第三条用于核对 Matmul API 链路完整性。

## 6. 完整接口目录索引

下面的索引用于“见名知路由”。生成时只把需要的接口加载进上下文，不要一次性展开全部原文。

Kernel 侧接口索引：

| 类别 | 接口/文档 |
|---|---|
| 总览 | `Matmul-Kernel侧接口.md`、`Matmul使用说明.md`、`Matmul模板参数.md` |
| 对象/配置 | `REGIST_MATMUL_OBJ.md`、`Init-85.md`、`MatmulConfig.md`、`MatmulPolicy.md`、`MatmulCallBackFunc.md` |
| 输入设置 | `SetTensorA.md`、`SetTensorB.md`、`SetBias.md`、`ClearBias.md`、`DisableBias.md` |
| 输出获取 | `GetTensorC.md`、`AsyncGetTensorC.md`、`WaitGetTensorC.md`、`GetBatchC.md`、`GetBatchTensorC.md` |
| 迭代执行 | `Iterate.md`、`IterateAll.md`、`WaitIterateAll.md`、`IterateBatch.md`、`WaitIterateBatch.md`、`IterateNBatch.md`、`End.md` |
| shape/offset/tail | `SetOrgShape.md`、`SetSingleShape.md`、`SetTail.md`、`GetOffsetC.md`、`SetBatchNum.md`、`SetSubBlockIdx.md`、`GetSubBlockIdx.md` |
| workspace | `SetLocalWorkspace.md`、`SetWorkspace.md` |
| 量化/scale | `SetQuantScalar.md`、`SetQuantVector.md`、`SetAntiQuantScalar.md`、`SetAntiQuantVector.md`、`SetTensorScaleA.md`、`SetTensorScaleB.md` |
| 特殊能力 | `SetHF32.md`、`SetSparseIndex.md`、`SetSelfDefineData.md`、`SetUserDefInfo.md`、`GetMatmulApiTiling.md` |
| 内置配置查询 | `GetBasicConfig.md`、`GetNormalConfig.md`、`GetMMConfig.md`、`GetMDLConfig.md`、`GetSpecialMDLConfig.md`、`GetIBShareNormConfig.md` |

Tiling 侧接口索引：

| 类别 | 接口/文档 |
|---|---|
| 总览 | `../Matmul-Tiling侧接口.md`、`Matmul-Tiling类.md`、`Matmul-Tiling类使用说明.md`、`Matmul-Tiling类构造函数.md`、`TCubeTiling结构体.md` |
| 类型/布局 | `SetAType.md`、`SetBType.md`、`SetCType.md`、`SetBiasType.md`、`SetALayout.md`、`SetBLayout.md`、`SetCLayout.md` |
| shape/分核/分块 | `SetShape.md`、`SetOrgShape-87.md`、`SetSingleShape-86.md`、`SetDim.md`、`SetFixSplit.md`、`SetAlignSplit.md`、`SetSingleRange.md`、`SetSplitRange.md`、`SetSplitK.md`、`EnableMultiCoreSplitK.md`、`SetTraverse.md` |
| Bias/batch/sparse | `EnableBias.md`、`SetBias-89.md`、`SetBatchNum-88.md`、`SetBatchInfoForNormal.md`、`SetSparse.md` |
| buffer/优化 | `SetBufferSpace.md`、`SetDoubleBuffer.md`、`EnableL1BankConflictOptimise.md`、`SetMadType.md`、`SetMatmulConfigParams.md` |
| 量化/scale/dequant | `SetScaleAType.md`、`SetScaleBType.md`、`SetDequantType.md` |
| 查询/生成 | `GetTiling.md`、`GetBaseM.md`、`GetBaseN.md`、`GetBaseK.md`、`GetCoreNum.md`、`GetSingleShape.md` |

临时空间查询接口索引：

| 类别 | 接口/文档 |
|---|---|
| 总览 | `获取Matmul计算所需空间.md` |
| 单核/多核/batch | `MatmulGetTmpBufSize.md`、`MultiCoreMatmulGetTmpBufSize.md`、`BatchMatmulGetTmpBufSize.md` |
| V2 变体 | `MatmulGetTmpBufSizeV2.md`、`MultiCoreMatmulGetTmpBufSizeV2.md`、`BatchMatmulGetTmpBufSizeV2.md` |

矩阵计算顶层总览以官方 Matmul 文档为准。
