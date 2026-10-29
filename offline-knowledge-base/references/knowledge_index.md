# Knowledge Index — Ascend LLM 离线知识库

> 用途：这是知识库的"目录与路由表"。当你拿到一个问题时，先在此表中按关键词/场景定位文件，再去 `knowledge/` 下精读对应文件。所有路径相对本 skill 根目录（即 `knowledge/...`）。
> 来源：vllm-ascend 官方仓库（main 分支，v0.23.0 时期）为主，vllm 基座仓库 benchmarks/docs 为辅。均为官方源码与文档。
> **新鲜度**：本快照拉取于 2026-08-21，对齐 vllm-ascend v0.23.0 时期 main 分支 + CANN 工具仓（GitCode `cann` 组织 master）。共 866 个 `.md` 知识文件（全扩展名 918，11 类；其中 `11-cann-tools/` 725 个 `.md`）；`11-cann-tools/cann-runtime/docs__zh__error_code_ref/` 全树 88 文件已于同日补齐（6 错误子目录齐全，6 个 `*-Errors.md` 索引链接已扁平化、0 断链）。现场安装版本若不同（可用 `collect_env.py` 核对），文档可能滞后于实际——遇行为与文档不符时以现场版本为准，并向用户说明差异。

---

## 场景总览（三大场景 → 首选文件）

| 场景 | 首选文件 |
|---|---|
| **故障诊断**（报错/异常/精度异常/NaN/Inf/服务起不来/OOM） | `knowledge/01-fault-diagnosis/` 全部 + `knowledge/10-env-vars-reference/` + `knowledge/09-general-and-faq/faqs.md` + 底层补充：`knowledge/11-cann-tools/` 11.4 runtime / 11.7 cann-docs troubleshooting / 11.1 msprof / 11.2 msprobe / 11.5 hccl fault_diagnosis |
| **性能优化**（吞吐/延迟/显存/卡顿/调优参数） | `knowledge/02-performance-optimization/` + `knowledge/05-feature-guides/` + `knowledge/10-env-vars-reference/additional_config.md` + 底层补充：`knowledge/11-cann-tools/` 11.1 msprof / 11.5 hccl perf_analysis+hccl_env / 11.6 ge / 11.3 msmonitor+mstt |
| **性能测评**（benchmark/精度评测/压力测试/对标） | `knowledge/03-performance-evaluation/` + `knowledge/07-benchmarks-and-examples/` + 底层补充：`knowledge/11-cann-tools/` 11.8 cann-bench / 11.10 ascend-docs（框架集成评测） |

---

## 01-fault-diagnosis 故障诊断

定位报错、环境问题、精度异常的诊断流程与工具。

| 关键词 / 触发场景 | 文件 |
|---|---|
| 服务性能数据采集、Ascend PyTorch Profiler、`--profiler-config`、`/start_profile`、`/stop_profile`、`torch_profiler_dir`、profiling 采集与分析 | `knowledge/01-fault-diagnosis/service_profiling_guide.md` |
| 各阶段执行时长、`VLLM_ASCEND_MODEL_EXECUTE_TIME_OBSERVE`、`ProfileExecuteDuration`、`capture_async`/`pop_captured_sync`、异步设备耗时观测 | `knowledge/01-fault-diagnosis/profile_execute_duration.md` |
| 精度异常、NaN/Inf、输出漂移、权重/激活/feature map dump、msprobe、L0/L1/mix、`PrecisionDebugger`、`aclgraph_dump`、mindstudio-probe | `knowledge/01-fault-diagnosis/msprobe_accuracy_diagnosis_guide.md` |
| 环境信息收集（`collect_env.py`，提交 issue / 排障前收集 torch/torch_npu/CANN/驱动版本） | `knowledge/01-fault-diagnosis/collect_env.py` |
| 常见问题、支持的设备型号（Atlas A2/A3/300I）、docker 镜像获取、版本 FAQ 链接 | `knowledge/01-fault-diagnosis/faqs.md`（同 `knowledge/09-general-and-faq/faqs.md`） |
| benchmark 方法论（也用于诊断性能是否达标） | `knowledge/01-fault-diagnosis/performance_benchmark.md` |
| 全部环境变量（排障时常被问"有哪些开关"） | `knowledge/10-env-vars-reference/envs.py` + `additional_config.md` |

## 02-performance-optimization 性能优化

| 关键词 / 触发场景 | 文件 |
|---|---|
| 系统级调优、jemalloc 内存分配器、numactl/CPU 绑核、OS 配置、镜像加速、`LD_PRELOAD` | `knowledge/02-performance-optimization/optimization_and_tuning.md` |
| profiling 采集与瓶颈定位（优化前置步骤） | `knowledge/01-fault-diagnosis/service_profiling_guide.md`（02 目录同名文件为指引桩） |
| benchmark 方法论、E2E latency/throughput、固定 QPS online serving | `knowledge/01-fault-diagnosis/performance_benchmark.md`（02 目录同名文件为指引桩） |
| vllm 基座：节省显存策略 | `knowledge/07-benchmarks-and-examples/vllm-base-docs/conserving_memory.md` |
| vllm 基座：profiling 指南（PyTorch profiler 通用用法） | `knowledge/07-benchmarks-and-examples/vllm-base-docs/profiling.md` |
| 全部调优开关（`enable_flashcomm1`/`enable_mlapo`/`weight_nz_mode`/`enable_fused_mc2`/`enable_reduce_sample`/`enable_static_kernel` 等） | `knowledge/10-env-vars-reference/additional_config.md` |
| 具体特性优化（见 05-feature-guides 各项） | `knowledge/05-feature-guides/` |

## 03-performance-evaluation 性能测评

