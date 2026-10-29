# 平台环境

> 架构知识为静态参考，适用所有 A2/A3 芯片。硬件规格和软件版本由 `op-ascend-env` 运行时检测自动填充到工作目录的副本。

---

## 架构知识（A2/A3 通用）

### AI Core 结构

A2（910B 系列）和 A3（910C/910_93 系列）均采用分离模式（separated mode）：
- `Cube Core` 和 `Vector Core` 是独立的执行资源，各有独立的 `Scalar` 调度器
- `AIC` 指 Cube 侧，`AIV` 指 Vector 侧
- 1 个逻辑 AI Core = 1 Cube core + 2 Vector cores（1:2 分组）
- `cube_core_cnt = ai_core_cnt`，`vector_core_cnt = ai_core_cnt * 2`

示例：
- `ai_core_cnt=24` → `cube_core_cnt=24`，`vector_core_cnt=48`
- `ai_core_cnt=20` → `cube_core_cnt=20`，`vector_core_cnt=40`

### 存储层次

| 存储单元 | 用途 |
|---------|------|
| L0A / L0B | Cube 输入 buffer |
| L0C | Cube 输出 / 累加 buffer |
| UB | Vector 和 Scalar 的输入输出工作空间 |
| L1 | GM 与 Cube 本地 buffer 之间的暂存 |
| BT Buffer | 矩阵计算的 bias 存储 |
| FP Buffer | FixPipe 相关参数（量化、ReLU 等） |

### 传输引擎

| 引擎 | 搬运路径 |
|------|---------|
| MTE1 | L1 → L0A/L0B，L1 → BT |
| MTE2 | GM → L1，GM → L0A/L0B，GM → UB |
| MTE3 | UB → GM |
| FixPipe | L0C → GM/L1，L1 → FP Buffer |

### 典型数据流

- **Vector 路径**：`GM → UB → Vector → UB → GM`
- **Cube 路径**：`GM → L1 → L0A/L0B → Cube → L0C → FixPipe → GM`
- **Cube 备选路径**：`GM → L1 → L0A/L0B → Cube → L0C → FixPipe → L1`

---

## 硬件规格

（由 op-ascend-env 自动填充）

## 软件版本

（由 op-ascend-env 自动填充）
