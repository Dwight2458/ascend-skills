# Evaluation Tool Select

Use this in Step 3 to produce a verified ordered tool choice for each exact dataset.

## Fixed Priority

1. User-specified inline `tool`.
2. Verified curated recommendation from `scripts/query_dataset_tool.py`.
3. Fallback search order below.

The curated CSV used by `scripts/query_dataset_tool.py` contains dataset-tool mappings already validated for this skill. When no user tool is specified, a verified curated recommendation outranks model-official, dataset-official, AISBench, EvalScope, OpenCompass, and other fallback tools.

## Selection Workflow

1. If the user specified `tool`, verify only that tool's exact-dataset support. If verified, set `selected_tool_source: user`. If not verified, enter the Step 3 user-wait path; do not search other tools.
2. If no user tool exists, run `scripts/query_dataset_tool.py --dataset "<dataset>"`.
3. If it returns `matched: true`, quick-check exact-dataset support for `recommended_tool`. If verified, set it as `candidate_tools[0]`, `selected_tool`, and `selected_tool_source: curated_recommendation`; stop tool search for that dataset.
4. If the recommendation is missing, ambiguous, or not support-verified in the current environment/tool version, use fallback search and set `selected_tool_source: agent_priority_default`.
5. If Step 2 created candidate dataset entries, collect `candidate_tools[]` for those entries and continue. Do not ask the user to choose from Step 3.

For each candidate record `tool`, `source`, `evidence_source`, and `task_name_or_adapter`. Only exact-dataset-supported tools may enter `candidate_tools[]`.

## Fallback Search

Use only when there is no user tool and no verified curated recommendation.

Ranking:

1. Model official evaluation script or repo.
2. Dataset official evaluation script or repo.
3. AISBench official docs or repo.
4. EvalScope official docs or repo.
5. OpenCompass official docs or repo.
6. Other officially documented exact-dataset-support tool.

Rules:

- Model official means the model publisher provides the script, command, harness, or runner for the exact dataset.
- Dataset official means the benchmark owner provides the evaluator, config, or runner for the exact dataset.
- Always check AISBench, EvalScope, and OpenCompass before Step 3 completes in the fallback path; do not stop after the first resolved tool.
- If those named tools do not resolve exact support, continue with other officially documented tools found during execution.
- Rank resolved candidates only by the ranking above, not by local installation state. Installation matters later in Step 5.

## Support Evidence

- Search the exact dataset name with the tool or repo name.
- Confirm support only from official script/config, code adapter or registry entry, official docs support matrix, or official benchmark runner.
- If docs mention only a benchmark family and not the exact subset, version, or split, keep support unresolved.
- Do not use package pages, blog posts, forum summaries, or reposted score tables as support evidence.
- Do not re-enter fallback search after a user-specified tool or curated recommendation has already resolved a verified exact-dataset tool.

Suggested search phrases:

- `<exact_dataset_name> evaluation script`
- `<tool_name> <exact_dataset_name>`
- `<tool_name> <exact_dataset_name> config`
