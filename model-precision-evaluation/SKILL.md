---
name: model-precision-evaluation
description: Evaluate one or more datasets against a model already served through a local OpenAI-compatible endpoint backed by vLLM, vLLM-Ascend, or SGLang. Used for score testing and evaluation of foundation model datasets. DO NOT use for Model Out-Of-Box Performance Optimization, which means `模型开箱性能寻优` in Chinese.
---

# Model Precision Evaluation

Use this skill for accuracy evaluation of a model already served through a locally reachable OpenAI-compatible endpoint backed by vLLM, vLLM-Ascend, or SGLang. Resolve exact dataset identity and reference scores, choose a benchmark tool that preserves sample evidence, run supervised rounds, repair recoverable non-model issues, and write auditable outputs under `result/<model_id>`.

## Scope

- In scope: locally reachable OpenAI-compatible endpoints backed by vLLM, vLLM-Ascend, or SGLang, and foundation-model accuracy evaluation.
- Out of scope: remote or unmanaged endpoints, throughput/latency/QPS testing, serving performance tuning, and model out-of-box performance optimization.
- Execute datasets in exact user order and dataset-major order: `dataset1-round1 -> dataset1-round2 -> ... -> datasetN-roundM`.

## Load On Demand

- `references/network-access.md`: Step 0 network probing and package-source selection.
- `scripts/resolve_vllm_params.py`: Step 1 endpoint/model/backend snapshot; rerun only after endpoint changes, serving-parameter changes, restarts, or Step 4 changes to user-visible execution settings. The filename is retained for compatibility.
- `references/official-reference-search.md`: Step 2 exact dataset identity, reference score, metric, split/subset/version, and official dataset-level sampling guidance.
- `references/tool-select.md`: Step 3 tool selection. User-specified tools have highest priority; verified curated CSV recommendations are next when no user tool is specified.
- `references/confirmation-screen.md`: Step 4 user-wait screens. Render it exactly.
- `references/tool-prepare.md`: Step 5 tool readiness, dataset preparation, retry, service `max_model_len`, request-side `max_tokens` / `max_out_len`, and `batch_size`.
- `references/repair-checklist.md`: before round 1 and any Step 7 repair/rerun decision.
- `references/result-schemas.md`: before writing normalized JSON artifacts.
- `references/output-template.md`: before writing `result/<model_id>/summary.md`.
- `references/resolve-ssl-issue.md`: only for proxy certificate failures.
- `references/force-wait-user-input.md`: whenever a defined user-wait state has already been entered.

## Core Rules

- For outbound downloads, prefer China-accessible mirrors or acceleration sources when they provide the same resource; fall back to the official/global source when no suitable mirror is available or the mirror fails.
- Finish autonomously unless the active step is in a defined user-wait state, blocked state, or terminal completion.
- Do not hand control back while search, preparation, fallback, repair, restart, supervision, or evidence-based analysis can continue.
- Do not turn this workflow into an unsupervised background task. Launch success, a running job, a progress checkpoint, or partial artifacts are not completion.
- Step 4 is the only step that may ask the user to choose, confirm, or refine unresolved datasets, tools, or pre-launch execution settings. Other steps may wait only for external blockers.
- Keep `result/<model_id>/workflow_state.json` current before step transitions and whenever dataset, round, attempt, gate, wait state, or blocked state changes.
- Keep `result/<model_id>/precision_test.log` auditable with one short ISO-8601 UTC line per event: backups, confirmations, starts, stops, progress, fallbacks, parameter changes, restarts, network repairs, repairs, and rerun decisions.
- Every formal round, including later rounds, must pass startup supervision and first-20 validation.
- Preserve raw tool/model evidence under each round's `raw/`.
- Classify each failed sample with exactly one primary failure reason from `references/repair-checklist.md` or another explicit evidence-based category.
- Repair and rerun when a concrete recoverable non-model issue is auditable and either materially affects the reference-score gap or is expected to recover at least `1.0` point.
- Diagnostic probes are evidence only. Merge them into an official score only if Step 7 formal subset-rerun rules and `references/repair-checklist.md` allow it.

## Inputs

Accept natural language or CLI-style parameters and normalize them before execution.

| Parameter | Rule |
|---|---|
| `datasets` | Ordered list. Items may be `dataset|tool|reference_score`, `dataset|tool`, or `dataset`. Preserve exact order. If omitted, discover official published dataset candidates, complete Steps 2-3, then ask for exact datasets in Step 4. |
| `rounds` | Rounds per dataset. Default: `3`. |
| `model_url` | Priority: `user input -> detected supported local endpoint -> http://127.0.0.1:8000`. |
| `dataset_dir` | Priority: `user input -> /mnt/weight/datasets when it exists -> current working directory`. Store data under `raw/` or `tool_datasets/` by `references/tool-prepare.md`. |
| `temperature` / `top_p` / `top_k` | Priority: `user input -> official dataset-level value -> generation_config.json -> agent_reasoned_default`. User values apply globally. |
| `max_tokens` | Preserve user input as a Step 1 candidate only. Finalize tool-side `max_tokens` or `max_out_len` only in Step 5. |
| `batch_size` | Priority: `user input -> Agent-resolved current-service value -> 8`. Finalize it in Step 5 against the request token budget and service limits. |
| `timeout_seconds` | Priority: `user input -> 7200`. |
| `precision_delta` | Full Step 7 deficit analysis threshold. Default: `3` percentage points below reference. |

