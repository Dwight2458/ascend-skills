# Tool Preparation Guide

Use this in Step 5 for tool readiness, exact dataset preparation, retry, service `max_model_len`, request-side `max_tokens` / `max_out_len`, and `batch_size`.

## Contents

- Tool readiness and dedicated conda env rules
- Dataset preparation and identity checks
- Retry, service context length, request length, and batch-size rules
- Mirror candidates and conda bootstrap commands
- Per-tool readiness checks and install or repair commands
- Measured install cost

## Tool Readiness Rules

1. Use a selected tool only after a quick readiness check; source dirs, partial checkouts, and package residue are not availability.
2. If an existing dedicated conda env already passes the check, use it.
3. If missing or not ready, install or repair it by executing the command blocks in this file step by step; do not run a bundled all-in-one installation script.
4. If download or source fetch hits SSL certificate verification errors, follow `references/resolve-ssl-issue.md` and retry.
5. Never bypass certificate verification with `GIT_SSL_NO_VERIFY`, `git http.sslVerify=false`, `curl -k`, `--insecure`, or equivalent options.
6. If a dedicated env exists but is not ready, rerun only that tool's package commands or recreate only that env after preserving failure evidence.

## Dataset Preparation

Use the selected tool's official dataset preparation path first. Use generic raw sources only when needed to fetch raw bytes or when the selected tool cannot prepare the exact dataset itself.

| Priority | Source | URL or search range | Best use |
|---|---|---|---|
| 1 | ModelScope Datasets | `https://www.modelscope.cn/datasets` | First stop in China-accessible environments. |
| 2 | HF Mirror | `https://hf-mirror.com/` | Preferred mirror for Hugging Face-hosted datasets. |
| 3 | GitHub benchmark repos and release assets | `https://github.com` | Search official benchmark repos, release assets, download scripts, and linked storage. |

Dataset root selection:

- If the user specified `dataset_dir`, use that directory as the dataset root and create it if it does not exist.
- If the user did not specify `dataset_dir` and `/mnt/weight/datasets` exists, use `/mnt/weight/datasets` as the dataset root.
- If neither condition applies, use the current working directory as the dataset root.

Directory layout rules:

- Store raw or official downloaded data under `<dataset_root>/raw/<dataset_name>/`. Keep this directory as close to the original source format as practical.
- Store tool-specific prepared data under `<dataset_root>/tool_datasets/<tool_name>/<dataset_name>/`. Normalize tool names to stable lowercase identifiers: `OpenCompass` -> `opencompass`, `EvalScope` or `EvalScope Native` -> `evalscope`, `AISBench` -> `aisbench`, and `Simple Evals` -> `simple-evals`.
- Do not place datasets directly under `<dataset_root>/<dataset_name>/`. Use only `raw/` or `tool_datasets/` below the dataset root.
- Do not reuse one tool's prepared dataset directory for another tool. Different tools may require incompatible dataset layouts, adapters, indexes, or cache metadata.
- Reuse a tool-specific prepared dataset only for the same tool and only after verifying exact dataset identity, split, subset, version, and completeness.
- Use `raw/` directly only when the selected tool directly supports that raw layout.
- When possible, prepare tool-specific data from `<dataset_root>/raw/<dataset_name>/` instead of downloading another copy.
- When a selected tool auto-downloads data to its own cache, treat that cache as an input or execution path only if it is auditable. Prefer copying, converting, or preparing the executable dataset under `<dataset_root>/tool_datasets/<tool_name>/<dataset_name>/`; use the external tool cache as `local_dataset_path` only when the tool requires that cache path for execution and it passes the same verification rules.
- Record `local_dataset_path` as the actual path used for execution. Usually this is `<dataset_root>/tool_datasets/<tool_name>/<dataset_name>/`; if the selected tool directly loads raw data without conversion, record `<dataset_root>/raw/<dataset_name>/`.

Identity rules:

- Official benchmark or publisher material is the authority for identity, sample count, split, subset, version, metric, and reference score.
- Source priority only picks where to fetch bytes; it does not prove identity.
- Use local/cached data only after exact identity and completeness are verified.
- Do not substitute aliases, repacks, nearby variants, or different splits.
- Do not downgrade to an incomplete local dataset copy. If the local copy is incomplete, missing required files, missing required samples, missing the required split or subset, or its completeness cannot be verified, treat it as unusable for evaluation.
- When the local copy is unusable, re-download raw data by following the source priority above or re-prepare the tool-specific dataset before running the evaluation.
- Search and try the generic sources above in order only for raw-data fallback.
- For Hugging Face-hosted datasets, prefer HF Mirror when the official site is slow or blocked.
- For GitHub-hosted benchmark repos, search the official repo, release assets, and linked download instructions.
- Search the exact dataset name first; if needed, then try the benchmark family name or publisher name.
- If the generic sources above are insufficient, continue with other verifiable raw-data sources discovered during execution and decide case by case.
- Record `total_samples` from the prepared split/subset/version or selected tool's loaded count; otherwise record `unavailable`.

## Retry

- Read tool retry semantics before setting a value.
- Goal: total attempts equal one, meaning one initial request and no extra retry.
- Use EvalScope `generation_config.retries=1` or OpenCompass `retry=1` only when that means total attempts equal one for the installed version; otherwise use the value that disables extra attempts.

## Service `max_model_len`

- Decide service-side `max_model_len` before round 1 launch.
- Resolve it from `/v1/models` or current-service evidence. The corresponding launch controls are typically `--max-model-len` for vLLM and `--context-length` for SGLang.
- Consider pre-launch `96K` only for thinking models that support at least `96K` on long-output-risk reasoning datasets when the current service window is below `96K`.
- User input or official model evidence overrides the `96K` default.
- Stop escalating on hardware evidence or startup/KV-cache/memory failure.
- If required request headroom does not fit, treat it as a service-side limitation and use the Step 5 repair path before launch.

## Request `max_tokens` / `max_out_len`

- Default: omit `max_tokens` or `max_out_len` when the selected path allows omission and the user did not explicitly provide a value.
- Treat OpenAI-compatible Chat Completions or Completions as allowing omission unless user input, selected-tool docs, endpoint requirements, or official tool/model/dataset docs require a value.
- Explicit-value priority: `user value -> documented tool/model/dataset value -> dataset-type fallback`.
- Use fallback only when no user or documented value exists. Reserve input tokens by dataset type: reasoning/MCQ `8192`, long-document `16384`, repo/cross-file code `32768`.
- Fallback value: `min(65536, current_service_max_model_len - reserved_input_tokens)`.
- Never set an explicit value equal to or above `current_service_max_model_len`; treat violations as a length-configuration conflict and use Step 5 repair or user-wait.
- For explicit values, record why in `run_config.json` as `parameters.max_tokens.note` or `parameters.max_tokens.lock_reason`. If the reason cannot be proven, omit the value.
- For SGLang thinking models, verify the service uses the required `--reasoning-parser` and let the Agent configure model-specific request extras such as `chat_template_kwargs` only when official model evidence requires them.

## Batch Size

- Finalize `batch_size` after `max_tokens`. Use the request token budget, meaning the input-token budget plus effective `max_tokens`; do not scale from `max_tokens` alone.
- Derive the per-DP KV limit from current-service evidence. If the log reports concurrency `C` for `L` tokens, estimate `floor(C * L / request_token_budget)`.
- From the same current-service evidence, cap the per-DP value by the framework request limit (`max_num_seqs` for vLLM or `max_running_requests` for SGLang) and, in graph mode, the largest applicable captured graph batch size.
- Multiply a per-DP limit by `dp_size` only when the evidence is scoped per DP instance. For example, graph size `4` with DP `4` gives a system cap of `16`.
- Apply the user value within the system cap; otherwise choose a value within the cap. Fall back to `8` when reliable capacity evidence is unavailable.
- Record the final value, source, and concise calculation evidence in `run_config.json`.

## Mirror Candidates

Conda installer candidates:

- PKU: `https://mirrors.pku.edu.cn/anaconda/miniconda/Miniconda3-latest-Linux-aarch64.sh`
- TUNA: `https://mirrors.tuna.tsinghua.edu.cn/anaconda/miniconda/Miniconda3-latest-Linux-aarch64.sh`
- Official fallback: `https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-aarch64.sh`
- Try candidates in the order above. After each download, verify the file starts with `#!/bin/sh` before running it.

`pip` mirror candidates:

- Aliyun: `https://mirrors.aliyun.com/pypi/simple`
- TUNA: `https://pypi.tuna.tsinghua.edu.cn/simple`
- Huawei Cloud: `https://repo.huaweicloud.com/repository/pypi/simple`
- If the primary mirror fails or the required version is missing, switch to a fallback immediately.

## Install Conda If Missing

Use an existing `conda` when available. Otherwise install Miniconda with the verified candidates:

```bash
if command -v conda >/dev/null 2>&1; then
  CONDA_BIN="$(command -v conda)"
else
  export CONDA_INSTALLER=/tmp/Miniconda3-latest-Linux-aarch64.sh
  for CONDA_INSTALLER_URL in \
    https://mirrors.pku.edu.cn/anaconda/miniconda/Miniconda3-latest-Linux-aarch64.sh \
    https://mirrors.tuna.tsinghua.edu.cn/anaconda/miniconda/Miniconda3-latest-Linux-aarch64.sh \
    https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-aarch64.sh; do
    rm -f "$CONDA_INSTALLER"
    curl -fsSL --retry 2 -o "$CONDA_INSTALLER" "$CONDA_INSTALLER_URL" || continue
    head -c 64 "$CONDA_INSTALLER" | grep -q '^#!/bin/sh' && break
  done
  test -s "$CONDA_INSTALLER"
  head -c 64 "$CONDA_INSTALLER" | grep -q '^#!/bin/sh'
  bash "$CONDA_INSTALLER" -b -p /root/miniconda3
  CONDA_BIN=/root/miniconda3/bin/conda
fi

eval "$("$CONDA_BIN" shell.bash hook)"
conda config --set auto_activate_base false
conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/main || true
conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/r || true
conda --version
```

The TUNA and PKU installers above were verified by full download and temporary-prefix installation on this machine. The PKU installer matched the TUNA installer checksum in that verification. The official fallback installer URL was also re-verified in a temporary prefix on this machine.

## Tool Install

Set the `pip` mirror before installing Python packages:

```bash
export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
# If Aliyun fails or the required version is missing:
# export PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
# Second fallback: https://repo.huaweicloud.com/repository/pypi/simple
```

### EvalScope

Readiness check:

```bash
conda run -n evalscope_py312 evalscope --help
```

Install or repair:

```bash
conda create -n evalscope_py312 python=3.12 -y
conda run -n evalscope_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install evalscope
conda run -n evalscope_py312 evalscope --help
```

### OpenCompass

Current validated baseline on this machine: `opencompass==0.5.2`, `torch==2.2.2`.

Readiness check:

```bash
conda run -n opencompass_py312 opencompass --help
```

Install or repair:

```bash
conda create -n opencompass_py312 python=3.12 -y
conda run -n opencompass_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install --no-deps opencompass==0.5.2
conda run -n opencompass_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install mmengine-lite 'numpy<2' 'torch==2.2.2' 'tree-sitter==0.21.3' 'tree_sitter_languages>=1.10.2'
conda run -n opencompass_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install opencompass==0.5.2
conda run -n opencompass_py312 opencompass --help
```

### AISBench

Current validated baseline on this machine: `torch==2.2.2`.

Readiness check:

```bash
conda run -n aisbench_py312 ais_bench -h
```

Install or repair:

```bash
if [ ! -d /tmp/aisbench_benchmark/.git ]; then
  rm -rf /tmp/aisbench_benchmark
  git clone --depth 1 https://github.com/AISBench/benchmark.git /tmp/aisbench_benchmark
fi
conda create -n aisbench_py312 python=3.12 -y
conda run -n aisbench_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install 'numpy<2' 'torch==2.2.2' 'tree-sitter==0.21.3' 'tree_sitter_languages>=1.10.2'
conda run -n aisbench_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install -e /tmp/aisbench_benchmark --use-pep517
conda run -n aisbench_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install -r /tmp/aisbench_benchmark/requirements/api.txt
conda run -n aisbench_py312 env PIP_INDEX_URL="$PIP_INDEX_URL" pip install -r /tmp/aisbench_benchmark/requirements/extra.txt
conda run -n aisbench_py312 ais_bench -h
```

`AISBench` CLI was also verified to start after upgrading the same environment to `torch==2.4.1`.

