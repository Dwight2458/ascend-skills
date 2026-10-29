# Result Schemas

Write artifacts under `result/<model_id>/`. JSON blocks show required keys; optional keys may be omitted. Use `null` for unavailable required values.

Sources: `user`, `agent`, `official`, `generation_config`, `detected`, `default`, `agent_reasoned_default`, `agent_adjusted`, `agent_fallback`, `model_readme`, `tool_docs`, `omitted`, `omitted_by_policy`. `evidence_source`: `user_input`, `agent_reasoning`, absolute path, or URL.

## `workflow_state.json`

```json
{
  "current_step": 6,
  "step_status": "in_progress",
  "completed_steps": [0, 1, 2, 3, 4, 5],
  "workflow_status": "active",
  "stop_allowed": false,
  "current_dataset": "MMLU",
  "dataset_index": 1,
  "current_round": 1,
  "current_attempt": 1,
  "current_gate": "step6_early_validation",
  "next_required_action": "resume supervised round execution",
  "blocking_reason": null
}
```

Create in Step 1. `current_step` is `1..8`; Step 0 appears only in `completed_steps`. `workflow_status`: `active`, `awaiting_user`, `blocked`, `completed`. Keep active dataset/round/attempt/gate fields `null` when inactive.

## `execution_plan.json`

```json
{
  "confirmation_status": "not_required",
  "confirmation_evidence": null,
  "datasets": [
    {
      "dataset": {"value": "MMLU", "source": "user", "evidence_source": "user_input"},
      "reference_score": {"value": 70.4, "source": "official", "evidence_source": "https://source"},
      "parameters": {
        "temperature": {"value": 0, "source": "user", "evidence_source": "user_input"},
        "top_p": {"value": 0.95, "source": "generation_config", "evidence_source": "/path/generation_config.json"},
        "top_k": {"value": 20, "source": "agent_reasoned_default", "evidence_source": "agent_reasoning"},
        "batch_size": {"value": 16, "source": "detected", "evidence_source": "/path/to/server.log", "note": "request_tokens=4096; kv_cap=32; graph_cap=4xDP4=16"}
      },
      "selected_tool": "OpenCompass",
      "selected_tool_source": "curated_recommendation",
      "candidate_tools": [
        {"tool": "OpenCompass", "source": "agent", "evidence_source": "/path/tool-support", "task_name_or_adapter": "mmlu"}
      ]
    }
  ],
  "config_snapshot": {
    "request": {"model_url": "http://127.0.0.1:8000", "dataset_dir": "/data/evalsets", "rounds": 3, "precision_delta": 3},
    "model": {"model_id": "mock-model", "model_weight_path": "/models/mock-model", "max_model_len": 40960, "serving_backend": "vllm"},
    "parameters": {"timeout_seconds": {"value": 7200, "source": "default"}}
  }
}
```

Optional: `config_snapshot.model.deployment`. Record `config_snapshot.model.serving_backend` as `vllm` or `sglang` when resolved. `confirmation_status`: `awaiting_user_confirmation`, `confirmed`, `not_required`. Keep `candidate_tools[]` as Step 3 evidence only, ranked, maximum 5. `selected_tool_source`: `user`, `curated_recommendation`, `agent_priority_default`. Use `reference_score.value: null` for no-comparison mode.

## `run_config.json`

```json
{
  "dataset": "MMLU",
  "round": 1,
  "model_url": "http://127.0.0.1:8000",
  "model_id": "mock-model",
  "model_weight_path": "/models/mock-model",
  "serving_backend": "vllm",
  "selected_tool": "AISBench",
  "total_samples": 14042,
  "reference_score": 70.4,
  "max_model_len": 40960,
  "parameters": {
    "batch_size": {"value": 16, "source": "detected", "evidence_source": "/path/to/server.log", "note": "request_tokens=4096; kv_cap=32; graph_cap=4xDP4=16"},
    "tool_retry_count": 1,
    "max_tokens": {"value": null, "source": "omitted_by_policy"},
    "temperature": {"value": 0, "source": "user"},
    "top_p": {"value": 0.95, "source": "generation_config"},
    "top_k": {"value": 20, "source": "agent_reasoned_default"},
    "timeout_seconds": {"value": 7200, "source": "default"}
  }
}
```

Optional: `serving_backend`, `service_deployment`, `service_control`, `parameters.*.note`, `parameters.max_tokens.lock_reason`, `parameters.additional_generation_parameters`, `adjustments`. Record `serving_backend` as `vllm` or `sglang` when resolved. Values are final pre-launch values. `selected_tool` is the executed tool. Finalize `max_tokens` only in Step 5 by `references/tool-prepare.md`; if omitted by policy, keep `value: null` and `source: omitted_by_policy`.

## `tool_selection.json`

```json
{
  "dataset": "OCRBench",
  "tool": "EvalScope Native",
  "selection_source": "agent_priority_default",
  "path_level": "generic",
  "evaluation_method": "generic_tool",
  "method_source": "generic_tool_docs + local_adapter",
  "official_evaluator": "not_required",
  "official_comparability": "partial",
  "comparability_note": "generic path is used",
  "task_name_or_adapter": "ocr_bench",
  "local_dataset_path": "/data/evalsets/tool_datasets/evalscope/OCRBench",
  "selection_reason": "selected tool is the executed tool"
}
```

Optional: `equivalence_proven`, `sample_output_capability`, `repair_knobs`, `subset_rerun_supported`, `dataset_count_method`, `fallback_from`, `fallback_reason`. `selection_source`: `user`, `curated_recommendation`, `agent_priority_default`, `agent_fallback`. `local_dataset_path` is the actual execution path.

## `sample_results.jsonl`

One compact JSON object per evaluated sample; preserve raw evidence under `raw/`.

```json
{
  "sample_id": "42",
  "target": "B",
  "extracted_prediction": "B",
  "score": 1.0,
  "success": true,
  "failure_reason": null,
  "stop_reason": "stop",
  "input_tokens": 512,
  "output_tokens": 128,
  "thinking_present": true,
  "content_present": true,
  "raw_source": ["raw/predictions.jsonl"]
}
```

Successful samples use `failure_reason: null`; failed samples use exactly one primary reason. Token counts may be `null`. `raw_source` may be a string or array.

## Markdown Summaries

`first20_summary.md`: inspected/correct/failed counts, thinking evidence status when expected, failure categories/counts, failed-sample lines with `sample_id`, `target`, extracted prediction, failure reason, stop reason, and gate conclusions.

`round_summary.md`: dataset, round, total/correct samples, score, reference score, delta, duration when available, rerun/repair/subset-rerun/tool-fallback/diagnostic-probe status, failure breakdown, abnormal raw evidence paths, and conclusion: `model_capability` or `recoverable_non_model_issue` when failures remain.

## `failure_breakdown.json`

```json
{
  "dataset": "MMLU",
  "round": 1,
  "total_samples": 14042,
  "success_count": 9860,
  "failure_reasons": [
    {"reason": "timeout", "count": 40, "ratio_vs_total": 0.0028},
    {"reason": "model_answer_incorrect", "count": 4142, "ratio_vs_total": 0.295}
  ]
}
```

Write every finalized round. Use `references/repair-checklist.md` taxonomy. Use zero counts when there are no failed samples.

## `score.json`

```json
{
  "dataset": "MMLU",
  "round": 1,
  "score": 70.2,
  "reference_score": 70.4,
  "delta": -0.2,
  "duration_seconds": 4950.3,
  "rerun_performed": false
}
```

`delta = score - reference_score`. In no-comparison mode, keep `reference_score: null` and `delta: null`.
