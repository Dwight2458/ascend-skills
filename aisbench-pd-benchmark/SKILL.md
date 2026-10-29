---
name: aisbench-pd-benchmark
description: Prepare and run AISBench performance cases for vLLM Ascend services and two-node PD proxy deployments, including tokenizer-based normal or repeated-prefix dataset construction, warmup and formal runs, exact concurrency/request-count semantics, and result capture. Use when the user explicitly requests aisbench, ais_bench, or aisbench_auto_tools_prefix. Do not use for vllm bench or profiler collection.
---

# AISBench PD Benchmark

Build a reproducible AISBench run without modifying the shared tool checkout.
For PD separation, send requests through the official PD proxy unless the user
explicitly requests a direct-D mixed/prefill+decode experiment.

## Pick the path first

Two different tools cover two different jobs. Choosing wrongly produces numbers
that answer the wrong question, so decide before setting anything up.

| Job | Tool | Notes |
| --- | --- | --- |
| **Accuracy on a standard dataset** (GSM8K, GPQA Diamond, ...) | the **native `ais_bench` CLI** with a config you generate and inject via `--config-dir` | Uses the real dataset file and the official prompt template; inject the endpoint into the generated model config. Importing the built-in model-class configs via `read_base()` and patching the endpoint fields is the normal pattern; what must not be reused unchecked is a built-in **dataset/prompt template** - the built-in GSM8K 0-shot template has no `#### N` example, so the model never emits the expected format and the evaluator extracts nothing. For a multimodal dataset the served engine must also be started with `--allowed-local-media-path` covering the dataset's image directory. |
| **Throughput / TTFT-TPOT / repeated-prefix hit rate at a fixed token length** | `aisbench_auto_tools_prefix` + `scripts/run_case.sh` (the rest of this skill) | Builds tokenizer-based fixed-length or repeated-prefix datasets. |

The wrapper's `--test_accuracy` is **not** standard-dataset accuracy: it runs the
same question repeated or truncated to `input_len` tokens, which is a
performance-shaped dataset. Label it accordingly.

Driving `--mode perf` on the native CLI yourself: the model config decides what
is measurable. TTFT and ITL are only meaningful on a **streaming** chat class
(`vllm_api_stream_chat` / `stream=True` in the stock configs; exact import paths
vary by version, check the checkout) - a non-streaming entry hands back the
whole answer at once, so its latency resolves only to total time. Point the
entry's `path` at the local tokenizer/model directory: it is read for token
counting and context-length checks, while inference still happens in the served
engine.

## Warmup: two mechanisms, and only one of them is `--num-warmups`

A performance number needs a warm engine. The two paths warm it differently, and
the flag below exists on only one of them.

| Path | How warmup happens | How to control it |
| --- | --- | --- |
| **Native `ais_bench` CLI** (the accuracy row above, and any `--mode perf` case you drive yourself) | AISBench's own **common** parameter `--num-warmups`: requests are drawn from the dataset in order, cycling when the count exceeds the dataset size. **Default `1`**; `0` disables warmup; if every warmup request fails the run does not start. | Pass `--num-warmups` explicitly. |
| **`aisbench_auto_tools_prefix` wrapper** (the throughput / hit-rate path) | The wrapper **hardcodes `--num-warmups 0`** into its `--mode perf` command, so the flag never reaches AISBench. Warmup is instead the separate round that `scripts/run_case.sh` runs first (`WARMUP=1`, `WARMUP_DATA_NUM=1`). | `WARMUP`, `WARMUP_DATA_NUM`. Passing `--num-warmups` here is a no-op. |

- The default is **1**, not 0, so "no warmup at all" is not the default failure
  mode. The real failure mode is that **one request does not absorb the first
  wave**: at concurrency > 1 the first batch still pays graph capture / JIT /
  kernel warmup and the PD link setup, and those milliseconds dominate TTFT p99.
  Set `--num-warmups` to at least the first-wave size for a steady-state perf
  number, and state the value and the mechanism in the report.
- Self-check: `Δvllm:request_success_total == N + num_warmups`. Seeing `N + 1`
  means the default was in effect (32 measured requests showed up as 33).
- ★ **Warmup and a cold round are in direct conflict.** Cold-round hit-rate
  arithmetic assumes exactly one extra request. On a repeated-prefix dataset,
  raising `--num-warmups` pre-populates the shared prefix, so the "cold" round
  silently becomes warm and `hits_per_req` stops meaning what it says. Use a
  large warmup for performance arms; keep `0`/`1` and say so for cold-round
  hit-rate measurement.

## Workflow

1. Read [references/aisbench-workflow.md](references/aisbench-workflow.md) and
   resolve the service topology, model, cache settings, workload, and lifecycle.