| 关键词 / 触发场景 | 文件 |
|---|---|
| ais_bench 推理 benchmark、性能压测工具 | `knowledge/03-performance-evaluation/using_ais_bench.md` |
| EvalScope 评测框架 | `knowledge/03-performance-evaluation/using_evalscope.md` |
| lm-eval-harness（lm_eval）评测 | `knowledge/03-performance-evaluation/using_lm_eval.md` |
| OpenCompass 评测 | `knowledge/03-performance-evaluation/using_opencompass.md` |
| vllm-ascend 自带 benchmark 脚本与运行脚本 | `knowledge/07-benchmarks-and-examples/benchmarks/` |
| vllm 基座 `vllm bench` CLI 全量参数（latency/throughput/serve） | `knowledge/07-benchmarks-and-examples/vllm-base-docs/benchmarking_cli.md` |
| 参数扫描（sweep，多配置批量压测） | `knowledge/07-benchmarks-and-examples/vllm-base-docs/benchmarking_sweeps.md` |
| 性能看板/CI 可视化 | `knowledge/07-benchmarks-and-examples/vllm-base-docs/benchmarking_dashboard.md` |
| vllm bench CLI 源码（latency/throughput/serve/sweep 入口） | `knowledge/07-benchmarks-and-examples/vllm-base-benchmarks/vllm-cli/` |
| backend 请求工具（serving 压测用的请求发送） | `knowledge/07-benchmarks-and-examples/vllm-base-benchmarks/backend_request_func.py` |

---

## 04-deployment-and-config 部署与配置

| 关键词 / 触发场景 | 文件 |
|---|---|
| 安装 vllm + vllm-ascend、CANN 镜像、pip 源 | `knowledge/04-deployment-and-config/installation.md` |
| 快速启动（最小示例，online/offline） | `knowledge/04-deployment-and-config/quick_start.md` |
| 入门导航 | `knowledge/04-deployment-and-config/getting_started.md` |
| 部署导览 | `knowledge/04-deployment-and-config/deployment_guide.md`（**桩**，仅一行标题；部署导航实质内容见 `getting_started.md`） |
| MindIE Motor 后端 | `knowledge/04-deployment-and-config/using_mindie_motor.md` |
| Volcano / kthena 部署 | `knowledge/04-deployment-and-config/using_volcano_kthena.md` |
| 各芯片 Dockerfile 构建配方（A3/A5/310p/通用） | `knowledge/04-deployment-and-config/Dockerfile*` |

## 05-feature-guides 特性指南（优化与排障常查）

> 这里是"某个特性怎么开/什么参数/有什么限制"的主索引。

| 特性 | 文件 |
|---|---|
| graph_mode 图模式 / NPU graph | `graph_mode.md` |
| flash_attention 闪存注意力 | `flash_attention.md` |
| quantization 量化 | `quantization.md` |
| speculative_decoding 投机解码 | `speculative_decoding.md` |
| expert_parallelism_load_balancer EPLB | `expert_parallelism_load_balancer.md` |
| large_scale_ep 大规模专家并行 | `large_scale_ep.md` |
| cpu_binding CPU 绑核 | `cpu_binding.md` |
| Fine_grained_TP 细粒度张量并行 | `Fine_grained_TP.md` |
| pipeline_parallel / context_parallel / sequence_parallelism | `pipeline_parallel.md` / `context_parallel.md` / `sequence_parallelism.md` |
| dynamic_chunk_pipeline_parallel 动态分块流水并行 | `dynamic_chunk_pipeline_parallel.md` |
| epd_disaggregation PD 分离 | `epd_disaggregation.md` |
| kv_pool / kv_cache_cpu_offload / layerwise KV | `kv_pool.md` / `kv_cache_cpu_offload.md` / `layerwise_kv_pool.md` |
| recompute_cpu_offload / sleep_mode | `recompute_cpu_offload.md` / `sleep_mode.md` |
| short_request_first 短请求优先 | `short_request_first.md` |
| batch_job_aware_scheduler / batch_invariance | `batch_job_aware_scheduler.md` / `batch_invariance.md` |
| dyntra_lb 动态负载均衡 | `dyntra_lb.md` |
| netloader / rfork / ucm / lmcache / lora / structured_output / Ai_QoS | 对应同名 .md |

（全部位于 `knowledge/05-feature-guides/`）

## 06-design-documents 设计文档（深入机制/源码级排障）

> 当问题涉及"为什么这样设计/源码流程"时查这里。

| 主题 | 文件 |
|---|---|
| ACL Graph / NPU graph 机制 | `ACL_Graph.md` / `npugraph_ex.md` |
| 自定义 aclnn 算子接入 | `add_custom_aclnn_op.md` |
| 调度器重构 / 平衡调度 | `balance_schedule_refactor.md` |
| ModelRunner prepare_inputs（调度输入流程） | `ModelRunner_prepare_inputs.md` |
| EPLB swift balancer / model_runner_v2_eplb | `eplb_swift_balancer.md` / `model_runner_v2_eplb.md` |
| KV Cache Pool / 层级与稀疏 KV 卸载 | `KV_Cache_Pool_Guide.md` / `layerwise_and_sparse_kv_cache_offloading.md` |
| context_parallel / cpu_binding / disaggregated_prefill / dynamic_chunked_pipeline / patch / quantization | 对应同名 .md |

（全部位于 `knowledge/06-design-documents/`）

## 07-benchmarks-and-examples 基准与示例代码

| 内容 | 路径 |
|---|---|
| vllm-ascend benchmark 运行脚本 `run-performance-benchmarks.sh` | `knowledge/07-benchmarks-and-examples/benchmarks/scripts/` |
| 测试用例配置（latency/serving/throughput） | `knowledge/07-benchmarks-and-examples/benchmarks/tests/` |
| 离线推理示例（NPU / TP2 / 长序列 / sleep mode / metrics） | `knowledge/07-benchmarks-and-examples/examples/offline_inference_*.py` |
| 离线数据并行 / 权重加载 / 重载 / embed | `examples/offline_data_parallel.py` / `offline_weight_load.py` / `offline_reload_weight.py` / `offline_embed.py` |
| PD 分离推理 / 离线外部启动器 | `examples/offline_disaggregated_prefill_npu.py` / `offline_external_launcher.py` |
| DSD k_tuner（投机解码 k 调参） | `examples/offline_DSD_k_tuner/` |
| 310 分片权重导出 | `examples/save_sharded_state_310.py` |
| vllm 基座 benchmark 脚本与 CLI 源码 | `knowledge/07-benchmarks-and-examples/vllm-base-benchmarks/` |
| vllm 基座场景文档（cli/sweeps/dashboard/conserving_memory/profiling/docker/quantization/engine_args） | `knowledge/07-benchmarks-and-examples/vllm-base-docs/` |

