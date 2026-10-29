# 专家经验

> 可泛化的决策原则，帮助面对未知算子时做出正确决策。
> 描述"遇到什么情况该怎么思考"，不绑定具体算子或参数。
> 规则性知识见 `memory.md`，代码示例见 `code_patterns.md`。

---

## 目录

- 算子类型选择
- UB 预算管理
- 分块策略
- 流水线设计
- 多核分配策略
- 非对齐数据经验
- Workspace 设计
- 精度调试纪律
- 反面教训

## 算子类型选择

### 何时选择 Cube vs MIX
- MatMul 结果是最终输出 → Cube（KERNEL_TYPE_AIC_ONLY）
- MatMul 结果还需要 Vector 后处理（归一化、激活、累积） → MIX；必须继续区分 `mix_single_matmul_epilogue`、`mix_dual_matmul_activation`、`mix_dual_bmm_softmax` 或 `mix_pipeline_generic`，细节见 `mix_fusion_patterns.md`

### 何时用多个 MatMul
- 计算链中有多次矩阵乘 → 注册多个 MatMul 对象

### 单 MatMul epilogue vs 多阶段 MIX
- 单 MatMul 后只有一次 tile-local 激活 / scale / cast，且 MatMul C tile 能放入 UB → 首选 `SetCType(TPosition::VECIN)` + `Iterate` + `GetTensorC`。
- MatMul 输出超过 UB、后处理需要跨 tile 累积、后面还有第二个 MatMul，或 `GetTensorC` 路线在 tail / 宽 N / 多 tile 全量测试中不稳定 → 使用 GM workspace / GM 输出回退，并单列同步点。
- QK^T → Softmax → V 这种链路 → 使用 Attention 模板或 `mix_dual_bmm_softmax` 路线，不要套单 MatMul epilogue。

## UB 预算管理

### 当 Vec 处理量超过单个 buffer
- 将工作维度进一步分块（增加 Vec 内部循环），使每次处理量 ≤ buffer 大小
- 分块维度选择：优先选对 UB 占用影响最大的维度（通常是最长的维度）

## 分块策略

### BasicBlock 大小
- 由 UB 容量反推：确保所有 stage buffer 总和 + MatMul 内部 < UB 上限
- 经验起点：s1Basic = min(64, alignedS1)，s2Basic = min(128, alignedS2)
- 如果核外任务量远大于核数，可适当增大 BasicBlock 减少核外循环次数

### nRatio 的作用
- nRatio 是 BMM1 的 s2 方向扩展因子（默认 8），BMM1 一次处理 s2Base×nRatio 列
- 目的：减少 s2 外层循环次数，每次 SoftMax 处理更宽的 s2 范围
- SoftMax 维度：(s1Base/nRatio, s2Base×nRatio) — s1 缩小、s2 扩大

### 何时需要进一步分块
- 当 BasicBlock 对应的 Vec 处理量仍超过 UB buffer → 引入额外分块因子
- D 维度较大时（> 64），Vec2 的输出处理也需要按 D 分块

## 流水线设计

### 缓冲数选择
- 单阶段（CopyIn→Compute→CopyOut）：双缓冲（ping-pong）即可
- 多阶段（BMM1→Vec1→BMM2→Vec2）：缓冲数 = 需要重叠的最大阶段数，通常为三缓冲
- 三缓冲时循环多跑 +2 轮来 flush 流水线

## 多核分配策略

### 单维度 vs 多维度分配
- 简单算子（Vector）：沿 Batch 或最外层维度均分即可
- 多头 Attention：按 B×N2×G×S1outer 四维空间分配，最大化并行度
- 总任务数 = 各维度乘积，usedCoreNum = min(totalSize, aivNum)，splitFactorSize = ceil(totalSize / usedCoreNum)
- Kernel 内用 ComputeAxisIdx 从线性索引反算各维度下标（除法+取余）

### OOP Tiling 模式
- 简单算子：单个 TilingFunc 函数即可
- 复杂算子：用 Tiling 类封装，方法拆分为 GetShapeAttrsInfo → DoOpTiling → DoLibApiTiling → GetWorkspaceSize → PostTiling


## 非对齐数据经验（UnalignAddCustomSample）

### Host 侧 tiling 公式化流程（Vector 场景）
- 先算数据规模：`inputNum = shapeSize`，`inputBytes = dtypeBytes`，`inputLength = inputNum * inputBytes`
- 做 32B 对齐：`inputLengthAlign32 = Ceil(inputLength, 32)`
- 核数裁剪：`coreNum = min(platformCoreNum, inputLengthAlign32 / 32)`，并强制 `coreNum >= 1`
- 每核基础块：`everyCoreInputBlockNum = (inputLengthAlign32 / 32) / coreNum`，余数 `tailBlockNum = (inputLengthAlign32 / 32) % coreNum`
- UB 切块：`tileBlockNum = (ubSize / 32 / BUFFER_NUM) / ubDataNumber`，`tileDataNum = (tileBlockNum * 32) / inputBytes`
- 生成大小核参数：`smallCoreDataNum/bigCoreDataNum`、`finalSmallTileNum/finalBigTileNum`、`smallTailDataNum/bigTailDataNum`

