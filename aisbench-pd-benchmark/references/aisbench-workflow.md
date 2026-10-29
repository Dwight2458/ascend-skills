# AISBench dataset and PD benchmark workflow

This workflow targets `rayn-zzz/aisbench_auto_tools_prefix`, which wraps
AISBench and builds tokenizer-based fixed-length or repeated-prefix datasets.

**Scope.** This reference is the *wrapper* path: fixed-length throughput and
repeated-prefix hit-rate work. For accuracy on a standard dataset (GSM8K, GPQA
Diamond, ...) use the native `ais_bench` CLI with a config you generate and
inject via `--config-dir`, reading the real dataset file with the official
prompt template - see "Pick the path first" in `SKILL.md`. The wrapper's
`--test_accuracy` is a performance-shaped dataset, not standard accuracy.

Three traps when you generate that config yourself: the config is Python source,
so any `abbr` derived from a run tag must be a valid identifier (replace `-`
with `_` for the model abbr **and** the dataset abbr, else the loader reports
`cannot assign to expression here`); a GSM8K dataset entry takes `path` only,
pointing at a **directory** that contains both `test.jsonl` and `train.jsonl`
(see the runbook's pitfalls E8/E12); and a config that loads is not yet a config
that works - syntax-check it (`python3 -m py_compile`), then smoke it with a
handful of requests (`--num-prompts 8`, low concurrency, short output) before
committing to the real run. Keep `--num-prompts`, sample order, and every other
workload parameter identical across A/B arms.

## 1. Resolve and label the experiment

Before changing services, record:

- container/version and model path;
- P and D host roles and the official proxy endpoint;
- P and D TP/DP layout, MTP, recompute scheduler, and task-queue setting;
- P prefix-cache state and D prefix-cache state independently;
- input length, output length, concurrency, request count, request rate,
  stream/text mode, and the client retry limit;
- normal or prefix-cache dataset, repeat ratio, prefix count, DP size, and seed;
- number of warmup and formal rounds, and **which mechanism** produced them:
  `--num-warmups` on the native CLI, or `WARMUP` / `WARMUP_DATA_NUM` on this
  wrapper (whose perf command hardcodes `--num-warmups 0`);
- whether services should remain running.

Do not store passwords in the run directory. Never infer host roles or ports
from an earlier experiment.

## 2. Obtain the tool only when it is absent

Repository:

```text
https://github.com/rayn-zzz/aisbench_auto_tools_prefix
```

If the environment requires the user's download proxy, set it only for the
download/build shell:

```bash
export CCW_HOST_IP=<proxy-host>
export http_proxy="http://${CCW_HOST_IP}:3128"
export https_proxy="${http_proxy}"
export ftp_proxy="${http_proxy}"
export GIT_SSL_NO_VERIFY=true
git clone https://github.com/rayn-zzz/aisbench_auto_tools_prefix.git
```

Unset those variables after installation if normal service traffic should not
use the proxy. Prefer the already installed checkout and package when present.
Find AISBench's Python work path with:

```bash
pip show ais-bench-benchmark
```

Use its `Location` value as `--work-path`.

## 3. Create an isolated run directory

Run the helper on the machine/container where AISBench will execute:

```bash
python3 scripts/prepare_run.py \
  --tool-dir <aisbench_auto_tools_prefix-checkout> \
  --run-dir <run>/aisbench \
  --model-name <served-model-name> \
  --model-path <tokenizer/model-path> \
  --host-ip <proxy-host> \
  --host-port <proxy-port> \
  --work-path <aisbench-python-location> \
  --pod-info <P-host:P-metrics-port> \
  --pod-info <D-host:D-metrics-port>
```

The helper copies the checkout's top-level Python files, creates `datasets/`
and `outputs/`, patches only the copied `config.py`, and writes
`run_config.json`. It deliberately refuses to reuse a non-empty directory
unless `--overwrite` is supplied.

Before a long run, check free space **and inodes** on the filesystem that holds
the run directory (`df -h`, `df -i`): datasets, per-request predictions, and
logs grow large, and ENOSPC (`OSError: [Errno 28] No space left on device`)
lands mid-run. That is a disk problem, not an NPU memory problem.

The upstream wrapper still updates a model-config symlink under `WORK_PATH`.
Serialize cases that share one AISBench installation; concurrent cases can
overwrite each other's endpoint/concurrency configuration.

For a PD test, `HOST_IP` and `HOST_PORT` must point to
`load_balance_proxy_server_example.py`. A direct-D endpoint measures a
mixed/prefill+decode path and must be named and reported as such.

## 4. Construct and run a normal 2K/2K case

The wrapper generates the dataset using the tokenizer at `MODEL_PATH`. For one
concurrent request and four total requests with no deliberate prefix reuse:

```bash
cd <run>/aisbench
INPUT_LEN=2048 \
OUTPUT_LEN=2048 \
DATA_NUM=4 \
CONCURRENCY=1 \
REQUEST_RATE=0 \
DATASET_TYPE=normal \
REPEAT_RATE=0 \
WARMUP=1 \
bash <skill>/scripts/run_case.sh
```

This produces one warmup request followed by four sequential formal requests.
For other common cases, change both independent values explicitly:

```text
4 concurrency, 16 data  -> CONCURRENCY=4  DATA_NUM=16
16 concurrency, 64 data -> CONCURRENCY=16 DATA_NUM=64
2K input, 1 output      -> INPUT_LEN=2048 OUTPUT_LEN=1
```

`REQUEST_RATE=0` tells the wrapper to drive requests as fast as concurrency
allows. `OUTPUT_LEN` is a generation limit; the wrapper normally configures
`ignore_eos=True`, but verify the formal details show the intended output token
count before accepting the result.

## 5. Construct and run a 100% repeated-prefix case

Dataset repetition and server prefix caching are separate controls. First
launch the requested P/D cache configuration, then run:

```bash
cd <run>/aisbench
INPUT_LEN=2048 \
OUTPUT_LEN=2048 \
DATA_NUM=4 \
CONCURRENCY=1 \
DATASET_TYPE=prefix_cache \
REPEAT_RATE=1.0 \
PREFIX_NUM=1 \
DP_SIZE=1 \
SEED=1 \
WARMUP=1 \
PREFIX_TEST=0 \
bash <skill>/scripts/run_case.sh
```

The separate warmup is regenerated with the same seed and prefix settings so
the formal requests can hit the warmed prefix. `PREFIX_TEST=1` additionally
asks the wrapper to run its built-in prefix pre-test and calculate hit-rate
metrics; do not enable it accidentally when comparing a single warmup protocol.
When DP is greater than one, set `DP_SIZE` and `POD_INFO` correctly so the
prefix generator and hit-rate reporting match the deployment.

## 5b. Warmup, and why this wrapper cannot use `--num-warmups`

`--num-warmups` is an AISBench **common** CLI parameter, not a perf-only one, so
it also applies to the accuracy path above:

- it sends that many requests **before** the measured stage, drawing items from
  the dataset in order and cycling when the count exceeds the dataset size;
- **default `1`**, `0` disables warmup entirely, and if every warmup request
  fails the run does not proceed to inference;
- it is therefore how a native `--mode perf` case gets a steady-state number.
  Drive those yourself, e.g.

  ```bash
  ais_bench --config-dir "$CFG" --models "$ABBR_MODEL" --datasets "$ABBR_DATASET" \
    --mode perf --summarizer default_perf -w "$OUT" --num-warmups "${WARMUPS:-8}"
  ```

  and set `WARMUPS` to at least the first-wave size. One default warmup request
  covers a single-request cold start only; with `--batch-size 8` the first
  measured wave still pays graph capture / JIT / PD link setup, and those
  milliseconds dominate TTFT p99.

This wrapper is the exception: `aisbench_test.py` builds its perf command with
`--num-warmups 0` hardcoded, so the flag never reaches AISBench and **there is no
way to raise the in-tool warmup here**. The only knob is the separate round that
`scripts/run_case.sh` runs before the formal one (`WARMUP=1`, sized by
`WARMUP_DATA_NUM`, default `1`); set `WARMUP=0` when you need a genuinely cold
round. Keep the three files that round produces apart from the formal ones:

```bash
WARMUP=1 WARMUP_DATA_NUM="${FIRST_WAVE:-8}" bash <skill>/scripts/run_case.sh
```

Two checks that keep this honest:

- `Δvllm:request_success_total == N + num_warmups` (a native run at the default
  reports `33` for `N=32`). If the counter shows `N`, warmup really was `0`.
- Warmup and a **cold round** are mutually exclusive on a repeated-prefix
  dataset: warmup writes the shared prefix into the cache, so the round you
  intended to label cold is warm. Measure perf with a large warmup, measure the
  cold-round hit rate with the warmup off (`--num-warmups 0`, or `WARMUP=0` on
  this wrapper), and label each round with the protocol it actually used.

## 6. Capture evidence while AISBench runs

Before warmup, snapshot:

- P, D, and proxy processes and effective launch commands;
- relevant environment variables, including `TASK_QUEUE_ENABLE`;
- service health and model endpoint;
- prefix-cache/recompute/MTP settings from the actual logs.

Capture P, D, and proxy terminal output continuously through formal completion.
Keep a periodic `npu-smi info` sample with the run (second terminal, e.g.
`watch -n 1 npu-smi info`): it is what separates "the NPU was saturated" from
"the bottleneck was elsewhere" when a number gets questioned.
Use separate incremental logs when the service logs already contain older
runs. Preserve:

```text
warmup_command.txt
warmup_console.log
warmup_return_code.txt
formal_command.txt
formal_console.log
formal_return_code.txt
aisbench.log
aisbench_all.log
aisbench_result.csv
datasets/
outputs/
run_config.json
```

AISBench usually writes detailed result files below `outputs/performances/`.
Locate the newest formal output rather than assuming a fixed timestamped name.

## 7. Acceptance checks and reporting

Accept a formal result only when:

- `formal_return_code.txt` is `0`;
- the console/result details show the requested number of completed samples;
- no failed requests, timeouts, or malformed responses are hidden in the
  summary, and the configured `retry` limit is stated;
- prompt/output token counts match the requested case closely enough for the
  tool's tokenization behavior;
- the target is confirmed as the proxy for a PD-separated result (or labelled
  single-instance / direct, and never mixed into a PD-proxy column);
- the service configuration matches the experiment label;
- for a **performance** case, the warmup protocol is stated (mechanism + count)
  and the measured request count matches it, i.e.
  `Δvllm:request_success_total == N + num_warmups`. A perf case whose first
  measured wave was still cold is not a steady-state number, however clean the
  summary table looks.

For an **accuracy** case, additionally re-score the saved predictions with one
canonical scorer and report that number as the headline, with the tool's own
summary alongside rather than instead. Normalise thousands separators in gold and
prediction, cut the reasoning trace at the last `</think>` first, and report the
truncation count against the output budget - otherwise the accuracy number is
partly a truncation rate. Reuse the runbook's worked-out extraction traps
(pitfalls E4/E10/E11) and its `bench-metrics.md` protocol for comparing arms,
instead of re-deriving them.

Report output-token throughput separately from request throughput, and include
the exact units printed by AISBench. Also report latency/TTFT/TPOT fields that
the result provides; do not compare a token/s field against requests/s or a
direct-D mixed result against a PD-proxy result.
