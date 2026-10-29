# msprof op Profiling 操作指南

## 目录

- 5.1 前置准备（LD_LIBRARY_PATH 设置）
- 5.2 上板调优（msprof op 采集命令）
- 5.3 解析 profiling 结果（CSV 文件 + 关键指标）
- 5.4 基于 profiling 数据的优化决策
- 5.5 CUR / BUR 计算（Peak FLOPs + BUR 资源）

---

## 5.1 前置准备

```bash
# 1. 加载 driver 库（msprof op 需要 libascend_hal.so / libdcmi.so 探测 SOC 型号）
export LD_LIBRARY_PATH=/usr/local/Ascend/driver/lib64/driver:/usr/local/Ascend/driver/lib64:$LD_LIBRARY_PATH

# 2. 加载自定义算子动态库（aclnn 符号）
for d in ${INSTALL_DIR}/opp/vendors/customize/op_api/lib; do [ -d "$d" ] && export LD_LIBRARY_PATH=$d:$LD_LIBRARY_PATH; done
```

> **两条都必须设置**：
> - 缺少 driver 路径 → `Can't find valid libascend_hal.so` → `Device profiling is not supported on current chip`
> - 缺少 op_api 路径 → `symbol lookup error: aclnn*GetWorkspaceSize`

## 5.2 上板调优（msprof op）

在测试可执行文件所在目录（`[OpName]_AclNNInvocation/output`）执行：
```bash
cd "<OpName>_AclNNInvocation/output"
msprof op --output=./output_data ./[executable_name]
```

不加 `--aic-metrics` 时**默认采集全部指标**，生成以下结果目录：
```
OPPROF_{timestamp}_XXX/
├── ArithmeticUtilization.csv   # 算术利用率
├── L2Cache.csv                 # L2 缓存命中率
├── Memory.csv                  # 全局内存带宽
├── MemoryL0.csv                # L0 内存带宽
├── MemoryUB.csv                # UB 内存带宽
├── OpBasicInfo.csv             # 基础信息：Task Duration、Block Dim、Op Type
├── PipeUtilization.csv         # 流水线利用率：各管道占比
├── ResourceConflictRatio.csv   # 资源冲突率
├── dump/
└── visualize_data.bin          # 可导入 MindStudio Insight 可视化
```

如只需采集特定指标，使用 `--aic-metrics` 筛选：
```bash
msprof op --aic-metrics=PipeUtilization --output=./output_data ./[executable_name]
```

**常用参数**：
| 参数 | 说明 |
|------|------|
| `--output` | profiling 数据输出目录 |
| `--aic-metrics` | 筛选采集项，不配置则采集全部。可选：`PipeUtilization`、`Memory`、`MemoryL0`、`MemoryUB`、`ArithmeticUtilization`、`L2Cache`、`ResourceConflictRatio` |
| `--launch-count=N` | 采集 N 次内核启动后停止（建议 ≥ 3 取均值） |
| `--kill=on` | 采集完成后自动终止被测进程 |

**注意事项**：
- 使用 `msprof op`（不是 `msprof`），前者专门用于算子级 profiling；`msprof op` 底层调用 `msopprof`

**已知陷阱**：

| 问题 | 现象 | 解决 |
|------|------|------|
| LD_LIBRARY_PATH 未设 driver 路径 | `Can't find valid libascend_hal.so` / `Device profiling is not supported on current chip` | 见 5.1（driver + op_api 两条都必须设）|
| LD_LIBRARY_PATH 未设 op_api 路径 | `symbol lookup error: aclnn*GetWorkspaceSize` | 见 5.1 |
| `--kernel-name` 不匹配 | profiling 输出为空 | **不要用 `--kernel-name`** 过滤；或先不带过滤跑一次，从输出获取真实内核名（含哈希后缀，如 `OpName_8d3f2a3af7507515d8ff348f27914b6c_0`）|
| libcust_opapi.so 缺符号 | 直接运行也报 symbol lookup error | 重新安装当前算子的 `.run` 包：`bash build_out/<op_snake>_opp_*.run`，例如 `bash build_out/add_opp_ubuntu_aarch64.run`（需 `ASCEND_OPP_PATH`）|
| 被测入口只 launch 1 次 kernel | `--warm-up=5` 或 `--launch-count=100 --warm-up=5` 后没有 `OpBasicInfo.csv`，或提示 `No profiling data dumped` | 对单次 launch 的 AclNNInvocation 入口使用 `--launch-count=1 --warm-up=0`；若要采多次均值，应先把测试入口改成循环 launch，再设置 warm-up |
| 共享盘 input 文件短暂缺失或 0 bytes | `msprof op` 日志出现 `input ... bytes mismatch: got 0` / `cannot open ./input/caseX_*.bin`，但精度测试本身已通过 | 在每个 performance case 采集前重新生成该 case 的输入文件，写完后 `flush + fsync`，并轮询校验文件大小等于期望字节数；失败 case 单独重采，不要用缺失 CSV 生成 `perf_report.json` |

