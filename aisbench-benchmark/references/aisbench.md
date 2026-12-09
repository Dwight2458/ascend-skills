# AISBench 性能与缓存测量

首选 [aisbench_auto_tools_prefix](https://github.com/rayn-zzz/aisbench_auto_tools_prefix)。它调用 `ais_bench`，用服务模型 tokenizer 构造普通或重复前缀负载，也可读取兼容的 GSM8K 结构 JSONL。先复用既有 checkout，记录实际 commit，核对 `python3 aisbench_test.py --help`、`ais_bench --help` 和 tokenizer 依赖。包装器的部分版本固定传 `--num-warmups 0`，底层 CLI 必须支持该参数，或使用经过验证的兼容版本。标准精度流程见 [原生 AISBench](aisbench-native.md)。

## 准备隔离运行

在实际压测的 Linux 环境执行。先确认 `python3 -m pip show ais-bench-benchmark` 的 Location 下有 `ais_bench` 的 benchmark 配置和数据集路径，且该安装可写。工具使用 shell 拼接输出路径，选用无空格和 shell 特殊字符的绝对路径。大型负载另核对空间及 inode。

```bash
python3 "$SKILL/scripts/prepare_run.py" \
  --tool-dir "$PREFIX_TOOL" --run-dir "$RUN" \
  --model-name "$MODEL_NAME" --model-path "$TOKENIZER_PATH" \
  --host-ip "$REQUEST_HOST" --host-port "$REQUEST_PORT" \
  --work-path "$AISBENCH_LOCATION"
```

- 助手复制 Python 文件和上游 `GSM8K.jsonl`，修改副本的 `config.py` 并保存 `run_config.json`。原工具 checkout 保持可复用。
- `HOST_IP/HOST_PORT` 是发请求的位置。单实例通常也用它采集 metrics；多副本补上各相关采集地址，PD 指向实际接收请求的 proxy，另用可重复的 `--pod-info host:port` 指定各负责 prefill 的 DP 域 metrics。按测量目标采集对应的唯一实例，只有明确要测 D 或外部 KV 路径时再额外采集相应端点并单列口径。
- 包装器会修改 `WORK_PATH` 下的临时模型配置链接和 GSM8K 数据文件。并行使用独立 AISBench 安装，复用同一个安装时串行。若同一模型端点还有其他服务流量，计数器差值会包含该流量。
- 上游可能打印生成的模型配置。需要鉴权时使用已验证且能够避免输出密钥的路径，否则用 [原生 AISBench](aisbench-native.md) 的隔离配置。

## 普通负载和前缀负载

单并发、四请求、2K 输入/2K 输出的普通用例，先发一个独立预热请求：

```bash
RUN_DIR="$RUN" INPUT_LEN=2048 OUTPUT_LEN=2048 CONCURRENCY=1 DATA_NUM=4 \
  REQUEST_RATE=0 DATASET_TYPE=normal REPEAT_RATE=0 WARMUP=1 WARMUP_DATA_NUM=1 \
  bash "$SKILL/scripts/run_case.sh"
```

- `REQUEST_RATE=0` 表示尽快发压，受并发上限约束。把 `OUTPUT_LEN` 当作生成预算，并从明细确认实际 token 数及 chat 模板开销。长输入或并发变化时按被测目标确定预热，记录外部预热的负载与次数。
- `DATASET_FILE` 可指向固定 GSM8K 结构数据。上游读取该文件实际条数，需截取时先生成指定行数的独立副本。复用同一文件、生成样本或可复现的语料池初始状态与顺序。使用实际设备数设置可选的 `NPU_NUM`，只有配置并确认分母后才引用每卡吞吐。
- 多轮结果需要各自的正式目录。已核对的上游版本只在普通数据分支执行 `--repeat`，包装器汇总通常只采集最后一轮。
- 需要可变长度、回文顺序、thinking 等扩展参数时，在运行副本中直接调用上游 CLI，并按当前版本帮助保留命令和产物。语料池状态 `picked_ids.txt` 会随生成更新，同一个 seed 也可能选到不同前缀。复用确认过的数据文件或在独立副本恢复确定的初始状态。

测热 Prefix Cache 时优先使用工具内建的前缀预跑与计数器采样。下例让前缀预跑和正式数据来自同一次生成，`DP_SIZE` 按实际参与的 DP 域设置：

```bash
RUN_DIR="$RUN" INPUT_LEN=2048 OUTPUT_LEN=256 CONCURRENCY=16 DATA_NUM=64 \
  DATASET_TYPE=prefix_cache REPEAT_RATE=0.5 PREFIX_NUM=2 DP_SIZE="$DP_SIZE" SEED=1 \
  WARMUP=0 PREFIX_TEST=1 bash "$SKILL/scripts/run_case.sh"
```

引擎冷启动预热如有需要，可另用不会污染目标前缀的数据。测冷前缀的整个正式窗口时关闭 `WARMUP` 与 `PREFIX_TEST`，确认前缀未曾进入缓存，并在正式轮前后采集计数器。内置前缀预跑的结果与全量测试分别报告。若用自备重复前缀文件并需要预热，单独发送核对过的前缀，然后对正式轮手动采样。

## Prefix Cache 指标

- 区分数据集的前缀比例与实测命中率。记录服务端 cache 设置和各端点角色。工具按 `MODEL_NAME` 匹配 metrics 标签，先确认请求使用的模型 ID 与实际的 metrics 标签一致。
- 查看日志里的**全量数据集测试**命中率及分母。核对采样覆盖的端点/engine，检查缺项、重启、负增量及其他流量。部分版本要求本地和 external 计数器齐全才汇总该端点，也可能把零分母显示成 0%。此时保留可用的独立口径，缺项与零分母标记为不可用。
- 必要时同一正式窗口前后，从相同的 `/metrics` 端点采集对应 `model_name`/engine 序列。按缓存口径计算 `sum(Δhits) / sum(Δqueries)`，分别列本地和 external 命中 token 与查询 token。避免平均各实例百分比或把重复采集端点重复计入。只有 `Δqueries > 0`、计数器单调且没有重置时才给出比例。指标名、单位以实际版本为准。见 [vLLM APC 文档](https://docs.vllm.ai/en/latest/features/automatic_prefix_caching/)。

查看独立预热/正式日志、退出码、`aisbench_result.csv`、包装器 console 中的命中率和对应时间戳下的原生 `summary`/性能明细。上游某些版本通过 `tee` 管道调用底层 CLI，包装器退出码可能掩盖 AISBench 失败。以实际请求计数、底层错误、阶段和该轮新产物确认完成。
