# Perf Static Review

Use this reference in op-perf Step 2. Read source files under `$OP_DIR/<OpName>/op_host/*.cpp` and `$OP_DIR/<OpName>/op_kernel/*.cpp`, then scan every row below. When a row matches, add it to the optimization candidate list. Concrete code patterns live in `optimization_patterns.md`.

## Tiling 策略

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| 核间负载均衡 | 各核处理数据量差异 > 1 行/块 | 大小核均衡分配 |

## 头尾开销优化

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| 核数与 Kernel 类型 | 未使用全部物理核，或 Vector 算子用了 AIC 核 | 调整 blockDim 和 KERNEL_TYPE |
| TilingData 过大 | 字段过多，含可计算字段 | 精简字段，合并可计算项 |
| Row-resident fast path 未瘦身 | `rowResidentFastPath=yes`，但 full-load 与 fallback 共用通用类 / `template<bool ROW_RESIDENT>`，或 fast-path TilingData 含分发、诊断、fallback 字段 | 拆出独立 lean full-load class / entry；fallback 单独类或单独 entry；fast-path TilingData 只保留 kernel 真用字段 |
| Scalar hot path 成员过重 | profiling 显示 `aiv_scalar_time` 高，且热路径频繁访问 class member、超大 struct、tiling 指针、多函数边界 | 局部化 hot 参数、缩短变量 live range、减少跨函数成员别名；每条修改单独验证 |
| TPipe 在类内创建 | TPipe 作为类成员变量 | 移到核函数入口创建，传指针给类 |
| Workspace 冗余操作 | 核函数有 GetUserWorkspace 但未实际使用 | 删除冗余调用 |

## 流水编排

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| DoubleBuffer 候选 | `InitBuffer(q, 1, size)` 且存在可重叠的多 tile / 多 row 循环，UB、event、队列数预算允许 | 作为单独实验改 `InitBuffer(q, 2, size)`；若每核仅 1 行/1 tile 或 UB 不足，不机械启用 |
| PipeBarrier 过多 | 连续 Vector op 之间大量 `PipeBarrier<PIPE_V>()`，profiling 显示 Vector 等待/Scalar 高，且无别名覆盖或标量读取依赖 | 只保留 Reduce 后读 scalar、in-place/别名确有依赖、MTE/V 需要的同步；逐组删除并全量精度验证 |
| AIC/AIV 同步依赖 | Matmul 使用同步接口导致 AIV 等待 | 使能 Iterate / IterateAll 异步接口 |

## 内存访问

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| 搬运数据块太小 | 单次 DataCopy < 16KB | 连续数据先增 blockLen；不连续再增 blockCount（多块 stride）|
| GM 地址对齐 | GM 偏移非 512B 对齐 | 调整偏移或 padding |
| 搬运 API 低效 | 循环逐行 DataCopy | 改 stride 参数一次搬运 |
| 同地址访问 | 多核访问同一 GM 地址 | 拆分地址或加缓存 |
| UB Buffer 未融合 | 中间结果搬回 GM 再搬入 UB | 保留在 UB 继续计算 |
| VECIN/VECOUT 未复用 | 纯搬运算子用分离 TQue | 改 `TQueBind<VECIN, VECOUT>` |
| UB bank 冲突 | 多操作访问 UB 同 bank | 调整 buffer 偏移避开冲突 |
| 归约后逐元素重复读 GM | reduction-lastdim 算子中，整行能放入 UB，但 kernel 为计算 reduce 和输出两次读取同一行 x | 增加 row-resident fast path：x/weight/bias 等 side inputs 一次入 UB，reduce 后复用 UB 中 x/xFp32 计算输出；保留 tiled two-pass 作为 UB 不足 fallback |
| 逐行独立小搬运 | Softmax/LayerNorm/RMSNorm 等逐行独立处理，单次 DataCopy 远小于 16KB，且 UB 富余、不会显著降低核级并行度 | 作为实验使用 `DataCopyPad blockCount > 1` 批量搬入/搬出多行；UB 行偏移用对齐长度；和原核数策略对比 |
| 单 MatMul epilogue GM 往返 | `implementation_family=MIX` 且 `fusion_subtype=mix_single_matmul_epilogue`，MatMul C tile 能进 UB，但代码先 `IterateAll` 写 GM workspace 再 DataCopy 回 UB 做激活/scale/cast，且 `development_record.md` / `optimization_report.md` 没有记录 `GetTensorC` tail / 宽 N / 多 tile 验证失败 | 作为实验改成 `SetCType(TPosition::VECIN)` + `Iterate` + `GetTensorC` + Vector epilogue；若官方 API/SoC 不支持、UB 不足或全量测试失败，回退并记录原因。已有验证失败记录时不得反复套回快路径 |
| 双 MatMul/Attention 缺流水 | 双 BMM/Attention 类代码串行执行 `BMM1 -> Vec1 -> BMM2 -> Vec2`，没有 ping-pong workspace 或 `WaitIterateAll`/Vec stage 交叠，profiling 显示 AIC/AIV 互等 | 作为实验引入 `StageInfo[3]` 三缓冲或至少双缓冲 pipeline；每次只改一条同步/流水策略并全量精度验证 |

## 矢量计算

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| 未使用 Counter 模式 | 手动处理尾块 mask | 用 SetMaskCount 自动处理 |
| 归约指令低效 | 直接对大数组 WholeReduceSum | 先折半累加到 64 元素再 WholeReduceSum |
| FP16 归约输出重复 Cast | FP16/BF16 reduction + post-elementwise 算子中，reduce 阶段 cast x 到 FP32，output 阶段重新读 x 再 cast | 在 row-resident fast path 中复用同一份 xFp32 buffer，避免重复 GM 读和重复 Cast |

## 矩阵计算

| 检查项 | 判定条件 | 动作 |
|--------|---------|------|
| 较小矩阵未长驻 L1 | 循环中重复搬运小矩阵 | 小矩阵常驻 L1，仅分次搬运大矩阵 |
