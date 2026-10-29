# shared/ 路由表

> 按需读取索引。先查本表定位文件，再展开具体内容，避免全文吞读。
>
> **使用方式**：从各 `op-*` skill 根目录使用 `../op-dev/shared/<file>.md`；若当前已在 `op-dev/shared/` 内，直接读同目录文件。

---

## 按编排阶段

| Phase | 对应子 skill | 主用文件 | 辅用 |
|---|---|---|---|
| Phase 0 环境准备 | `op-ascend-env` | `platform.md`（模板 + 回填占位）<br>`python_numpy_discovery.md`（Python/NumPy 本地发现协议） | — |
| Phase 1 设计 | `op-design` | `experience.md`（算子类型 / UB 预算 / 分块 / 流水线 / 多核 / Workspace）<br>`memory.md`（Tiling 策略）<br>`tiling_family_patterns.md`（向量切分族路由契约，含 row-resident、row-batch、side-input resident 字段）<br>`test_matrix_example.md`（用例规模公式） | `api_best_practices.md`（API 路线 / 对齐 / precision / Reduce / transpose / 小行合并 / UB 常驻设计护栏） / `vector_tiling_reference.md`（向量细节，按需；归约后逐元素输出需读） / `code_patterns.md` / `INDEX.md` |
| Phase 2 代码生成 | `op-code-gen` | `hard-constraints.md`（显式错误类 + #8-#14 沉默故障必守）<br>`memory.md`（文件结构 / Kernel 入口 / 同步规则）<br>`code_patterns.md`（按算子类型选模式）<br>`tiling_family_patterns.md`（向量字段完整性校验，含 row-resident、row-batch、side-input resident 代码生成护栏）<br>`api_best_practices.md`（DataCopy / 小行合并 / Buffer / Pipeline / Cast / Reduce / transpose API 护栏与 API inventory 证据表） | `vector_tiling_reference.md`（按需） / `experience.md` / `known_issues.md` |
| Phase 3 测试工程 | `op-test-gen` | `test_matrix_example.md`（用例规模公式）<br>`tiling_family_patterns.md`（向量分支覆盖契约） | — |
| Phase 4 编译 + 部署 + 修复 | `op-compile-debug` | 编译失败 → `code_patterns.md`（编译期 API 易错点）<br>运行失败 → `known_issues.md`<br>精度失败 → `hard-constraints.md` #8-#14（沉默故障）→ `precision_debug.md`<br>API 参数 / 同步 / 对齐 / Cast / Reduce 问题 → `api_best_practices.md`<br>`platform.md`（硬件规格）<br>`python_numpy_discovery.md`（测试 Python 发现协议） | `experience.md` |
| Phase 5 性能优化 | `op-perf` | 静态审查 + profiling 驱动 → op-perf 私有 `optimization_patterns.md` + `msprof_guide.md`（Phase 5 专属）<br>精度守门（回退判据）→ `hard-constraints.md` #8-#14（沉默故障）+ `known_issues.md` 精度陷阱<br>API 替换和流水优化 → `api_best_practices.md`<br>归约后逐元素输出 → row-resident / fast-path 瘦身检查 | `code_patterns.md`（正确写法基线）|
| Phase 6 官网基线 | `op-dev` | `finalization.md`（官网对应判定 / SKIPPED / 官方基线对比） | `official_baseline_template.md` |
| Phase 7 交付收束 | `op-dev` | `finalization.md`（user_guide / 交付文件） | `development_record_template.md` |

---

## 按算子类型

| 算子类型 | 入口模板 | 关键参考 |
|---|---|---|
| Vector 简单（Add / Mul / Cast） | `code_patterns.md` 模式 1「Vector 标准入口」 | `tiling_family_patterns.md` 的 `elewise` 契约；`api_best_practices.md` 的 Arithmetic / Cast / repeatTime 规则；`code_patterns.md` BinaryRepeatParams 模式 |
| Vector 广播（Broadcast 类） | `code_patterns.md` 模式 1「Vector 标准入口」 | `tiling_family_patterns.md` 的 `broadcast` 契约；`api_best_practices.md` 的 `BinaryRepeatParams` / `DataCopyPad` 规则；必要时读 `vector_tiling_reference.md` |
| Vector 归约（Sum / Max / Mean） | `code_patterns.md` 模式 1「Vector 标准入口」 | `tiling_family_patterns.md` 的 `reduction` 契约；`api_best_practices.md` 的 Reduce / precision 规则；`code_patterns.md` SoftmaxFlashV2 模式；FP16/BF16 路径见 `hard-constraints.md` #11 |
| Vector 归一化（RMSNorm / LayerNorm） | `code_patterns.md` 模式 1「Vector 标准入口」 | `tiling_family_patterns.md` 的 `reduction` 契约与 row-resident / row-batch / side-input resident 字段；`vector_tiling_reference.md` §3.4；`experience.md` UB 预算 §2；`test_matrix_example.md` 示例 1 |
| Vector 数据重排（小通道转置） | `code_patterns.md` 模式 1「Vector 标准入口」 | `tiling_family_patterns.md` 的 `conversion` 契约；`api_best_practices.md` 的 transpose / Gather 规则；必要时读 `vector_tiling_reference.md` |
| Cube 纯矩阵乘 | `code_patterns.md` 模式 2a「Cube 标准入口」 | Matmul 高阶 API（`hard-constraints.md` #3） |
| MIX（MatMul + Vector 后处理） | `code_patterns.md` 模式 2b「MIX 标准入口」 | `mix_fusion_patterns.md`（按 `fusion_subtype` 区分单 MatMul epilogue、双 MatMul、Attention）；`experience.md` 流水线 §4 / Workspace §6；MIX 同步模式 |
| Attention 类（双 MatMul + SoftMax） | `../../op-code-gen/assets/attention_template/` 整套 | `mix_fusion_patterns.md` 的 `mix_dual_bmm_softmax`；`experience.md` Attention 模板 §9；`code_patterns.md` 三缓冲流水线模式 |
| 数据重组（Scatter / Gather） | `code_patterns.md` 模式 1「Vector 标准入口」 | `known_issues.md` [P2] 多核 False Sharing |