2. Copy and configure an isolated run with `scripts/prepare_run.py`.
3. Start and verify P, D, and `load_balance_proxy_server_example.py` when this is
   a PD experiment. Set AISBench `HOST_IP` and `HOST_PORT` to the proxy.
4. Run warmup and formal measurements with `scripts/run_case.sh`.
5. Verify return codes, completed request count, token lengths, and failures.
6. Preserve the commands, console output, AISBench output tree, service logs,
   and effective configuration.

## Invariants

- Concurrency and dataset size are independent. "1 concurrency, 4 data" means
  `--concurrency 1 --data_num 4`, so four requests run sequentially.
- On the **native** API path the concurrency knob is the model entry's
  `batch_size` - the client-side cap on requests in flight or waiting, not a
  compute batch. A concurrency label must name its knob (`batch_size` on the
  native path, `CONCURRENCY` on the wrapper) before two arms can be compared.
- `DATASET_TYPE=normal` and `REPEAT_RATE=0` are the ordinary no-prefix-hit case.
- Repeated-prefix data does not enable server prefix caching. Record P and D
  cache flags independently from the dataset repetition setting.
- A PD result targets the proxy. Direct D traffic is labelled mixed-step and is
  never reported as PD-separated performance. A **single-instance** service is
  also a legitimate target, but it is a third label: state it as single-instance
  and never put it in the same column as a PD-proxy number.
- Use one isolated run directory per configuration and version. Never patch the
  shared `aisbench_auto_tools_prefix` checkout in place.
- Do not run two cases concurrently against the same AISBench `WORK_PATH`; the
  wrapper updates a shared model-config symlink inside that installation. **This
  binds the wrapper.** A native `ais_bench` run that you point at your own
  `--config-dir` and `--work-dir` does not touch that symlink, so those may run
  concurrently - check which path you are on before serialising out of caution.
- Configs are Python source. Any `abbr` you build from a run tag must be a valid
  identifier: tags with `-` (e.g. `g1-unset-mrv1`) produce
  `cannot assign to expression here` from the config loader. Replace every
  non-identifier character first, for the model abbr **and** the dataset abbr.
- A warmup is not a formal result. Keep separate logs and return codes, and state
  the mechanism and the count: `--num-warmups` on the native CLI, `WARMUP` /
  `WARMUP_DATA_NUM` on the wrapper. A performance number reported without that
  is not reproducible.
- Verify the warmup count instead of trusting it:
  `Δvllm:request_success_total == N + num_warmups` (`33` for `N=32` at the
  default `1`). Raising `--num-warmups` on a repeated-prefix dataset makes the
  hit-rate cold round warm, so the two settings cannot share one number.
- Change one primary variable per comparison; keep dataset (size and order),
  input/output lengths, request count, and warmup protocol identical across
  arms. In a concurrency sweep, report the knee - where QPS stops growing and
  TTFT starts climbing. The maximum QPS is not automatically the working point.
- Report failed, timed-out, and retried counts alongside successes, and state
  the configured `retry` limit: with `retry` > 0 a request that failed twice
  still ends up counted as a success.
- `request_rate=0` means submit as fast as the configured concurrency permits;
  it does not mean zero requests.
- Never write host passwords or API keys into a skill, command log, or result
  directory. Use the managed credential mechanism already available.
- Do not stop services after the test when the user asks to leave them running.

## Handoff

Report the run directory, exact formal command, target endpoint and whether it
was proxy, single-instance, or direct, service/cache/recompute/task-queue/MTP
settings, completed, failed, timed-out, and retried request counts, and the key
throughput/latency fields with their units. Link or identify the formal console
log and AISBench result files: the readable headline is `summary/summary_*.md`
inside the run's timestamped output, TTFT/TPOT/ITL percentile detail sits under
`performances/`, and accuracy re-scoring reads the saved `predictions/`. Archive
by copying - moving files out of the output tree destroys the original result.

For an accuracy run, the headline number should be a **single canonical scorer**
applied to the saved predictions, with the dataset's own summary reported
alongside rather than instead:

- state which scorer produced the headline, and keep one implementation for all
  arms so the score cannot drift between runs;
- normalise thousands separators in gold **and** prediction (models write
  `The answer is 70,000`, which extracts as `70` without it);
- cut the reasoning trace at the last `</think>` before extracting, since
  thinking models restate the question and park draft answers inside it;
- report the truncation count against the output budget, because when outputs are
  cut off the accuracy number silently becomes a truncation rate.

The reasoning-model extraction traps and the paired-comparison protocol are
worked out in the `vllm-ascend-pd-runbook` skill (pitfalls E4/E10/E11, and its
`bench-metrics.md` for cross-arm comparison); reuse them instead of re-deriving.