## 08-model-tutorials 模型教程

> 客户问"某模型在昇腾上怎么跑/有什么特殊参数/精度对齐"时查这里。包含 DeepSeek、Qwen、GLM、Kimi、MiniMax、InternVL、LLaVA、gpt-oss 等系列，以及 PD 分离 Mooncake、ray、投机解码等特性教程。
> 全部位于 `knowledge/08-model-tutorials/`，文件名即模型/特性名（共 53 文件；`index.md` 为桩）。

### 模型 → 教程对照表

> 客户报出模型名时，按下表定位文件；每篇教程结构一致：支持特性 / 前置（权重、硬件 Atlas 800 A2/A3 配比）/ 安装（Docker）/ 部署 / 精度与性能评测。

| 系列 | 模型 | 文件 |
|---|---|---|
| **DeepSeek** | R1 | `knowledge/08-model-tutorials/DeepSeek-R1.md` |
| | V3 / 3.1 | `DeepSeek-V3.1.md` |
| | V3.2（sparse attention） | `DeepSeek-V3.2.md` |
| | V4-Flash | `DeepSeek-V4-Flash.md` |
| | V4-Pro | `DeepSeek-V4-Pro.md` |
| | OCR-2 | `DeepSeekOCR2.md` |
| **Qwen3 MoE** | 235B-A22B / 30B-A3B / Coder-30B-A3B | `Qwen3-235B-A22B.md` / `Qwen3-30B-A3B.md` / `Qwen3-Coder-30B-A3B.md` |
| | Dense（0.6B–32B） / Next | `Qwen3-Dense.md` / `Qwen3-Next.md` |
| **Qwen3.5/3.6/3.8** | 397B-A17B / 35B-A3B / 2.4T-A95B / 27B | `Qwen3.5-397B-A17B.md` / `Qwen3.6-35B-A3B.md` / `Qwen3.8-2.4T-A95B.md` / `Qwen3.8-27B.md` |
| | 27B(Qwen3.5+3.6) / Dense(2B/4B/9B) | `Qwen3.5-27B-Qwen3.6-27B.md` / `Qwen3.5-Dense.md` |
| **Qwen3 多模态** | ASR-1.7B / Embedding / Reranker | `Qwen3-ASR-1.7B.md` / `Qwen3-Embedding.md` / `Qwen3-Reranker.md` |
| **Qwen3-VL** | 235B-A22B-Instruct / 30B-A3B-Instruct | `Qwen3-VL-235B-A22B-Instruct.md` / `Qwen3-VL-30B-A3B-Instruct.md` |
| | Embedding / Reranker | `Qwen3-VL-Embedding.md` / `Qwen3-VL-Reranker.md` |
| | Qwen-VL-Dense（8B/32B） | `Qwen-VL-Dense.md` |
| | Qwen2.5-Math-RM-72B | `Qwen2.5-Math-RM-72B.md` |
| **GLM** | 4.5/4.6/4.7 | `GLM4.x.md` |
| | 5 / 5.1 / 5.2 | `GLM5.md` / `GLM5.2.md` |
| **Kimi** | K2-Thinking / K2.5 / K2.6 | `Kimi-K2-Thinking.md` / `Kimi-K2.5.md` / `Kimi-K2.6.md` |
| **MiniMax** | M2 / M3 | `MiniMax-M2.md` / `MiniMax-M3.md` |
| **其他模型** | InternVL3.5(38B/241B-A28B) | `InternVL3.5.md` |
| | LLaVA-OneVision-Qwen2-0.5B-OV | `LLaVA-OneVision-Qwen2-0.5B-OV.md` |
| | gpt-oss-120b / Cohere Transcribe | `gpt-oss-120b.md` / `Cohere-Transcribe.md` |
| | Hunyuan-A13B-Instruct / Mixtral-8x7B / Minitron-8B-Base / PaddleOCR-VL | `Hunyuan-A13B-Instruct.md` / `Mixtral-8x7B-Instruct-v0.1.md` / `Minitron-8B-Base.md` / `PaddleOCR-VL.md` |
| | Gemma4 / Hy3-preview / Dots3 Note | `Gemma4.md` / `Hy3-preview.md` / `Dots3-Note.md` |
| **特性教程** | PD 分离单节点（Qwen2.5-VL）/ 多节点（DeepSeek）/ PD 混合（Mooncake 多实例） | `pd_disaggregation_mooncake_single_node.md` / `pd_disaggregation_mooncake_multi_node.md` / `pd_colocated_mooncake_multi_instance.md` |
| | 动态分块流水并行（DeepSeek-V3.1） | `dynamic_chunked_pipeline_parallel.md` |
| | 后缀投机解码 / Ray 分布式（Qwen3-235B-A22B） | `suffix_speculative_decoding.md` / `ray.md` |

## 09-general-and-faq 通用与 FAQ

| 内容 | 文件 |
|---|---|
| FAQ（设备/docker/版本） | `knowledge/09-general-and-faq/faqs.md` |
| 支持的特性矩阵 / 模型矩阵 | `feature_matrix.md` / `supported_features.md` / `supported_models.md` |
| 项目 README（中/英） | `README.md` / `README.zh.md` |
| 开发者指南（NPU 注意事项：tensor item()、内存与性能、patch、模型架构） | `AGENTS_dev_guidelines.md` |

## 10-env-vars-reference 环境变量与配置参考（排障/优化最高频）