### VLMEvalKit

Use a latest-first source policy unless the user explicitly pins a tag or commit:

1. Treat the official GitHub `main` HEAD as the authority for what "latest" means.
2. Compare the GitCode `main` HEAD with the official HEAD. Fetch from GitCode when they match so source bytes stay on a domestic mirror.
3. If GitCode lags and official GitHub is reachable, fetch official `main` because latest source takes priority. Keep Conda and `pip` packages on domestic mirrors.
4. If official GitHub is unreachable, use GitCode but record freshness as unverified; do not describe the mirror HEAD as the official latest commit.
5. After checkout, record the selected source and actual commit. Read the checked-out `README.md`, `requirements.txt`, `setup.py`, or `pyproject.toml` before installing. Current upstream installation logic takes precedence over the validated fallback below.
6. Do not silently downgrade the source to the validated commit when latest installation fails. Preserve failure evidence and adapt the latest checkout first; pin or downgrade only when the user requests it or current upstream evidence requires it.

When the user explicitly provides a tag or commit, fetch that exact ref instead of `main`, set `source_freshness=user-pinned` in the provenance record, and still record the resolved commit SHA.

Validated reference, not a required source pin (`Linux aarch64`, Python `3.12`, verified 2026-07-30):

- Commit `7055d3010c38ccb5dcae1bc9535ca19c7fe5d79f` was installed from GitCode and verified to have the same commit and tree in the official GitHub repository.
- Known-compatible set: `decord==0.6.0`, `numpy==1.26.4`, `torch==2.4.1`, `torchvision==0.19.1`, `opencv-python==4.11.0.86`, `transformers==4.57.6`, `gradio==5.49.1`, `scipy==1.17.1`, `pandas==2.3.3`, and `rouge-score==0.1.2`.
- That commit accepts OpenAI-compatible endpoints through `--api-mode`, `--base-url`, `--key`, `--model`, and `--data`. Re-check `run.py --help` on every newly installed commit before relying on those flags.

Use `PYTHONPATH=` for every VLMEvalKit command so Ascend system packages do not leak into the dedicated environment. Set `LITELLM_LOCAL_MODEL_COST_MAP=True` so LiteLLM uses its bundled model-cost map instead of reaching `raw.githubusercontent.com` during startup.

Readiness check:

```bash
export VLMEVALKIT_ROOT=/opt/vlmevalkit
export VLMEVALKIT_HOME="$VLMEVALKIT_ROOT/src"

test -d "$VLMEVALKIT_HOME/.git"
VLMEVALKIT_COMMIT="$(git -C "$VLMEVALKIT_HOME" rev-parse HEAD)"
grep -qx "installed_commit=$VLMEVALKIT_COMMIT" "$VLMEVALKIT_ROOT/install-source.env"
cd "$VLMEVALKIT_HOME"
env PYTHONPATH= conda run -n vlmevalkit_py312 python -m pip check
env PYTHONPATH= LITELLM_LOCAL_MODEL_COST_MAP=True conda run -n vlmevalkit_py312 python run.py --help >/dev/null
env PYTHONPATH= LITELLM_LOCAL_MODEL_COST_MAP=True conda run -n vlmevalkit_py312 vlmutil dlist all >/dev/null
env PYTHONPATH= LITELLM_LOCAL_MODEL_COST_MAP=True conda run -n vlmevalkit_py312 python -c 'from vlmeval.dataset import SUPPORTED_DATASETS; assert len(SUPPORTED_DATASETS) > 0'
```

Install or repair:

```bash
export VLMEVALKIT_ROOT=/opt/vlmevalkit
export VLMEVALKIT_HOME="$VLMEVALKIT_ROOT/src"
export VLMEVALKIT_OFFICIAL_REPO=https://github.com/open-compass/VLMEvalKit.git
export VLMEVALKIT_DOMESTIC_REPO=https://gitcode.com/open-compass/VLMEvalKit.git
mkdir -p "$VLMEVALKIT_ROOT"

VLMEVALKIT_OFFICIAL_HEAD="$(git ls-remote "$VLMEVALKIT_OFFICIAL_REPO" refs/heads/main 2>/dev/null | awk '{print $1}')"
VLMEVALKIT_DOMESTIC_HEAD="$(git ls-remote "$VLMEVALKIT_DOMESTIC_REPO" refs/heads/main 2>/dev/null | awk '{print $1}')"
if [ -n "$VLMEVALKIT_OFFICIAL_HEAD" ] && [ "$VLMEVALKIT_OFFICIAL_HEAD" = "$VLMEVALKIT_DOMESTIC_HEAD" ]; then
  export VLMEVALKIT_SOURCE_REPO="$VLMEVALKIT_DOMESTIC_REPO"
  export VLMEVALKIT_SOURCE_FRESHNESS=official-main-matched
elif [ -n "$VLMEVALKIT_OFFICIAL_HEAD" ]; then
  export VLMEVALKIT_SOURCE_REPO="$VLMEVALKIT_OFFICIAL_REPO"
  export VLMEVALKIT_SOURCE_FRESHNESS=official-main
elif [ -n "$VLMEVALKIT_DOMESTIC_HEAD" ]; then
  export VLMEVALKIT_SOURCE_REPO="$VLMEVALKIT_DOMESTIC_REPO"
  export VLMEVALKIT_SOURCE_FRESHNESS=official-main-unverified
else
  echo 'Unable to resolve VLMEvalKit main from official or domestic source.' >&2
  exit 1
fi
```

Fetch the selected latest `main` and record exactly what was installed:

```bash
mkdir -p "$VLMEVALKIT_HOME"

if [ ! -d "$VLMEVALKIT_HOME/.git" ]; then
  git -C "$VLMEVALKIT_HOME" init
fi
if git -C "$VLMEVALKIT_HOME" remote get-url origin >/dev/null 2>&1; then
  git -C "$VLMEVALKIT_HOME" remote set-url origin "$VLMEVALKIT_SOURCE_REPO"
else
  git -C "$VLMEVALKIT_HOME" remote add origin "$VLMEVALKIT_SOURCE_REPO"
fi
git -C "$VLMEVALKIT_HOME" fetch --depth 1 origin refs/heads/main
git -C "$VLMEVALKIT_HOME" checkout --detach FETCH_HEAD
VLMEVALKIT_COMMIT="$(git -C "$VLMEVALKIT_HOME" rev-parse HEAD)"
printf '%s\n' \
  "selected_source=$VLMEVALKIT_SOURCE_REPO" \
  "source_freshness=$VLMEVALKIT_SOURCE_FRESHNESS" \
  "official_main_commit=${VLMEVALKIT_OFFICIAL_HEAD:-unavailable}" \
  "domestic_main_commit=${VLMEVALKIT_DOMESTIC_HEAD:-unavailable}" \
  "installed_commit=$VLMEVALKIT_COMMIT" \
  > "$VLMEVALKIT_ROOT/install-source.env"
if [ ! -e "$VLMEVALKIT_HOME/.env" ]; then
  printf '%s\n' 'LITELLM_LOCAL_MODEL_COST_MAP=True' > "$VLMEVALKIT_HOME/.env"
fi
```

Inspect the latest checkout's official installation files now. If its install path or dependency declarations changed, follow the checked-out version and update the readiness checks accordingly. Use the following aarch64 compatibility path only when it still matches the latest source layout or as an evidence-backed repair:

```bash
export CONDA_FORGE_MIRROR=https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge

if ! conda run -n vlmevalkit_py312 python --version >/dev/null 2>&1; then
  conda create -n vlmevalkit_py312 --override-channels -c "$CONDA_FORGE_MIRROR" python=3.12 pip -y
fi
conda install -n vlmevalkit_py312 --override-channels -c "$CONDA_FORGE_MIRROR" python=3.12 pip decord=0.6.0 -y

cat > "$VLMEVALKIT_ROOT/constraints.txt" <<'EOF'
numpy<2
torch==2.4.1
torchvision==0.19.1
opencv-python<4.12
transformers<5
gradio==5.49.1
scipy<1.18
pandas<3
EOF
```

Install the constrained Python dependency set, then install the source checkout:

```bash
conda run -n vlmevalkit_py312 env PYTHONPATH= PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
  pip install -c "$VLMEVALKIT_ROOT/constraints.txt" \
  'numpy<2' 'torch==2.4.1' 'torchvision==0.19.1' 'opencv-python<4.12' 'transformers<5'

# Aliyun did not contain num2words during validation, so install this package from TUNA.
conda run -n vlmevalkit_py312 env PYTHONPATH= PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
  pip install num2words==0.5.14

# rouge-score is imported at CLI startup but is missing from VLMEvalKit package metadata.
conda run -n vlmevalkit_py312 env PYTHONPATH= PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
  pip install rouge-score==0.1.2
conda run -n vlmevalkit_py312 env PYTHONPATH= PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
  pip install -c "$VLMEVALKIT_ROOT/constraints.txt" -e "$VLMEVALKIT_HOME"

cd "$VLMEVALKIT_HOME"
env PYTHONPATH= conda run -n vlmevalkit_py312 python -m pip check
env PYTHONPATH= LITELLM_LOCAL_MODEL_COST_MAP=True conda run -n vlmevalkit_py312 python run.py --help >/dev/null
env PYTHONPATH= LITELLM_LOCAL_MODEL_COST_MAP=True conda run -n vlmevalkit_py312 vlmutil dlist all >/dev/null
```

Direct API-mode invocation uses this shape after the endpoint and dataset are ready:

```bash
cd /opt/vlmevalkit/src
env PYTHONPATH= LITELLM_LOCAL_MODEL_COST_MAP=True conda run -n vlmevalkit_py312 python run.py \
  --api-mode \
  --base-url http://127.0.0.1:8000/v1 \
  --key dummy \
  --model served-model-name \
  --data MMBench_DEV_EN
```

### Simple Evals

`simple-evals` has no package metadata and imports `humaneval_eval` during CLI startup, so keep both `simple-evals` and `human-eval` as source checkouts and expose them through `PYTHONPATH`. Do not use `pip install -e human-eval` as the default path.

Readiness check:

```bash
OPENAI_API_KEY="${OPENAI_API_KEY:-dummy}" ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-dummy}" /opt/simple-evals/run_simple_evals.sh --list-models
```

Install or repair:

```bash
conda create -n simple_evals_py312 python=3.12 -y
conda run -n simple_evals_py312 env PYTHONPATH= PIP_INDEX_URL="$PIP_INDEX_URL" pip install openai anthropic pandas numpy scipy jinja2 requests tqdm blobfile fire termcolor

mkdir -p /opt/simple-evals/src
if [ ! -d /opt/simple-evals/src/simple-evals/.git ]; then
  rm -rf /opt/simple-evals/src/simple-evals
  git clone --depth 1 https://github.com/openai/simple-evals.git /opt/simple-evals/src/simple-evals
fi
if [ ! -d /opt/simple-evals/src/human-eval/.git ]; then
  rm -rf /opt/simple-evals/src/human-eval
  git clone --depth 1 https://github.com/openai/human-eval.git /opt/simple-evals/src/human-eval
fi

cat > /opt/simple-evals/run_simple_evals.sh <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
eval "$(/root/miniconda3/bin/conda shell.bash hook)"
conda activate simple_evals_py312
export PYTHONPATH="/opt/simple-evals/src:/opt/simple-evals/src/human-eval${PYTHONPATH:+:$PYTHONPATH}"
exec python -m simple-evals.simple_evals "$@"
EOF
chmod +x /opt/simple-evals/run_simple_evals.sh

OPENAI_API_KEY="${OPENAI_API_KEY:-dummy}" ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-dummy}" /opt/simple-evals/run_simple_evals.sh --list-models
```

## Measured Cost

Measured with empty dedicated conda and `pip` caches.

| Tool | Time | Disk Increase |
|---|---:|---:|
| EvalScope | `5m 3.38s` | `1.58 GiB` |
| OpenCompass | `8m 58.49s` | `2.42 GiB` |
| AISBench | `8m 31.82s` | `2.42 GiB` |

Extra cost for the current AISBench source path:

- `git clone` time: `16.26s`
- repo size: `52.1 MiB`
- full path cost including repo clone: `8m 48.08s`, `2.47 GiB`

VLMEvalKit final validated footprint at reference commit `7055d3010c38ccb5dcae1bc9535ca19c7fe5d79f`:

- dedicated conda environment: `2.57 GiB`
- source checkout: `18.7 MiB`
- clean-cache time is not reported because mirror fallback and dependency-constraint verification would distort it