Normalization:

- Preserve the user-requested dataset identity. Do not silently replace it with another variant, subset, version, split, or cached local alternative.
- Treat `tool` and `reference_score` as dataset-level fields.
- If no reference score is available, record it as unavailable and skip only threshold-based delta checks for that dataset.

## Step Gate Contract

For every step:

- Enter only after the previous step completed, or when the workflow explicitly returns for rebuild, repair, rerun, fallback, or restart.
- Keep required artifacts updated using `references/result-schemas.md`.
- Advance only after required evidence, artifacts, and conclusions are written.
- Stop only in a defined user-wait or blocked state, then preserve evidence and follow `references/force-wait-user-input.md`.
- Do not mark a step complete from partial findings gathered in another step.

## Workflow

### Step 0: Network Connectivity Check

- Enter: at workflow start when outbound access may be needed.
- Keep updated: probe URLs from `references/network-access.md`; if all fail and proxy certificate errors appear, follow `references/resolve-ssl-issue.md` and retry; log probes and repairs.
- Advance: at least one probe URL is reachable, or the remaining workflow can proceed without outbound access.
- Stop: required outbound access remains unavailable after proxy and SSL repair paths are exhausted.

### Step 1: Collect Model Snapshot And Request Parameters

- Enter: after Step 0 or when endpoint/service settings changed.
- Keep updated: parse request fields; detect/confirm endpoint; run `scripts/resolve_vllm_params.py`; resolve serving backend, `model_id`, weight path, service `max_model_len`, deployment evidence, the `batch_size` candidate and its service-log evidence, timeout, sampling candidates, and `max_tokens` candidates; back up existing `result/<model_id>/` to `result/<model_id>_bak_<MMDDHHMM>` at new-task start; create `workflow_state.json`.
- Advance: request normalization, model snapshot, parameter candidates, fresh result root, and initial workflow state are complete.
- Stop: multiple local endpoint candidates are detected and the target cannot be resolved.

Step 1 hard rules: never finalize tool-side `max_tokens` or `max_out_len`; treat `generation_config.json` sampling values as fallback candidates; record thinking-mode and context-length evidence from user input, model README, or official publisher material. For vLLM or SGLang logs, use an active-service path established in the current conversation, evidenced by relevant scripts under the current working directory, or found through the existing `resolve_vllm_params.py` discovery chain; record the selected path and source.

### Step 2: Collect Dataset Facts And References

- Enter: after Step 1 for every requested or discovered dataset entry.
- Keep updated: follow `references/official-reference-search.md`; resolve exact identity, reference score, metric, split/subset/version, official sampling guidance, and final dataset-level `temperature`, `top_p`, `top_k`; update `execution_plan.json`.
- Advance: every active dataset has exact identity, reference-score status, and final dataset-level sampling parameters with sources.
- Stop: exact dataset identity or required official information remains unresolved after required search and cannot be handled safely.

Step 2 hard rules: local files, cached metadata, copied notes, and previous artifacts are clues only; missing reference score is not a blocker and enters no-comparison mode.

### Step 3: Collect Candidate Tools

- Enter: after Step 2 for each exact dataset.
- Keep updated: follow `references/tool-select.md`; record ordered `candidate_tools[]`, `selected_tool`, and `selected_tool_source` in `execution_plan.json`.
- Advance: every active dataset has a verified ordered candidate tool list and selected tool.
- Stop: no tool can be resolved after the required tool search.

Step 3 hard rules: if the user specified a tool, verify only that tool; if no user tool exists, follow curated recommendation and fallback ranking rules; defer execution-method and comparability metadata until Step 5 `tool_selection.json`.

### Step 4: Confirm The Evaluation Plan

- Enter: after Steps 2-3 or whenever a user reply changes datasets/tools/pre-launch settings.
- Keep updated: finalize `execution_plan.json`; if all dataset identities and selected tools are clear, set confirmation to `not_required`; otherwise render `references/confirmation-screen.md` exactly and wait for a real user reply.
- Advance: confirmation is not required, or required confirmation is resolved by a real user reply.
- Stop: required confirmation is pending.

Step 4 hard rules: bare acknowledgements such as `ok` are insufficient when required fields remain unresolved; if a reply introduces a new dataset, rerun Steps 2-3 for it unless identity and tool are already finalized.

