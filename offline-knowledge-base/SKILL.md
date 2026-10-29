---
name: offline-knowledge-base
description: 昇腾（Ascend）大模型部署离线知识库。当用户在昇腾 NPU（Atlas A2/A3/300I，CANN 环境）上运行 vLLM / vllm-ascend 时，为故障诊断、性能优化、性能测评三大场景提供离线、可检索的官方文档与代码知识。适用于报错排查、精度异常(NaN/Inf)、吞吐/延迟调优、显存优化、benchmark 与模型评测等问题。检索全部基于本地文件，无需联网。
---

# 昇腾大模型离线知识库（Ascend LLM Offline KB）

本 skill 是一个**纯离线**知识库，面向客户现场服务器（无法连外网、可访问内部大模型）在昇腾 NPU 上部署大模型的场景。知识来源均为官方仓库源码与文档，已下载到本地，检索过程**不需要联网**。

## 三大场景

本知识库围绕三个高频现场场景组织：

1. **故障诊断** —— 报错、服务起不来、OOM、精度异常（NaN/Inf/输出漂移）、profiling 采集。
2. **性能优化** —— 吞吐/延迟、显存占用、卡顿、调优参数、并行/通信/算子优化。
3. **性能测评** —— benchmark 压测、精度评测（ais_bench / EvalScope / lm_eval / OpenCompass）、对标。

## 知识来源与可信度

| 来源 | 仓库 | 用途 | 可信度 |
|---|---|---|---|
| **vllm-ascend**（vllm-project/vllm-ascend，main 分支，v0.23.0 时期） | 主源 | 昇腾适配、特性、调度、排障、评测、模型教程 | ★★★★★ 官方 |
| **vllm 基座**（vllm-project/vllm） | 辅助 | benchmark CLI、通用 profiling、节省显存、量化文档 | ★★★★★ 官方 |
| CANN / Ascend 工具仓 | 底层补充 | CANN 运行时/日志/错误码/环境变量、HCCL 通信性能与排障、图引擎 GE、msprof profiling、msprobe 精度、msmonitor 监控、mstt 分析、cann-bench、ATB、AMCT 等 | ★★★★★ 官方（GitCode `cann` 组织 + GitHub `Ascend` 组织 `docs/`，共 406 文件；其中 cann-runtime 的 `error_code_ref/` 全树 88 文件齐全） |

> 全部文档经 `curl` 从 GitHub API 获取（WebFetch/git clone 在受限网络不可用），保存在 `knowledge/` 下。代码文件为原始源码快照。

## 检索工作流（请严格按此顺序）

> 现场无外网。不要尝试 WebFetch / 联网搜索。全部用本地 Grep + Read。

### 第 1 步：先查路由表，定位文件

**无论用户问什么，第一步永远是读路由表：**

```
references/knowledge_index.md
```

该文件按"场景 → 关键词 → 文件"组织。根据用户问题：

- 先判断属于哪个**场景**（故障诊断 / 性能优化 / 性能测评）——查"场景总览"表，拿到首选目录。
- 再用问题中的**关键词**在对应分类表里匹配，拿到具体文件路径。
- 路由表末尾有"关键工具/名词速查"列表，列出了 grep 时最有效的术语。

### 第 2 步：精读定位到的文件

Read 路由表给出的文件路径（相对 skill 根目录，形如 `knowledge/01-fault-diagnosis/service_profiling_guide.md`）。

### 第 3 步：需要时用关键词全库 grep 扩展检索

如果路由表没能直接命中，或需要更全的信息，在 `knowledge/` 下 grep 关键术语：

```bash
# 例：用户问 msprobe 怎么用
grep -rl "msprobe\|PrecisionDebugger\|aclgraph_dump" knowledge/

# 例：用户问某个环境变量含义（注意：该变量名没有 ENABLE_ 段，grep 前缀更稳）
grep -rn "VLLM_ASCEND_FUSION_OP_TRANSPOSE_KV_CACHE_BY_BLOCK" knowledge/

# 例：用户问某模型怎么跑
grep -rli "deepseek\|qwen3\|glm4" knowledge/08-model-tutorials/
```

命中文件后 Read 全文。grep 的有效关键词见 `knowledge_index.md` 末尾的速查表。

**限定目录以降噪**：当问题明确属于某场景时，把 grep 范围限到对应分类目录，避免被其他目录里"偶然提到该词"的文件淹没。典型例子——查 benchmark/压测时，模型教程（`08-model-tutorials/`）几乎都会出现 latency/throughput 数字，会刷掉大量噪声命中，因此 benchmark 类查询应优先 grep `03-performance-evaluation/` 与 `07-benchmarks-and-examples/`，仅在找不到时再扩大到全库。

## 目录结构