## 5.3 解析 profiling 结果

```bash
# 查看基础信息（Task Duration、Block Dim、Op Type）
cat ./output_data/OPPROF_*/OpBasicInfo.csv

# 查看流水线利用率
cat ./output_data/OPPROF_*/PipeUtilization.csv

# 查看内存带宽
cat ./output_data/OPPROF_*/Memory.csv
```

`../scripts/parse_msprof_csv.py` 和 `../scripts/compare_profiling.py` 可直接传入 `OPPROF_*` 目录、包含 CSV 的目录，或上层采集保留的父目录（如 `output/profiling/final/case_0`）；脚本会递归定位最新的 `OpBasicInfo.csv` 并从同级目录读取其他 CSV。

脚本只把列名同时包含 `Task` 和 `Duration` 的字段作为主性能指标；如果 `OpBasicInfo.csv` 只有其它 duration 字段（如 host/wait/elapsed duration），必须视为缺少 `Task Duration(us)`，不得替代用于保留/回退判断。`compare_profiling.py` 遇到任一侧缺少主指标时必须返回非 0。

**关键指标解读**：
| CSV 文件 | 关键指标 | 含义 | 优化方向 |
|----------|---------|------|---------|
| PipeUtilization | `aiv_vec_ratio` | Vector 管道利用率 | 越高越好，< 30% 说明计算未饱和 |
| PipeUtilization | `aiv_scalar_ratio` | Scalar 管道利用率 | 越低越好，> 50% 说明标量计算过多 |
| PipeUtilization | `aiv_mte2_ratio` | MTE2 (GM→UB) 利用率 | 高 = 搬运密集，考虑合并搬运或增大 tile |
| PipeUtilization | `aiv_mte3_ratio` | MTE3 (UB→GM) 利用率 | 同上 |
| PipeUtilization | `aiv_icache_miss_rate` | 指令缓存未命中率 | > 20% 考虑减少代码分支 |
| OpBasicInfo | `Task Duration(us)` | 单次内核执行时间 | 优化前后对比的核心指标 |
| Memory | 读写带宽 | GM 带宽利用率 | 低 = 搬运未饱和，考虑增大 tile |
| MemoryUB | UB 读写量 | UB 内存访问模式 | 辅助判断是否有冗余搬运 |
| ResourceConflictRatio | 资源冲突率 | 多管道竞争资源 | 高 = 流水调度不均 |

**指标解读基线（参考值，辅助判断"是否正常"）**：

| 算子类型 | 典型 Scalar% | 典型 Vec% | 典型 MTE2% | 说明 |
|---------|-------------|----------|-----------|------|
| 纯数据搬运（scatter/gather/reverse 等）| 50-60% | < 5% | 15-25% | Scalar 主导正常，循环控制和地址计算开销 |
| 计算密集（Norm、Activation 等）| < 20% | 40-70% | 10-20% | Vec 应当主导 |
| 搬运密集（大 Tile Elementwise）| < 15% | 10-30% | 40-60% | MTE2 主导 |

## 5.4 基于 profiling 数据的优化决策

根据 profiling 结果，确定优化方向：

| Profiling 特征 | 诊断 | 优化策略 |
|----------------|------|---------|
| Scalar > 50%, Vec < 10% | 标量瓶颈 | 应用优化 18（标量预计算到 Tiling）、优化 19（消除分支） |
| MTE2 > 40%, Vec < 20% | 搬运瓶颈 | 应用优化 5（增大搬运量）、优化 6（stride 搬运）、优化 17（行合并） |
| Vec > 60%, MTE2 < 10% | 计算瓶颈 | 应用优化 13（归约指令优化）、优化 2（流水重叠） |
| MTE2 ≈ Vec ≈ 30%+ | 较均衡 | 应用优化 2（double buffer 流水）效果最大 |
| iCache miss > 20% | 指令缓存压力 | 减少代码分支、简化模板实例化 |
| ResourceConflict 高 | 管道竞争 | 调整 barrier 粒度、错开搬运与计算时序 |