| 内容 | 文件 |
|---|---|
| **配置项全表（最权威）**：`enable_flashcomm1`/`enable_mlapo`/`weight_nz_mode`/`enable_fused_mc2`/`enable_reduce_sample`/`enable_static_kernel`/`enable_cpu_binding`/`enable_kv_nz`/`enable_npugraph_ex`/`eplb_*`/`scheduler_config.*`/`mega_moe_max_tokens` 等 | `knowledge/10-env-vars-reference/additional_config.md` |
| 环境变量定义源码（`VLLM_ASCEND_*` / `MSMONITOR_*` / `MAX_JOBS` / `SOC_VERSION` / `ASCEND_HOME_PATH` / `HCCL_SO_PATH` / `DYNAMIC_EPLB` 等，含默认值与说明） | `knowledge/10-env-vars-reference/envs.py` |
| 环境变量文档入口（含迁移说明） | `knowledge/10-env-vars-reference/env_vars.md` |

## 11-cann-tools CANN / Ascend 工具仓（三大场景的底层权威知识）

> **本类是 01/02/03 三大场景的"底层补充"**。当问题深入到 CANN 运行时、HCCL 通信、算子/图引擎、profiling 原理、错误码、环境变量时，vllm-ascend 文档往往只点到为止，这里给出官方组件级权威说明。全部来自 GitCode `cann` 组织与 GitHub `Ascend` 组织的官方源码仓 `docs/`。
> 文件名保留了原始路径，`/` 用 `__` 替代（例 `docs/zh/env_vars/ASCEND_GLOBAL_LOG_LEVEL.md` → `docs__zh__env_vars__ASCEND_GLOBAL_LOG_LEVEL.md`）。全部位于 `knowledge/11-cann-tools/<仓名>/`。

### 11.1 msprof — profiling 分析（性能诊断核心，★ 故障诊断 + 性能优化）

> Ascend 官方 profiling 工具。17 篇 best_practices 是"profiling 发现某瓶颈后怎么定位根因"的金矿。位于 `knowledge/11-cann-tools/msprof/`（文件扁平命名，原名 `docs/zh/best_practices/*.md` → `*.md`）。

| 关键词 / 触发场景 | 文件 |
|---|---|
| profiling 最佳实践总览 | `msprof/README.md`、`msprof/basic_cases.md` |
| 代码高耗时函数定位 | `msprof/code_high_latency_function.md` |
| 通信地址错配 | `msprof/communication_address_misalignment.md` |
| CPU cache miss 冲突 | `msprof/cpu_cache_miss_conflict.md` |
| CPU 线程频繁切换 | `msprof/cpu_thread_frequent_switching.md` |
| 小 batch dispatch 性能 | `msprof/dispatch_small_batch_performance.md` |
| GIL 锁抢占 | `msprof/gil_lock_preemption.md` |
| IRQ 中断 | `msprof/irq_interruption.md` |
| kernel 线程切换 | `msprof/kernel_thread_switching.md` |
| 内存碎片 | `msprof/memory_fragmentation.md` |
| 内存泄漏 | `msprof/memory_leak.md` |
| 算子编译耗时 | `msprof/operator_compilation_latency.md` |
| pthread 锁等待 | `msprof/pthread_lock_wait.md` |
| Python GC 高耗时 | `msprof/python_gc_high_latency.md` |
| sync API 频繁调用 | `msprof/sync_api_frequent_call.md` |
| syscall 高耗时 | `msprof/syscall_high_latency.md` |
| profiling 数据解析/字段含义 | `msprof/msprof_parsing_instruct.md`、`msprof/profile_data_file_references.md`、`msprof/extended_functions.md` |
| 快速上手/安装 | `msprof/quick_start.md`、`msprof/msprof_install_guide.md` |

### 11.2 msprobe — 精度诊断（★ 故障诊断，NaN/Inf/精度漂移）

> 官方精度调试工具，dump 权重/激活/feature map、aclgraph dump、精度比对。位于 `knowledge/11-cann-tools/msprobe/`（文件扁平命名，原名 `docs/zh/dump/*.md`、`accuracy_compare/*.md` → `*.md`）。

| 关键词 / 触发场景 | 文件 |
|---|---|
| 快速上手 / overview / 安装 | `msprobe/pytorch_quick_start.md`、`msprobe/overview.md`、`msprobe/msprobe_install_guide.md` |
| dump 数据（pytorch/aclgraph/kernel/offline/infer） | `msprobe/pytorch_data_dump_instruct.md`、`msprobe/aclgraph_dump_instruct.md`、`msprobe/pytorch_kernel_dump_instruct.md`、`msprobe/infer_offline_dump_instruct.md`、`msprobe/vllm_dump_instruct.md` |
| dump 配置 json | `msprobe/config_json_introduct.md`、`msprobe/config_json_examples.md`、`msprobe/data_parse_instruct.md`、`msprobe/debugger_save_instruct.md` |
| 精度比对 / 可视化 | `msprobe/pytorch_accuracy_compare_instruct.md`、`msprobe/offline_data_compare_instruct.md`、`msprobe/pytorch_visualization_instruct.md`、`msprobe/infer_compare_result.md` |
| FAQ | msprobe repo 仅含 en 指南；FAQ 见 `msprobe/faq.md`（若有）——主要疑难见 cann-docs troubleshooting |

### 11.3 msmonitor / mstt — NPU 运行监控与分析（性能优化 + 故障诊断）

> msmonitor = NPU 运行时监控（显存/利用率/温度/功耗）；mstt(msprof_analyze) = profiling 自动分析与 advisor。位于 `knowledge/11-cann-tools/msmonitor/` 与 `mstt/`（均扁平命名，子目录如 `profiler/msprof_analyze/advisor/` 已展平为 `*.md`；advisor/cluster_analyse/compare_tools 的 README 因重名未留存，内容见 `custom_analysis_guide.md`）。

