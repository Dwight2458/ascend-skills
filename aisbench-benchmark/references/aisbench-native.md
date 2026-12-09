# 原生 AISBench

先核对 `ais_bench --help`、已装版本的模型/数据配置及 [AISBench CLI 参数](https://ais-bench-benchmark-rf.readthedocs.io/en/v3.1-20260910-master/base_tutorials/all_params/cli_args.html)。

- 为该轮生成独立 `--config-dir` 和 `--work-dir`。从匹配协议的官方模型配置继承，显式设置服务 host/port、模型 ID、tokenizer 路径和采样参数。模型及数据集 `abbr` 如用作 Python 配置变量，应是合法标识符。先编译检查，再小样本验证配置加载和实际调用。
- 性能测试使用 `--mode perf`、相应 `--summarizer` 和模型 API 配置的 `batch_size`。后者定义客户端并发上限。测 TTFT/ITL 时使用相应 streaming API 类并核对实测明细。数据条数单独用 `--num-prompts` 或该版本的抽样配置控制。
- 显式记录 `--num-warmups`。支持该参数的常见版本默认 1，0 表示关闭。正常稳态测试按实际首波和编译行为安排预热。若所有预热请求失败，先定位再开始正式运行。
- 标准数据集精度优先保留原始样本、官方 prompt/分割、评估器和抽样顺序。核对 GSM8K 等配置所需的目录或文件以及提取格式，先用已知答案和少量真实响应检查提取。多模态输入确认服务可以访问数据，涉及本地媒体时按服务端支持方式指定允许的目录。
- 保留原生 summary 与 predictions。配对对比用同一评分实现。若 GSM8K reasoning 输出需要重评分，记录去除推理段、千位分隔处理、最终答案提取规则以及截断数，另列重评分和官方汇总。

性能示例（在所装版本支持这些参数时）：

```bash
ais_bench --config-dir "$CFG" --models "$MODEL_ABBR" --datasets "$DATASET_ABBR" \
  --mode perf --summarizer default_perf --num-warmups "$WARMUPS" \
  --num-prompts "$REQUESTS" --work-dir "$OUT"
```