> 路线隔离要求：
> `Vector`、`Cube`、`MIX` 是三条不同主线。
> `Vector` 默认是 `CopyIn / Compute / CopyOut` + AIV；
> `Cube` 默认是 `MatmulApiTiling|MultiCoreMatmulTiling` + `REGIST_MATMUL_OBJ` + AIC；
> `MIX` 需要单列处理 AIC/AIV 分工与同步，不能把 MatMul 后处理继续塞进纯 Cube 路径。

---

## 按症状（调试时，op-compile-debug 用）

| 症状 | 第一站 | 第二站 |
|---|---|---|
| 编译失败 | `code_patterns.md` 编译期 API 章节 | grep 错误关键词 |
| 输出全 0 / 随机 / 等于输入 | `hard-constraints.md` #10 (EnQue/DeQue) → `precision_debug.md` 症状表 | `known_issues.md` UB 内存与 Buffer 同步 |
| 精度大面积超差 | `precision_debug.md` 症状表 → 二分调试 | `experience.md` 精度调试纪律 §7 |
| 边界 case 超差 | `hard-constraints.md` #9 (Compare 256B) → `precision_debug.md` 边界条目 | `code_patterns.md` 尾块对齐模式 |
| FP16 差但 FP32 通过 | `hard-constraints.md` #11 (FP16 升 FP32) | `precision_debug.md` Cast RoundMode 条目 |
| RMSNorm / LayerNorm / Softmax 比预期慢 | `op-perf/references/optimization_patterns.md` 的 row-resident 与 fast-path 瘦身章节 | `tiling_family_patterns.md` / `vector_tiling_reference.md` 检查每行 GM 读次数、`xFp32` 复用和 TilingData 字段 |
| API 参数 / 对齐 / 同步用法不确定 | `api_best_practices.md` 快速决策表和第 13 节 | 本地官方 API 文档变体强检 |
| 核挂起 / 超时 | `precision_debug.md` Buffer 配对条目 | `known_issues.md` UB 内存与 Buffer 同步 |
| 构建过但运行报错 0x50100001 | `known_issues.md` [P0] aclInit / LD_LIBRARY_PATH | — |
| 精度偶发失败 | `precision_debug.md` 接近阈值条目 | `experience.md` 反面教训 §8 |

---

## 文件清单

| 文件 | 用途 |
|---|---|
| `INDEX.md`（本文件） | 路由表 |
| `hard-constraints.md` | 显式错误 + 沉默故障（op-code-gen 必读 / op-compile-debug 修精度时对照） |
| `experience.md` | 可泛化的设计决策启发 |
| `memory.md` | 通用规则知识（文件结构 / Kernel 入口 / Tiling / Debug） |
| `tiling_family_patterns.md` | 向量算子切分族路由、设计输出契约、代码生成护栏、测试覆盖契约 |
| `vector_tiling_reference.md` | 向量切分内部细节参考（公式、分支规则、缓冲区方程，按需读取） |
| `mix_fusion_patterns.md` | C/V 融合模式参考（单 MatMul epilogue、双 MatMul、Attention 三缓冲、workspace 和同步护栏） |
| `code_patterns.md` | CANN 开源仓的具体代码模式（14+ 节） |
| `api_best_practices.md` | AscendC API 最佳实践：DataCopyPad、小行多行合并、UB 常驻、repeatTime、TQue/TBuf、Pipeline、Cast、Reduce、transpose/Gather、bank conflict 触发项 |
| `known_issues.md` | 运行期问题速查（精度陷阱 / UB 同步 / aclnn 错误码 / 部署相关运行失败） |
| `precision_debug.md` | 精度问题症状-决策树-修复 |
| `test_matrix_example.md` | 用例规模公式 + 三类算子示例矩阵 |
| `platform.md` | 静态架构知识 + 硬件规格占位（op-ascend-env 回填） |
| `python_numpy_discovery.md` | Python / NumPy 本地解释器发现协议 |
| `finalization.md` | Phase 6/7 交付收束与用户手册协议 |
| `official_baseline_template.md` | 官网基线判定报告模板 |
| `development_record_template.md` | 开发记录模板 |
| `workflow_state.md` | op-dev 上下文归档规则与工作区目录结构 |