```
offline-knowledge-base/
├── SKILL.md                      ← 本文件（入口）
├── PROVENANCE.md                 ← 来源审核文档（每个源仓库的 URL/方法/落盘/可信度，供人审核）
├── references/
│   └── knowledge_index.md        ← 路由表（检索起点，必读）
└── knowledge/                    ← 866 个知识文件，按 11 类组织
    ├── 01-fault-diagnosis/          故障诊断（profiling/msprobe/精度诊断/环境收集/FAQ/benchmark/执行时长）
    ├── 02-performance-optimization/ 性能优化（系统调优 jemalloc/numactl/profiling/benchmark）
    ├── 03-performance-evaluation/   性能评测（ais_bench/EvalScope/lm_eval/OpenCompass）
    ├── 04-deployment-and-config/    部署与配置（安装/快速启动/Dockerfile/MindIE Motor/Volcano）
    ├── 05-feature-guides/           特性指南（graph_mode/flash_attention/quantization/投机解码/并行/KV/调度…）
    ├── 06-design-documents/         设计文档（ACL Graph/调度重构/prepare_inputs/EPLB/KV Pool…源码级）
    ├── 07-benchmarks-and-examples/   基准与示例代码（vllm-ascend benchmarks + vllm 基座 bench CLI/源码/文档）
    ├── 08-model-tutorials/          模型教程（DeepSeek/Qwen/GLM/Kimi/MiniMax/InternVL/LLaVA…）
    ├── 09-general-and-faq/          通用与 FAQ（支持矩阵/README/开发者指南）
    ├── 10-env-vars-reference/       环境变量与配置（最高频：additional_config.md + envs.py）
    └── 11-cann-tools/              CANN/Ascend 工具仓（底层权威：msprof/msprobe/msmonitor/mstt/cann-runtime/cann-hccl/cann-ge/cann-docs/cann-bench/ATB/AMCT/ops-test-kit/ascend-docs/torch-npu，725 个 md / 732 个全扩展名文件）
```

## 最常被问到的几类问题 → 直接去处

- **"有哪些环境变量/配置开关？这个开关是什么意思？"**
  → `knowledge/10-env-vars-reference/additional_config.md`（配置项全表，最权威）
  → `knowledge/10-env-vars-reference/envs.py`（环境变量定义源码，含默认值）

- **"服务起不来 / 报错 / OOM，怎么排查？"**
  → `knowledge/01-fault-diagnosis/faqs.md` + `collect_env.py`
  → 先用 `collect_env.py` 收集环境信息（torch/torch_npu/CANN/驱动版本）

- **"怎么采集性能数据/profiling？"**
  → `knowledge/01-fault-diagnosis/service_profiling_guide.md`（`--profiler-config`、`/start_profile`、`/stop_profile`）

- **"输出有 NaN/Inf，精度不对，怎么诊断？"**
  → `knowledge/01-fault-diagnosis/msprobe_accuracy_diagnosis_guide.md`（msprobe、L0/L1/mix、`PrecisionDebugger`、`aclgraph_dump`）

- **"吞吐/延迟怎么调优？"**
  → `knowledge/02-performance-optimization/optimization_and_tuning.md`（jemalloc、numactl 绑核、`LD_PRELOAD`、OS 配置）
  → 对应特性文件 `knowledge/05-feature-guides/`（如 `flash_attention.md`、`kv_cache_cpu_offload.md`、`speculative_decoding.md`）

- **"怎么做 benchmark / 压测？"**
  → `knowledge/07-benchmarks-and-examples/benchmarks/scripts/run-performance-benchmarks.sh`
  → `knowledge/07-benchmarks-and-examples/vllm-base-docs/benchmarking_cli.md`（`vllm bench latency|throughput|serve` 全参数）

- **"某模型在昇腾上怎么跑？"**
  → `knowledge/08-model-tutorials/` 下按模型名找文件

- **"多卡通信慢 / 快慢卡 / HCCL 报错 / `HCCL_*` 环境变量？"**
  → `knowledge/11-cann-tools/cann-hccl/`：性能分析 `docs__zh__user_guide__perf_analysis__*.md`（快慢卡/交换机拥塞）、故障诊断 `docs__zh__user_guide__fault_diagnosis__*.md`、环境变量 `docs__zh__user_guide__hccl_env__HCCL_*.md`（30+）

- **"CANN 运行时报错 / 错误码 EH/EK/EZ / 怎么看日志 / `ASCEND_*` 运行时变量？"**
  → `knowledge/11-cann-tools/cann-runtime/`：`docs__zh__error_code_ref__*`、`docs__zh__log_ref__*`、`docs__zh__env_vars__ASCEND_*.md`