### Step 5: Prepare And Launch The Current Round

- Enter: for the current dataset and round after Step 4, or after a repair/fallback/rerun returns here.
- Keep updated: create `result/<model_id>/<dataset>/round<k>/`; prepare tool environment and exact dataset through `references/tool-prepare.md`; record `total_samples`; configure retry and service `max_model_len`; finalize `max_tokens` first, then finalize `batch_size`; configure remaining request parameters; write `tool_selection.json` and `run_config.json`; append start records; launch evaluation and tee tool output to `raw/executor.log`.
- Advance: startup health is confirmed and Step 6 supervision can begin.
- Stop: tool preparation, dataset preparation, or launch remains impossible after allowed preparation and repair paths.

Step 5 hard rules: this is the only place that finalizes tool-side `max_tokens` or `max_out_len`; omit them when the selected path allows omission; for thinking models, verify the selected path lets thinking take effect before launch; for SGLang, verify the required reasoning parser and that the selected tool can pass model-specific request extras when official model instructions require them; startup success needs a live process, initialized output/config/log location, benchmark loading or request/progress evidence, and no concrete startup error.

### Step 6: Supervise The Running Round

- Enter: after Step 5 startup health is confirmed.
- Keep updated: supervise process health, progress growth, completed-sample growth, log errors, and artifact updates until terminal state; at first-20, normalize completed samples into `sample_results.jsonl`, write `first20_summary.md`, verify raw outputs/extracted answers, classify failed samples, and verify thinking evidence when applicable.
- Advance: round 1 reaches terminal state and required artifacts are available; later rounds continue by Step 8 rules.
- Stop: supervision cannot continue because of an external blocker such as credentials, firewall changes, or service recovery.

Step 6 hard rules: long delays before first completed samples can be normal when process and service logs show healthy progress; for SGLang with separated reasoning, preserve and inspect both `reasoning_content` and final `content`; do not return control after launch success, progress updates, first-20 completion, or clean checkpoints; if a non-model issue appears, preserve evidence and classify its scope. Continue the round for isolated failures. When affected sample ids are exact and comparability is preserved, prefer the Step 7 formal subset-rerun path. Stop the run, move the partial attempt to `aborted_attempt_<n>/`, fix it, and rerun the full round only when the issue is systemic, affected scope is unclear, or comparability is broken.

### Step 7: Analyze Round-1 Gap And Decide Repairs Or Reruns

- Enter: after round 1 terminal artifacts are available.
- Keep updated: write/update `failure_breakdown.json`, `score.json`, and `round_summary.md`; audit `answer_extraction_error`; if the gap exceeds `precision_delta`, analyze dominant failures with sample evidence through `references/repair-checklist.md`; verify local evaluation path before treating a material `model_answer_incorrect` gap as model capability.
- Advance: conclusion is finalized and all required repair, rescore, rerun, or no-rerun decisions are complete.
- Stop: evidence-based analysis, repair, rescoring, or rerun cannot continue because of an external blocker.

Step 7 hard rules: if `score >= reference_score` and no material recoverable non-model issue remains, skip deficit analysis; without a reference score, skip only delta comparison; keep finalized request settings, including `batch_size`, locked for reruns unless the user overrides them or a refreshed service snapshot changes them; if vLLM or SGLang startup parameters change, restart the service, rerun `scripts/resolve_vllm_params.py`, rewrite `run_config.json`, and rerun; subset reruns require exact affected sample ids and fair, additive, auditable merging under the same scoring flow and Step 5 parameter policy.

### Step 8: Finish Remaining Rounds And Finalize Outputs

- Enter: after Step 7 for the current dataset, or after each later round completes.
- Keep updated: run rounds `2..N` through the same Step 5 startup and Step 6 supervision gates; for each finalized later round, write/update `failure_breakdown.json`, `score.json`, and `round_summary.md`; write `result/<model_id>/summary.md` through `references/output-template.md`; average only finalized attempts.
- Advance: all requested rounds for the current dataset are finalized and the workflow moves to the next dataset or terminal completion.
- Stop: remaining rounds, final artifacts, or dataset-to-dataset continuation cannot proceed because of an external blocker.

## Output Contract

Write all outputs under `result/<model_id>`. Always produce:

- `execution_plan.json`
- `workflow_state.json`
- `precision_test.log`
- `summary.md`
- per-round `run_config.json`, `tool_selection.json`, `sample_results.jsonl`, `first20_summary.md`, `failure_breakdown.json`, `score.json`, `round_summary.md`, and `raw/`

## Completion Contract

The workflow is complete only when all requested datasets and rounds are finalized, required artifacts are written and validated, repair and rerun decisions are complete, no further agent-side action is needed, and `workflow_state.json` is terminal.