| 关键词 / 触发场景 | 文件 |
|---|---|
| NPU 监控（npumonitor/nputrace/dynolog） | `msmonitor/npumonitor_instruct.md`、`msmonitor/nputrace_instruct.md`、`msmonitor/dynolog_instruct.md`、`msmonitor/dyno_instruct.md`、`msmonitor/monitor_feature.md` |
| msmonitor 安装/快速上手/FAQ/基础案例 | `msmonitor/install_guide.md`、`msmonitor/msmonitor_quick_start.md`、`msmonitor/faq.md`、`msmonitor/msmonitor_basic_cases.md` |
| MindSpore 适配 | `msmonitor/mindspore_adapter_instruct.md` |
| msprof_analyze 自动分析/recipe | `mstt/overview.md`、`mstt/README.md`、`mstt/custom_analysis_guide.md`、`mstt/development_workflow.md`、`mstt/recipe_output_format.md`、`mstt/pytorch_mstt_quick_start.md` |
| 集群时间汇总/对比 | `mstt/cluster_time_summary.md`、`mstt/cluster_time_compare_summary.md` |

### 11.4 cann-runtime — CANN 运行时（★ 故障诊断：日志/环境变量/错误码/内存）

> ACL Runtime 层：环境变量、日志、错误码、内存管理、dump、profiling API。位于 `knowledge/11-cann-tools/cann-runtime/`。

| 关键词 / 触发场景 | 文件 |
|---|---|
| Runtime 编程模型/总览 | `docs__zh__quick_start__Runtime_overview.md`、`Runtime_programming_model.md` |
| **运行时环境变量**（`ASCEND_GLOBAL_LOG_LEVEL`/`ASCEND_GLOBAL_EVENT_ENABLE`/`ASCEND_RT_VISIBLE_DEVICES`/`ASCEND_COREDUMP_SIGNAL`/`ASCEND_PROCESS_LOG_PATH` 等） | `docs__zh__env_vars__ASCEND_GLOBAL_LOG_LEVEL.md` 等（12 个 env_vars 文件） |
| **日志系统**（级别设置/查看 trace 日志/重启日志进程/FAQ） | `docs__zh__log_ref__log_overview.md`、`setting_log_levels.md`、`viewing_logs_ep.md`、`viewing_trace_logs.md`、`restarting_log_processes.md`、`faq.md` 等 |
| **错误码**（ACL `EH` / Profiling `EK` / Dump `EP` / FE `E2xxx` / RTS `EE`+`WE` / TEfusion `E4xxx`+`W4xxx` / 执行 `EZ2001`） | `docs__zh__error_code_ref__*` 扁平文件集（88 文件，6 个错误类别各带 `*-Errors.md` 索引、0 断链）；详见本文末「错误码 → 诊断文件反向查表」 |
| 内存管理 API（dump/profiling/错误上报/日志 API） | `docs__zh__api_ref__11_memory_management.md`、`18_dump_configuration.md`、`19_profiling_data_collection.md`、`22_error_reporting_APIs.md`、`23_log_APIs.md` |

### 11.5 cann-hccl — HCCL 集合通信（★ 性能优化 + 故障诊断）

> 多卡通信性能与排障：perf_analysis（快慢卡、交换机拥塞、算子行为）、fault_diagnosis（建链/通信域/任务执行失败）、hccl_env（30+ HCCL_* 环境变量）。位于 `knowledge/11-cann-tools/cann-hccl/`。

| 关键词 / 触发场景 | 文件 |
|---|---|
| **通信性能分析**（分析流程/数据采集/快慢卡/交换机拥塞/算子行为） | `docs__zh__user_guide__perf_analysis__*.md`（analysis_flow/perf_data_collect/perf_data_analysis/slow_fast_card_analysis/switch_congestion_loss/profiling_op_behavior/typical_op_behavior） |
| **通信故障诊断**（建链/通信域初始化/rank_table/任务执行/环境配置错 EI0001） | `docs__zh__user_guide__fault_diagnosis__*.md`（debug_thinking/cluster_info_nego/comm_domain_init_flow/param_link_stage/rank_table_load_fail/task_exec_stage/env_config_error_EI0001） |
| **HCCL 环境变量**（`HCCL_IF_IP`/`HCCL_SOCKET_IFNAME`/`HCCL_BUFFSIZE`/`HCCL_ALGO`/`HCCL_RDMA_TC`/`HCCL_INTRA_PCIE_ENABLE`/`HCCL_DETERMINISTIC`/`HCCL_OP_EXPANSION_MODE` 等 30+） | `docs__zh__user_guide__hccl_env__*.md`（每个 HCCL_* 一文件 + performance_related/reliability_related/network_related/debug_related 分组总览） |
| HCCL 概念/约束/推荐配置/快速上手/框架集成 | `docs__zh__user_guide__concepts.md`、`constraints.md`、`recommended_config.md`、`quick_start.md`、`framework_integration.md` |
| HCCL 架构简介 | `docs__zh__architecture__architecture-brief.md` |

### 11.6 cann-ge — 图引擎 GE（性能优化：图/dump/llm_datadist/编译）

> Graph Engine：图构建/执行/算子编译环境变量、DUMP_GE_GRAPH、LLM DataDist。位于 `knowledge/11-cann-tools/cann-ge/`。**P3 裁剪后 53 文件**：保留 env_vars(23)/dump(2)/llm_datadist_dev(py+cpp 指南 12)/atc_tools/offline_compile/understanding_ge_format/architecture；裁剪 `dflow/`(402)、`llm_datadist_api/`(97)、`api/graph_engine_api/`、`design/modules/` 等**纯 SDK 类参考深度树**（513 文件，按场景相关性未收录——如需 C++ 类签名查上游 `cann/ge` 仓）。