如果 profiling 数据揭示了新的优化空间，回到 Step 2 应用对应优化，然后重新执行 Step 3-5。

## 5.5 CUR / BUR 计算

CUR / BUR 是判定"是否接近硬件上限"的两把尺。配合 5.3 / 5.4 使用。

### 硬件规格（静态参考，运行时真实值读 `$WORKDIR/environment.json`）

| 芯片 | AI Core 数 | UB 可用 | GM 带宽 |
|------|-----------|---------|---------|
| Ascend910B1 | 32 | 192KB | 查官方规格后填入 |
| Ascend910B2 | 24 | 192KB | ~1.5TB/s |
| Ascend910B3 | 20 | 192KB | ~1.5TB/s |
| Ascend910B4 | 20 | 192KB | 查官方规格后填入 |
| Ascend910_93 | 20 | 192KB | ~1.5TB/s |
| Ascend950 | 64 | 240KB | 查官方规格后填入 |

> 表中缺官方规格的数据不得用于 BUR 结论；先查当前设备官方规格或运行时报告，拿不到证据时只报告原始 msprof 指标。

### CUR（计算利用率）— Cube 类算子用

**公式**：`CUR = 实际 FLOPs/s ÷ Peak FLOPs/s`

**Peak FLOPs 表**：

| 芯片 | FP16/BF16 Peak | FP32 Peak |
|------|---------------|-----------|
| Ascend910B1 | 378.88 TFLOPs/s | 查官方规格后填入 |
| Ascend910B2 | 353.89 TFLOPs/s | 查官方规格后填入 |
| Ascend910B3 | 294.91 TFLOPs/s | 查官方规格后填入 |
| Ascend910B4 | 270.00 TFLOPs/s | 查官方规格后填入 |

> FP32 Peak 未纳入默认 CUR 计算。只有拿到当前 SoC 官方峰值或可信环境基线后，才允许在 `optimization_report.md` 写 FP32 CUR。

**算子 FLOPs 公式**：

| 算子类型 | FLOPs |
|---------|------|
| MatMul (M×K @ K×N) | 2 × M × N × K |
| Batched MatMul | 2 × B × M × N × K |
| FlashAttention (BNSD) | 2 × B × N × S_q × S_kv × D × 2（含 QK^T 和 Score×V）|

> FlashAttention 含 causal mask 时乘 0.5 稀疏系数。

**解读**：

| CUR 范围 | 评价 |
|---------|------|
| < 20% | 远未饱和，有较大优化空间 |
| 20% ~ 60% | 中等水平，检查 Tiling 和流水线 |
| > 60% | 接近硬件极限，优化空间有限 |

> **阈值性质**:以上三档是基于昇腾架构**经验值**的优化候选**启发**,不是硬性强制门槛。
> - CUR < 20% / BUR > 80% → **列入待优化候选清单**(进入 op-perf Step 5.3 检查是否真的可优化),不等于必须优化
> - 基线 CUR > 60% 时优化收益通常 < 5%,**可在 `optimization_report.md` 标 `optimization_ceiling: near_peak`** 后接受 Phase 4 基线为最终结果,不强制继续优化

### BUR（带宽利用率）— 硬件资源

**判定阈值：> 80% 即为瓶颈**。从 msprof op 的 CSV 获取：

| 资源 | 含义 | 数据来源 |
|------|------|---------|
| MTE2 | GM→UB 搬入通道 | PipeUtilization.csv `aiv_mte2_ratio` |
| MTE3 | UB→GM 搬出通道 | PipeUtilization.csv `aiv_mte3_ratio` |
| L0A | Cube 输入 A 缓存 | MemoryL0.csv |
| L0B | Cube 输入 B 缓存 | MemoryL0.csv |
| L0C | Cube 输出缓存 | MemoryL0.csv |

> `../scripts/parse_msprof_csv.py` 自动标注超阈值项（`*** 瓶颈 ***` 标记）。
