# Cube Frameworklaunch Template

这份参考对应的模板资产放在：

- `../assets/cube_frameworklaunch_template/`
- `../assets/cube_frameworklaunch_template/common/`
- `../assets/cube_frameworklaunch_template/single_core/`
- `../assets/cube_frameworklaunch_template/multi_core/`

Cube / Matmul 高阶 API 的接口索引与约束见：

- `matmul_advanced_api.md`

目标不是原样复制 `MatmulCustom`，而是把它整理为 `op-code-gen` 可重复消费的 **纯 Cube 算子** host/kernel 参考。

这份参考只覆盖：

- 纯 MatMul
- MatMul + Bias
- 仍然完全由 Cube / Matmul 高阶 API 驱动的 kernel

这份参考不覆盖：

- MatMul 后接激活 / 残差 / cast / softmax / norm 等 Vector 后处理
- Cube 与 Vector 交替执行的 MIX 路径
- Attention 双 MatMul 模式

一旦出现上面这些后处理，路线必须切到 MIX，而不是继续套纯 Cube 骨架。

## 目录

- 与 Vector 模板的边界
- 样例中要保留的核心结构
- 单核与多核必须分开
- 动态 / 非对齐 Cube 规则
- Sample-Style TilingData 布局
- 映射到 op-code-gen 的工程文件结构
- 设计阶段必须提前给出的字段
- 渲染流程
- 当前建议

## 1. 与 Vector 模板的边界

`Vector`、`Cube`、`MIX` 必须分成三条实现路线：

- `Vector`：`Init / Process / CopyIn / Compute / CopyOut`，核心资源是 AIV / Vector 队列
- `Cube`：`Init / Process / CalcOffset`，核心资源是 AIC / `matmul::Matmul`
- `MIX`：AIC 与 AIV 协同，必须单列设计同步点、可见性边界和分工

禁止把纯 Cube 算子写成“Vector 模板 + Compute 换成 MatMul”。

## 2. 样例中要保留的核心结构

### 2.1 Host 侧

从样例 host 逻辑中保留这些模式：

- 从输入 shape 解析 `M / N / K`
- 设置 `A/B/C/Bias` 的位置、格式、dtype
- `SetShape` + `SetOrgShape`
- 单核路径使用 `MatmulApiTiling`
- 多核路径使用 `MultiCoreMatmulTiling`
- `SetFixSplit(baseM, baseN, -1)` 这类 MatMul 分块参数
- 多核时额外规划 `SetDim(...)`、`SetSingleShape(...)`
- 动态 / 非对齐 shape 时按实际 `M/N` 裁剪 `singleCoreM/baseM/baseN`，不要把固定大 shape 的 `baseM/baseN` 直接用于小矩阵
- Bias 开关优先用 `EnableBias(true/false)`
- 读取 `UB` 大小并写入 TilingData 的 `localMemSize`
- workspace 大小取 `platform.GetLibApiWorkSpaceSize()`
- `SetBlockDim(...)` 与 `SetTilingKey(...)` 必须和单核 / 多核路径一致

### 2.2 TilingData

纯 Cube 场景最小必要字段通常是：

- `localMemSize`
- `TCubeTiling`

即使最终还要补充 `M/N/K`、`with_bias`、分核参数等辅助字段，`TCubeTiling` 仍然是主字段。

### 2.3 Kernel 侧

从样例 kernel 逻辑中保留这些模式：

- `KERNEL_TASK_TYPE_DEFAULT(KERNEL_TYPE_AIC_ONLY)`
- `ASCENDC_CUBE_ONLY` 必须在 `#include "lib/matmul_intf.h"` 前定义
- `REGIST_MATMUL_OBJ(&pipe, GetSysWorkSpacePtr(), mm, &tilingData.mmTiling)`
- `GlobalTensor` 绑定 GM 地址
- `CalcOffset(blockIdx, tiling, ...)`
- `SetTensorA/B(/Bias)` + `IterateAll(...)` + `End()`
- 需要时通过 `SetLocalWorkspace(...)` 给 MatMul 临时 UB
- 多核路径必须显式处理 `usedCoreNum`、tail 和每核偏移