| 关键词 / 触发场景 | 文件 |
|---|---|
| **GE 环境变量**（`DUMP_GE_GRAPH`/`DUMP_GRAPH_PATH`/`ENABLE_ACLNN`/`GE_USE_STATIC_MEMORY`/`TE_PARALLEL_COMPILER`/`MAX_COMPILE_CORE_NUMBER`/`MULTI_THREAD_COMPILE`/`IGNORE_INFER_ERROR` 等） | `docs__zh__user_guides__env_vars__*.md`（每个变量一文件 + graph_building/graph_execution/operator_building 分组） |
| 图 dump | `docs__zh__user_guides__dump__README.md`、`readable_dump.md` |
| LLM DataDist 开发指南（大模型权重分布，py+cpp） | `docs__zh__user_guides__llm_datadist__llm_datadist_dev__*.md`（python/cpp 指南各 6）。**注**：`llm_datadist_api/` C++ 类 API 深度树已按场景裁剪、未收录 |
| 离线编译/GE 格式/架构 | `offline_compile.md`、`understanding_ge_format_from_semantics_to_api.md`、`docs__zh__design__architecture.md` |

### 11.7 cann-docs — CANN 主文档（★ 故障诊断：故障排查 + 环境变量总表）

> CANN 官方主文档仓 `docs/zh/`：troubleshooting 故障排查库（OOM/算子执行/精度/crash/dump/日志等 30+ 案例）与 env-vars 总表。位于 `knowledge/11-cann-tools/cann-docs/`。

| 关键词 / 触发场景 | 文件 |
|---|---|
| **故障排查总览/工具/通用诊断** | `docs__zh__troubleshooting__00_troubleshooting.md`、`troubleshooting_tools.md`、`common_diagnostic_operations.md` |
| **OOM/内存**（收集/分析/排查） | `docs__zh__troubleshooting__collect_memory_oom_info.md`、`memory_oom_analysis.md`、`memory_oom_troubleshooting.md` |
| **进程中断/卡死**（收集/排查） | `collect_process_interrupt_info.md`、`collect_process_stuck_info.md`、`process_interrupt_troubleshooting.md`、`process_stuck_troubleshooting.md` |
| **AI Core 错误**（分析/排查/算子执行错/信息收集） | `ai_core_error_analysis.md`、`ai_core_error_troubleshooting.md`、`ai_core_operator_execution_error.md`、`collect_ai_core_error_info.md` |
| **算子问题**（执行/精度/crash） | `operator_execution_issues.md`、`single_operator_coredump_analysis.md`、`operator_precision_issues.md`、`atomic_add_precision_overflow.md` |
| **dump 失败 / 查看 C++ 栈 / 显存统计** | `dump_data_failed.md`、`view_python_c_cpp_stack.md`、`view_cann_memory_stats.md`、`view_device_process_mem_stats.md` |
| 日志分析典型案例 / 错误码参考 / 案例集 | `log_analysis_typical_cases.md`、`error_code_ref.md`、`troubleshooting_case_collection.md`、`typical_cases.md` |
| 第三方 ASan 内存错 / 系统环境硬件 | `third_party_asan_memory_error.md`、`system_env_hardware_issue.md` |
| **CANN 环境变量总表**（`ASCEND_DUMP_PATH`/`ASCEND_WORK_PATH`/`ASCEND_CACHE_PATH`/`ASCEND_CUSTOM_OPP_PATH`/`NPU_COLLECT_PATH`/dump 系列/`hccl_env.md` 等） | `docs__zh__env_vars__*.md`（README + 各变量 + `_dump_*.md`） |

### 11.8 cann-cann-bench — NPU 算子/内核 benchmark（★ 性能测评）

> CANN 官方 benchmark 框架：design（架构：orchestrator/evaluator/kernel_eval/perf_collection/precision_comparison/multi_card）、guide（quick_start/auto_pipeline/custom_benchmark/triton_ascend）、spec。位于 `knowledge/11-cann-tools/cann-cann-bench/`。

| 关键词 / 触发场景 | 文件 |
|---|---|
| **benchmark 架构设计**（orchestrator/evaluator/kernel_eval/micro 选择/性能采集/精度比对/多卡并行/报告） | `docs__design__*.md`（benchmark_orchestrator_architecture/evaluator_design/kernel_eval_architecture/micro_benchmark_selection/perf_collection_design/precision_comparison_design/multi_card_parallel_analysis/report_design/module_panorama） |
| **使用指南**（快速上手/auto_pipeline agent/自定义 benchmark 接入/triton_ascend/提交规则/版本策略） | `docs__guide__*.md`（quick_start/auto_pipeline_usage/auto_pipeline_agent_integration/custom_benchmark_integration/triton_ascend_quick_start/submission_rules/version_policy） |
| benchmark 规范 / cases yaml 规范 | `docs__spec__benchmark_spec.md`、`cases_yaml_spec.md` |
| 变更日志 / retry 设计 | `docs__changelog.md`、根 `retry_design.md` |

### 11.9 cann-cann-recipes-infer — 推理配方（性能优化 + 部署）

> 推理配置/MTP/在线切分权重/新模型接入清单。位于 `knowledge/11-cann-tools/cann-cann-recipes-infer/`。

| 关键词 / 触发场景 | 文件 |
|---|---|
| 推理配置指南 / MTP 模型 / 在线切分权重 / 新模型清单 | `docs__common__inference_config_guide.md`、`mtp_model_guide.md`、`online_split_weight_guide.md`、`new_model_checklist.md` |

### 11.10 其他 CANN 工具仓（按需）