- **"OOM / 算子执行错 / 进程卡死或中断 / AI Core 错误 / 精度溢出？"**
  → `knowledge/11-cann-tools/cann-docs/docs__zh__troubleshooting__*.md`（30+ 排查案例）+ `cann-oam-tools/docs__zh__asys__*`（coredump/stack/trace 解析）

- **"profiling 发现瓶颈后怎么定位根因（高耗时函数/cache miss/线程切换/内存碎片）？"**
  → `knowledge/11-cann-tools/msprof/*.md`（17 篇 best-practices 定位指南，扁平命名：`code_high_latency_function.md`/`cpu_cache_miss_conflict.md`/`kernel_thread_switching.md`/`memory_fragmentation.md` 等）

- **"CANN 图引擎环境变量 / DUMP_GE_GRAPH / LLM DataDist / 编译慢？"**
  → `knowledge/11-cann-tools/cann-ge/docs__zh__user_guides__env_vars__*.md`、`dump__*`、`llm_datadist__*`

## 重要提醒

1. **配置项以 `additional_config.md` 为准，环境变量以 `envs.py` 为准。** vllm-ascend 正从环境变量迁移到 `--additional-config` JSON 配置；两处都查，以源码/配置文件为准，文档可能滞后。
2. **现场版本可能不同。** 知识快照取自 v0.23.0 时期的 main 分支。如遇行为与文档不符，提醒用户核对其实际安装版本（可用 `collect_env.py`）。
3. **知识库是参考，不是执行。** 给用户的命令、参数、配置示例，先在本库核对后再建议，并说明其依据文件。涉及不可逆操作（修改环境变量、重启服务、删数据）时先与用户确认。
4. 文件内中英混杂：vllm-ascend 官方文档以英文为主、部分有 zh_CN 翻译；本库尽量保留双版本。grep 时中英文关键词都试。
5. **`11-cann-tools/` 文件名约定**：保留了原始仓库路径，`/` 用 `__` 替代（例 `docs/zh/env_vars/ASCEND_GLOBAL_LOG_LEVEL.md` → `docs__zh__env_vars__ASCEND_GLOBAL_LOG_LEVEL.md`）。按仓名分子目录（`cann-runtime/`、`cann-hccl/`、`cann-ge/`、`cann-docs/`、`msprof/`、`msprobe/`…）。查 CANN 底层（运行时/通信/图引擎/日志/错误码/环境变量）时先查 `knowledge_index.md` 的 11-cann-tools 章节，再 grep `11-cann-tools/`。该类是 01/02/03 三大场景的底层权威补充——vllm-ascend 文档点到为止处，这里有官方组件级说明。
6. **`11-cann-tools/` 场景相关性裁剪与断链现状（2026-08-21 更新）**：本轮按"故障诊断/性能优化/性能测评"三场景相关性，裁剪了纯 SDK API 参考深度树——`cann-asc-devkit`（SIMT/SIMD 算子开发 API 全树 837 文件）、`cann-ge` 的 `dflow`/`llm_datadist_api` 子树（DataFlow/LlmDataDist C++ 类 API ~513 文件）、`cann-runtime` 通用 `api_ref` 签名段（device/context/stream/内存管理/Structs/Enums 等 32 文件）、`cann-hccl` 的 `comm_op_interface`（AllGather/AllReduce 等通信算子签名 15 文件）等，共 revert 1427 个 untracked 深度树文件（`scripts/revert_depth_trees.py` 幂等可复跑，仅删 untracked、不碰已提交基线）。**保留**了服务三场景的文档：`cann-docs` troubleshooting（193）、`cann-hccl` 环境变量/排障/性能分析、`cann-runtime` FAQ/错误码/异常处理、`cann-ge` 环境变量/dump/llm_datadist_dev、`cann-oam-tools`、`msprof`/`msprobe`/`mstt`/`msmonitor` 全量、`cann-cann-recipes-infer` 推理设计文档（5）等 324 个场景文件。KB 由 592 → 866 文件。**错误码全树在库**——`cann-runtime/docs__zh__error_code_ref/` 下 88 文件 + 6 个 `*-Errors.md` 索引页链接已扁平重写、0 断链（`scripts/fix_index_links.py` 幂等可复跑）。**残余断链现状**：裁剪前 genuine-missing 因深度树交叉引用发散至 5290；裁剪后 `scripts/find_broken_links.py` 报告 genuine-missing **1195** / path-mismatch **705**（审计留底 `scripts/revert_audit.txt`）。残余断链**绝大部分指向已按场景裁剪的 SDK API 参考树**——这是**主动裁剪、非拉取失败**，保留链接作面包屑，命中时向用户说明该 SDK 签名页未收录（可按需到对应仓库 `scripts/.clones/` 全量副本取用）。缺失文件清单可随时重跑 `scripts/find_broken_links.py` 评估。