禁止在纯 Cube kernel 中保留 Vector 的 `TQue` 搬运主循环作为默认骨架。

## 3. 单核与多核必须分开

### 3.1 单核 Cube

适用场景：

- 小到中等 shape
- 不需要多核并行
- 先做最小可运行版本

典型特征：

- host 使用 `MatmulApiTiling`
- `SetBlockDim(1)`
- kernel 侧保护 `if (GetBlockIdx() >= 1) return;`
- 通常不需要 `SetTail(...)`

### 3.2 多核 Cube

适用场景：

- `M/N` 足够大
- 需要把 MatMul 任务切到多个 core

典型特征：

- host 使用 `MultiCoreMatmulTiling`
- `SetDim(...)` 指定 MatMul 内部参与并行的核数
- `SetBlockDim(usedCoreNum)` 指定外层 block 数
- kernel 侧按 `blockIdx` 反算 `mIdx / nIdx`
- 根据 `singleCoreM / singleCoreN` 计算 `offsetA / offsetB / offsetC / offsetBias`
- 尾块必须走 `SetTail(...)`

不要把单核版里 `blockDim=1` 的逻辑直接拷到多核版。

## 4. 动态 / 非对齐 Cube 规则

默认优先生成可覆盖动态二维 MatMul 的 host tiling：

```cpp
singleCoreM = min(512, AlignUp(M, 16));
singleCoreN = AlignUp(N, 16);
baseM = max(16, min(baseMCandidate, singleCoreM));
baseN = max(16, min(baseNCandidate, singleCoreN));
usedCoreNum = min(ceil(M / singleCoreM) * ceil(N / singleCoreN), platform.GetCoreNumAic());
```

必须校验：

- `A` 和 `B` 均为 rank-2
- `A.shape[1] == B.shape[0]`
- `M/N/K > 0`
- `M/N/K <= INT32_MAX`

kernel 多核路径必须保留：

- `mIdx = blockIdx % ceil(M/singleCoreM)`
- `nIdx = blockIdx / ceil(M/singleCoreM)`
- `SetTail(mUse, nUse, -1)`
- `if (GetBlockIdx() >= tiling.usedCoreNum) return;`

回归测试至少包含：

- aligned：`1024x256 @ 256x640`
- 非对齐 tail：`1023x257 @ 257x639`
- 小矩阵：`64x64 @ 64x64`
- 小矩阵 tail：`65x33 @ 33x17`
- 极小：`1x1 @ 1x1`
- 大 shape：如 `10240x256 @ 256x6400`
- 大 shape tail：如 `8191x257 @ 257x2049`

## 5. Sample-Style TilingData 布局

动态/非对齐 Cube 默认使用 frameworklaunch sample-style raw struct：

- `op_kernel/<op>_tiling.h` 定义 `struct <Op>TilingData { uint64_t localMemSize; AscendC::tiling::TCubeTiling cubeTilingData; };`
- `op_host/<op>_tiling.h` 只 include `../op_kernel/<op>_tiling.h` 并声明 `TilingFunc`
- host tiling 用 `context->GetTilingData<OpTilingData>()` 写字段，不调用 `SaveToBuffer/SetDataSize`
- kernel 入口用 `REGISTER_TILING_DEFAULT(OpTilingData)` + `GET_TILING_DATA`

这样可以避免 TPL entry 与 runtime binary entry 不一致导致的 `aclnn...` 运行期 `361001`。

## 6. 映射到 op-code-gen 的工程文件结构

虽然官方样例主要展示 3 个关键文件，但在本 skill 中仍然要落到标准工程文件：

- `op_host/<op_name>_tiling.h`
  - sample-style 下只 include kernel 侧 raw tiling struct 并声明 `TilingFunc`
