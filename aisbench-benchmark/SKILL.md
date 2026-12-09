---
name: aisbench-benchmark
description: 规划和运行 vllm bench（serve、throughput、latency）或 AISBench（ais_bench、aisbench_auto_tools_prefix）推理基准，覆盖单实例、数据并行和 PD 分离，以及吞吐、流式时延和 Prefix Cache 命中率。标准数据集精度使用原生评测配置，部署和 profiling 仅在任务另有要求时处理。
---

# vLLM 与 AISBench 基准测试

## 选择工具

| 目标 | 入口 |
| --- | --- |
| 用户指定 vLLM benchmark，或已有 vLLM 基线需沿用 | 在线服务用 `vllm bench serve`。本地引擎吞吐或单批时延分别用 `vllm bench throughput` 或 `vllm bench latency`。读 [vLLM 运行说明](references/vllm.md)。 |
| AISBench 性能压测，尤其是统计 Prefix Cache 指标 | 优先使用 [aisbench_auto_tools_prefix](https://github.com/rayn-zzz/aisbench_auto_tools_prefix)。读 [AISBench 性能与缓存测量](references/aisbench.md)。工具缺失时，先找可复用环境或在已授权范围内准备隔离副本。 |
| 用户指定原生 AISBench、数据集或请求协议超出封装能力，或需要官方标准数据集精度 | 用原生 `ais_bench`，为该轮指定配置、数据集和输出目录。读 [原生 AISBench](references/aisbench-native.md)。性能场景回退时记录原因，并保留同等的负载和可取得的指标。 |

用户指定工具时沿用。用户只给性能目标且已有可比基线时优先复用原工具。无基线时，常规 vLLM 在线服务可用 `vllm bench serve`。若主要目标是 Prefix Cache 命中率，走 AISBench 封装路径。

## 配置与核对

1. 确认服务版本、实际模型 ID、请求路由、目标协议、tokenizer 和缓存状态。单实例使用服务入口，多副本使用被测的网关或指定副本，PD 分离使用现有 PD 路由入口。直接打 D 的调试实验注明直连 D。请求路由与 metrics 采集端点分别记录。
2. 固定输入/输出长度及其口径、数据集与顺序、并发上限、正式请求数、请求速率、流式状态、采样参数和重试设置。并发与总请求数独立。例如并发 1、请求 4 表示顺序执行 4 条。对比保持同一工具与相同方法，每轮只改变实验变量。
3. 用小样本核对健康状态、请求路径、实际 token 长度、失败和结果字段。按实验目标分别定义服务预热、共享前缀预热及正式测量窗口。测冷缓存时确认正式前未使用该前缀，并关闭会填入该前缀的预热。记录各阶段请求数和实际缓存状态。
4. 每个测试配置用独立的输出目录。确认正式阶段终态、成功/失败/超时/重试数、输入/输出 token 分布和统计区间后再引用结果。必要时用同模型、同实例且无其他流量的服务计数器交叉核对请求数，区分探测、预热、正式和重试。凭据使用环境已有机制并从命令和结果中脱敏。

报告实际工具及版本、拓扑和目标、正式命令和配置、负载、预热、实际请求数、关键吞吐与时延及单位、结果路径。流式 TTFT、TPOT、ITL 保留各自的指标定义和所需分位数。明确缺失或不可比的字段。复用已有服务与运行证据，按用户要求管理服务生命周期。
