# vLLM CLI

先看执行环境的 `vllm bench --help` 和所选子命令的 `--help`，再按对应版本的 [serve](https://docs.vllm.ai/en/latest/cli/bench/serve/)、[throughput](https://docs.vllm.ai/en/latest/cli/bench/throughput/) 或 [latency](https://docs.vllm.ai/en/latest/cli/bench/latency/) 文档填参。旧版如分开提供 benchmark 脚本，核对该版本源码的实际入口和参数。

## 在线服务

示例使用随机数据、流式 completions 和独立的结果目录。用实际服务入口、模型 ID 与 tokenizer 替换变量。Chat 服务使用所装版本的 chat backend 和 `/v1/chat/completions`，并核对模板追加 token。

```bash
mkdir -p "$OUT"
vllm bench serve --backend vllm --base-url "$BASE_URL" --endpoint /v1/completions \
  --model "$MODEL_ID" --tokenizer "$TOKENIZER" \
  --dataset-name random --random-input-len 2048 --random-output-len 256 \
  --num-prompts 64 --max-concurrency 16 --request-rate inf --ignore-eos \
  --save-result --result-dir "$OUT" --result-filename result.json
```

- `--num-prompts` 指正式请求数，`--max-concurrency` 是客户端在途上限，`--request-rate` 是到达率。饱和负载使用 `inf` 并结合并发上限，有限到达率用实际正数。
- 根据数据集选择对应长度参数，核对随机长度范围、前缀设置、seed 以及采样、EOS 和上下文上限。多轮复用同一份数据或可复现的生成方式。需要每请求明细时加 `--save-detailed`，并留意其中可能含模型响应。
- 需要稳定态时核对版本对 `--num-warmups` 的支持、请求构造及额外探测。新版可能添加 `cache_salt`，也可能在服务拒绝后无 salt 重试。测缓存时显式控制是否预热实际使用的前缀，核对 `/metrics` 窗口。若用户指定 vLLM 工具并要求命中率，按 [缓存计数器口径](aisbench.md#prefix-cache-指标)采集。
- 保留 stdout/stderr、JSON 和退出状态。JSON 或退出码存在时仍应核对成功数、失败明细和吐出的 token 数。比较不同 backend 或基准实现时，先核对 streaming、计时和吞吐分母口径。

## 本地引擎

- `vllm bench throughput` 用模型、backend、数据集和 `--num-prompts` 运行完整负载，核对 batch 调度、实际 token 数和是否计入 detokenize。用对应版本的 `--output-json` 保存指标。
- `vllm bench latency` 用 `--batch-size`、`--input-len`、`--output-len` 定义单批形状，显式记录 `--num-iters-warmup`、`--num-iters`，用 `--output-json` 保存结果。单批生成时延使用独立的离线指标名称。