### Kernel 侧执行要点（大小核 + 尾块）
- 用 `blockIdx < tailBlockNum` 决定当前核是大核还是小核
- 小核需要修正 GM 起始偏移，避免与大核布局重叠
- 常规轮次使用 `tileDataNum`，最后一轮必须切换到 `tailDataNum`
- 大小核分配 + 尾块切换必须同时成立，否则易出现越界、漏算或重复算


## Workspace 设计

### 何时需要 GM workspace
- MatMul 输出太大放不进 UB → 输出到 GM workspace，Vec 阶段分块搬入 UB 处理
- 需要跨 stage 传递中间结果 → 通过 GM workspace 中转
- 单 MatMul epilogue 中，如果 `baseM * baseN * sizeof(C)` 可放入规划的 VEC buffer，优先直接用 `VECIN` LocalTensor 交接，避免 GM workspace 往返；若该快路径验证失败，正确性优先，回退到 GM 输出 + `DataCopyPad` 分块 Vector epilogue

### 双 MatMul Workspace 公式
- BMM1 区域：mmNRatioOffset = Ceil(s1Base × s2Base × nRatio / 128) × 128 × sizeof(float)，×2 双缓冲
- stage1 输出复用 BMM1 空间（fp32→fp16 后尺寸减半）
- BMM2 区域：mm2Offset = Ceil(s1Base × dAlign16 / 128) × 128 × 4，×2 双缓冲
- D>64 时额外 vec2Res ×2，总计 BMM2 ×4
- totalOffset = mmNRatioOffset×2 + mm2Offset×(D>64 ? 4 : 2)

## 精度调试纪律

### 调试前必做
1. 固定最小可复现用例（具体 shape + dtype + 固定输入值，优先选 32B 对齐 + FP32）
2. 清理构建缓存（`rm -rf build_out`）
3. 查阅 `known_issues.md` 精度陷阱 / 精度诊断章节排除已知问题（同目录）

### 快速方法优先（≤7 次尝试）
- 误差分布分析：全局偏大 → 公式/常量错误；个别偏大 → 边界条件
- AscendC::PRINTF 定位：逐段打印中间值与 golden 对比
- 速查表排查：对照症状→原因表逐项排除

### 超过 7 次尝试 → 切换二分调试
- 逐段注释代码，用 CopyIn→CopyOut 直通测试缩小范围
- 用 `PipeBarrier<PIPE_ALL>()` 临时验证是否为同步问题（若修复则确认是同步问题，再改为 EnQue/DeQue）

## 反面教训（不要这样做）

### UB 分配
- **不要**按算子 shape 动态分配 UB buffer（如 s1Size × s2Size × 4）——shape 可能很大，直接溢出 192KB
- **不要**忘记 MatMul API 内部也占 UB——你分配的 buffer 总和 + MatMul 内部 ≤ 192KB

### 分块
- **不要**跳过 nRatio 分块——即使 s1Base 看起来不大（如 64），64 × 1024 × 4 = 256KB 仍超 UB
- **不要**假设 D 维度一定小——D > 64 时 Vec2 必须分块，否则 s1Base × D 超过 stage buffer

### 标量操作
- **不要**用标量循环（GetValue/SetValue + for）做逐行 Mul/Div——NPU Scalar pipeline 极慢，用 BinaryRepeatParams 向量化

### API 调用
- **不要**在 IterateAll 后直接访问 GM 结果——必须先 WaitIterateAll + End
- **不要**忘记给 SoftmaxFlashV2 的输入 tensor 设置 ShapeInfo——缺失会导致计算错误或崩溃

## Attention 算子模板

### 何时使用 attention 模板
- 算子包含 Q×K^T → SoftMax → ×V 的核心计算链 → 参考 `../../op-code-gen/assets/attention_template/`
- 模板覆盖：MIX 入口 + 双 MatMul + SoftmaxFlashV2 + 三缓冲流水线 + Workspace 布局 + HardEvent 同步

### 模板 vs 生产代码的差距（按需扩展）
- Attention Mask（causal/band/prefix）→ Vec1 阶段 SoftMax 前添加 mask 应用
- Dropout → Vec1 阶段 SoftMax 后添加 dropout mask
- PSE（位置编码）→ Vec1 阶段 Scale 后添加
- RoPE → BMM1 前对 Q/K 施加旋转
- 多 Layout（BSH/SBH/BNSD/TND）→ GM 偏移计算分支
- 多数据类型（bf16/fp8）→ `tiling_key.h` 声明 dtype 维度 + kernel `if constexpr` 编译期分派 + Cast 路径（见 `code_patterns.md` 模式 1）

## 流程收束经验

- 当多个 skill 需要同一类运行时发现逻辑时，优先抽到当前 `op-dev/shared/` 目录形成单一协议，再让下游只消费缓存结果，避免每个 skill 各写一套搜索与判定逻辑。
- 需要跨阶段复用的中间产物，优先落盘到文件，再由后续阶段读取；不要把文件级状态留在对话上下文里。
- 最终交付阶段如果不再引入新业务代码，应尽量收束为文档生成与结果汇总，而不是继续扩散到新的实现路径。