- `op_host/<op_name>_tiling.cpp`
  - 解析 shape
  - 构造 `MatmulApiTiling` 或 `MultiCoreMatmulTiling`
  - 写 `GetTilingData` / `SetBlockDim` / `SetTilingKey`
- `op_host/<op_name>_def.cpp`
  - `Input/Output` 与 `AddConfig`
- `op_host/<op_name>_infershape.cpp`
  - 输出 shape、dtype 推导
- `op_kernel/<op_name>_tiling_key.h`
  - 可保留为兼容文件；sample-style 默认不依赖它做模板入口
- `op_kernel/<op_name>_tiling.h`
  - 定义 host/kernel 共享 raw tiling struct
- `op_kernel/<op_name>.h`
  - `Kernel` 类声明，通常含 `Init / Process / CalcOffset`
- `op_kernel/<op_name>.cpp`
  - Cube 入口 + `REGIST_MATMUL_OBJ` + `IterateAll`

## 7. 设计阶段必须提前给出的字段

若 `op-design` 没给出下面这些字段，Cube 代码生成就不要盲写：

- `implementation_family = cube`
- `kernel_mode = AIC_ONLY`
- `core_split_strategy = cube_single_core` 或 `cube_multi_core`
- `with_bias`
- `transpose_a` / `transpose_b`
- 输入输出 dtype
- `baseM` / `baseN` 候选，当前只允许 `128/128` 或 `256/64`
- 多核时的 `singleCoreM` 候选；动态 shape 默认 `singleCoreM=min(candidate,AlignUp(M,16))`，`singleCoreN=AlignUp(N,16)`

## 8. 渲染流程

按 `../assets/cube_frameworklaunch_template/template_manifest.json` 执行：

- `core_split_strategy = cube_single_core`：渲染 `common/` + `single_core/`
- `core_split_strategy = cube_multi_core`：渲染 `common/` + `multi_core/`
- `with_bias = true`：保留默认 `a, b, bias -> c` 签名
- `with_bias = false`：删除 bias 输入与 kernel bias 逻辑，并设置 `EnableBias(false)`
- manifest 的 `output` 路径变量只允许 `${op_name_snake}`；文件内容占位符继续使用 `__XXX__`

公共占位符来自算子签名：

- `__INPUT_REGISTRATION_BLOCK__`
- `__OUTPUT_REGISTRATION_BLOCK__`
- `__AICORE_CONFIG_BLOCK__`
- `__INFER_SHAPE_BODY__`
- `__INFER_DTYPE_BODY__`

MatMul 占位符来自设计方案：

- `__MM_A_TILING_DTYPE__` / `__A_CPP_TYPE__`
- `__MM_B_TILING_DTYPE__` / `__B_CPP_TYPE__`
- `__MM_C_TILING_DTYPE__` / `__C_CPP_TYPE__`
- `__BASE_M__` / `__BASE_N__`：只能来自设计阶段给出的 `baseM/baseN`，当前允许 `128/128` 或 `256/64`
- 多核额外只需 `__SINGLE_CORE_M__`；`singleCoreN=AlignUp(N,16)`，`blockDim` 由模板根据 `mBlocks*nBlocks` 与可用 AIC 核数计算

渲染完成必须检查：

- `rg -n "__[A-Z0-9_]+__" op_host op_kernel` 无输出
- 纯 Cube kernel 不出现 `CopyIn` / `CopyOut` / `TQue<` / `QuePosition::VEC`
- host tiling 优先出现 `EnableBias(...)` 而不是旧样例的 `SetBias(...)`
- sample-style 下 `SetTilingKey(1)` 与 kernel `TILING_KEY_IS(1)` 一致；只有显式 TPL 多 entry 时才要求与 `kernel_tiling_key.h` entry 对齐

## 9. 当前建议

当前阶段先把纯 `Vector` 与纯 `Cube` 两条主线分开：

- `Vector` 继续用现有 `CustomOp` 风格模板
- `Cube` 按本参考和 `../assets/cube_frameworklaunch_template/` 单独生成
- `MIX` 留到后续单列实现，不在当前两条主线里夹带