| 仓 | 内容 | 路径 |
|---|---|---|
| **cann-oam-tools** | O&M：msaicerr（AI Core 错误/dump 解析）、asys（coredump/coretrace/stack/trace 解析、健康检查、故障信息采集）、profiling、env-vars（`PROFILING_MODE`/`PROFILING_OPTIONS`）、hccl_test | `cann-oam-tools/docs__zh__msaicerr__*.md`、`docs__zh__asys__*.md`、`docs__zh__env-vars__*.md` |
| **cann-ascend-transformer-boost (ATB)** | 算子库机制/开发指南/FAQ/日志调试/编译 | `cann-ascend-transformer-boost/docs__ATB_mechanisms.md`、`development_guide.md`、`faq.md`、`logging_and_debugging.md`、`compile_and_build.md` |
| **cann-ops-test-kit** | 算子测试：dump 调试/精度比对/性能测试/确定性计算/离线数据/跨芯片校验 | `cann-ops-test-kit/docs__*.md`（Dump_Debug/Precision_Comparison/Performance_Testing/Deterministic_Compute/Offline_Data_Prepare_and_Import/XPU_Cross_Check） |
| **cann-amct** | 模型压缩/量化（AMCT Pytorch LLM、算法简介、压缩概念） | `cann-amct/docs__zh__AMCT_Pytorch_LLM.md`、`algorithm_brief.md`、`compression_concepts.md` |
| **cann-asc-devkit** | AscendC 算子开发套件。**P3 裁剪：整仓未收录**——SIMT/SIMD/Utils API 参考深度树（837 untracked 文件）按场景相关性裁剪、不服务三场景；仅留 4 个 committed meta/README。如需算子开发 API 查上游 `Ascend/asc-devkit` | `cann-asc-devkit/` 仅 `README*`/`CHANGELOG*` 等 meta（committed 4） |
| **ascend-docs (Ascend/docs)** | 框架集成快速上手：lm_evaluation/opencompass/lm_deploy/sglang/vllm-ascend/pytorch/transformers | `ascend-docs/*.rst`（各框架 index/install/quick_start） |
| **torch-npu (Ascend/pytorch)** | torch_npu 兼容性/支持矩阵/推理 benchmark | `torch-npu/COMPATIBILITY*.md`、`SUPPORT*.md`、`README*.md` |

---

## 关键工具/名词速查（grep 时用这些词最有效）

- **NPU 监控/系统**：`npu-smi`、`msmonitor`、`msmonitor_use_daemon`、`ASCEND_HOME_PATH`、`HCCL_SO_PATH`、`SOC_VERSION`
- **Profiling**：`Ascend PyTorch Profiler`、`MS Service Profiler`、`--profiler-config`、`/start_profile`、`/stop_profile`、`torch_profiler_dir`、`torch_profiler_with_stack`、`ascend_pt`、`Chrome Tracing`
- **精度诊断**：`msprobe`、`mindstudio-probe`、`PrecisionDebugger`、`dump_config`、L0/L1/mix、`aclgraph_dump`、NaN/Inf
- **调度/并行**：`enable_balance_scheduling`、`recompute_scheduler_enable`、`dyntra_lb`、`short_request_first`、`dynamic_chunked_pipeline`、context parallel、pipeline parallel、tensor parallel、`Fine_grained_TP`、EP / `eplb` / `mega_moe`
- **KV / 显存**：`kv_pool`、`kv_cache_cpu_offload`、`layerwise`、`conserving_memory`、`enable_kv_nz`、`weight_nz_mode`、`sleep_mode`、`recompute_cpu_offload`
- **通信/算子**：`flashcomm1`、`enable_fused_mc2`、`dispatch_ffn_combine`、`enable_mc2_hierarchy_comm`、`enable_prefill_mc2`、`enable_reduce_sample`、`aclnn`、`aclgraph`、`hccl`
- **解码优化**：`speculative_decoding`、`suffix_speculative_decoding`、`rfork`、`enable_static_kernel`、`enable_npugraph_ex`
- **评测**：`ais_bench`、`EvalScope`、`lm_eval`、`OpenCompass`、`vllm bench latency|throughput|serve`、`sweep`

### CANN 底层工具/名词（grep 11-cann-tools 时用）

- **CANN 运行时/日志/错误码**：`ASCEND_GLOBAL_LOG_LEVEL`、`ASCEND_RT_VISIBLE_DEVICES`、`ASCEND_COREDUMP_SIGNAL`、`ASCEND_PROCESS_LOG_PATH`、`ACL-Errors`(`EH`)、`Profiling-Errors`(`EK`)、`Dump-Errors`(`EP`)、`FE-Errors`(`E2xxx`)、`RTS-Errors`(`EE`/`WE`)、`TEfusion-Errors`(`E4xxx`/`W4xxx`)、`EZ2001`、`aclrtMalloc`、`plog`
- **通信（HCCL）**：`HCCL_IF_IP`、`HCCL_SOCKET_IFNAME`、`HCCL_BUFFSIZE`、`HCCL_ALGO`、`HCCL_RDMA_TC`、`HCCL_DETERMINISTIC`、`快慢卡`、`交换机拥塞`、`rank_table`、`comm_domain`
- **图引擎（GE）**：`DUMP_GE_GRAPH`、`ENABLE_ACLNN`、`GE_USE_STATIC_MEMORY`、`TE_PARALLEL_COMPILER`、`LLM DataDist`、`offline_compile`
- **profiling（msprof/mstt）**：`Ascend PyTorch Profiler`、`msprof_analyze`、`advisor`、`recipe`、`cluster_time`、`Chrome Tracing`、`code_high_latency`、`slow_fast_card`
- **精度（msprobe）**：`msprobe`、`PrecisionDebugger`、`aclgraph_dump`、`dump_config`、`accuracy_compare`
- **故障排查（cann-docs）**：`memory_oom`、`process_stuck`、`process_interrupt`、`ai_core_error`、`single_operator_coredump`、`atomic_add_precision_overflow`、`ASAN`
- **CANN 环境变量**：`ASCEND_DUMP_PATH`、`ASCEND_WORK_PATH`、`ASCEND_CACHE_PATH`、`ASCEND_CUSTOM_OPP_PATH`、`NPU_COLLECT_PATH`、`PROFILING_MODE`、`PROFILING_OPTIONS`
- **量化/算子**：`AMCT`、`ATB`、`ascend-transformer-boost`、`ops-test-kit`、`Deterministic_Compute`、`Precision_Comparison`

---

## 错误码 → 诊断文件反向查表

> 现场报错或日志里出现故障码时，先在此表按**前缀**定位对应说明文件所在的子目录与总入口，再精读。所有文件以 `knowledge/11-cann-tools/cann-runtime/docs__zh__error_code_ref__<类别>__<码>_<原因>.md` 扁平命名（无子目录）。
> **覆盖现状（2026-08-21 补齐）**：`docs/zh/error_code_ref/` 全树已完整拉取——共 **6 个子目录 88 个文件**，前缀齐全（`EH` ACL / `EK` Profiling / `EP` Dump / `E2xx` FE / `EE`+`WE` RTS / `E4xx`+`W4xx` TEfusion / `EZ2001` 执行错误）。每个子目录的 `*-Errors.md` 均为可用的目录索引（81 条链接已扁平化、全部指向本地同目录文件、0 断链）。**报错码不在下表时，直接按前缀进入对应子目录逐文件查；或 grep 该码字符串命中 `fault_diagnosis` 流程文件的引用文本。**

### 按前缀路由到子目录总入口

| 故障码前缀 | 含义 / 组件 | 子目录总入口（相对技能根） | 码范围 |
|---|---|---|---|
| **EH** | ACL 错误（参数/空指针/文件/资源/不支持） | `…/docs__zh__error_code_ref__ACL-Errors__ACL-Errors.md` | EH0001–EH0014（14 码） |
| **EK** | Profiling 错误 | `…/docs__zh__error_code_ref__Profiling-Errors__Profiling-Errors.md` | EK0001–EK0007、EK0201–EK0204、EK9999 |
| **EP** | Dump 错误（配置/文件/参数） | `…/docs__zh__error_code_ref__Dump-Errors__DUMP-Errors.md` | EP0001–EP0008（8 码） |
| **E2xxxx** | FE 图编译错误（算子编译/融合/文件） | `…/docs__zh__error_code_ref__FE-Errors__FE-Errors.md` | E20001、E20002、E20003、E20007、E20101、E20103、E21001、E21002、E22001（9 码） |
| **EE** / **WE** | RTS 运行时错误（流同步/模型绑定/上下文/资源） | `…/docs__zh__error_code_ref__RTS-Errors__RTS-Errors.md` | EE1001–EE1023、EE2002、EE4001/4002/4004、WE0001（27 码） |
| **E4xxxx** / **W4xxxx** | TEfusion 融算错误（环境/Python 版本/编译/参数） | `…/docs__zh__error_code_ref__TEfusion-Errors__TEFusion-Errors.md` | E40001–E40024、W40010–W40012（11 码） |
| **EZ2001** | 执行错误（环境变量配置类，单文件） | `…/docs__zh__error_code_ref__EZ2001-Execution_Error.md` | EZ2001 |
| **EI0001** | HCCL 环境变量配置异常（HCCL 仓库，非 runtime） | `knowledge/11-cann-tools/cann-hccl/docs__zh__user_guide__fault_diagnosis__env_config_error_EI0001.md` | EI0001 |

> 路径中 `…/` = `knowledge/11-cann-tools/cann-runtime/docs__zh__error_code_ref__`。每个码对应一个 `__<前缀>-<码>_<原因>.md` 文件，结构与样例一致：报错格式 + 报错示例 + 可能原因 + 解决方法。

### 高频故障码速查（vLLM/Ascend 场景常遇）

| 故障码 | 含义 | 文件（相对技能根） |
|---|---|---|
| **EK0001** | Invalid Argument（profiling） | `…/Profiling-Errors__EK0001-Invalid_Argument.md` |
| **EK0201** / **EK0202** | Resource Error, Insufficient Host Memory | `…/Profiling-Errors__EK0201-…md` / `EK0202-…md` |
| **EK9999** | System Terminated | `…/Profiling-Errors__EK9999-System_Terminated.md` |
| **EH0001** | Invalid Argument（ACL，参数值非法） | `…/ACL-Errors__EH0001-Invalid_Argument.md` |
| **EH0010** | Resource Error, Insufficient Host Memory（ACL OOM） | `…/ACL-Errors__EH0010-Resource_Error_Insufficient_Host_Memory.md` |
| **EP0001** | Dump 配置项非法 | `…/Dump-Errors__EP0001-Config_Error.md` |
| **E20001** | 算子编译失败（FE） | `…/FE-Errors__E20001-Compilation_Error.md` |
| **EE1002** | 流同步超时（运行时卡死） | `…/RTS-Errors__EE1002-Execution_Error_Stream_Synchronize_Timeout.md` |
| **EE1013** | Resource Error, Insufficient Host Memory（RTS OOM） | `…/RTS-Errors__EE1013-Resource_Error_Insufficient_Host_Memory.md` |
| **EE1015** | 驱动版本不匹配 | `…/RTS-Errors__EE1015-Package_Error_Incorrect_Driver_Version.md` |
| **E40002** | Python 版本过低（TEfusion） | `…/TEfusion-Errors__E40002-Environment_Error_Incorrect_Python_Version.md` |
| **EZ2001** | 执行错误（环境变量配置类） | `…/EZ2001-Execution_Error.md` |
| **EI0001** | HCCL 环境变量配置异常 | `knowledge/11-cann-tools/cann-hccl/…/fault_diagnosis__env_config_error_EI0001.md` |

**相关排障流程文件**（按错误类别定位思路，非逐码）：

| 场景 | 文件 |
|---|---|
| AI Core 错误分析 / coredump / coretrace / UB 文件解析 | `knowledge/11-cann-tools/cann-oam-tools/docs__zh__asys__AI_Core_error_analysis.md`、`coredump_files_parsing.md`、`coretrace_files_parsing.md`、`UB_files_parsing.md` |
| HCCL 故障定位（comm_domain / rank_table / cluster_info / task_exec） | `knowledge/11-cann-tools/cann-hccl/docs__zh__user_guide__fault_diagnosis__*.md`（cluster_info_nego / cluster_info_verify_fail / comm_domain_init_flow / rank_table_load_fail / task_exec_stage / param_link_stage / debug_thinking） |
| 各类错误码总入口（链接全部指向本地同目录文件） | `…/ACL-Errors__ACL-Errors.md`、`…/Profiling-Errors__Profiling-Errors.md`、`…/Dump-Errors__DUMP-Errors.md`、`…/FE-Errors__FE-Errors.md`、`…/RTS-Errors__RTS-Errors.md`、`…/TEfusion-Errors__TEFusion-Errors.md` |
