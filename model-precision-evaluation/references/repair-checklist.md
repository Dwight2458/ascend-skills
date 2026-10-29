# Repair Checklist

Use before round 1 and before any rerun. Tool search belongs to Step 3.

## Classification

- Assign exactly one primary category per failed sample.
- At first-20, inspect every failed sample.
- Use `model_answer_incorrect` only after timeout, truncation, extraction/scoring, tool, dataset, and execution-side causes are reasonably excluded.
- If evidence conflicts, inspect enough raw output, logs, extraction, scoring, and config to justify the dominant category.
- If no category fits, assign a concrete evidence-based category and decide whether it is recoverable, material, and rerun-worthy.

## Taxonomy

| Category | Use when | Evidence | Action |
|---|---|---|---|
| `timeout` | Request/tool/eval flow hit a limit and caused failed, missing, or incomplete results. | Logs, exit status, planned vs completed samples, timeout/concurrency/length evidence. | Change timeout settings only with evidence; rerun when material. |
| `output_truncated` | Request or service length limit cut off output and affected quality or extraction. | Raw output, request `max_tokens`, service `--max-model-len`, incomplete answer evidence. | Repair length limit only when direct and material. |
| `answer_extraction_error` | Raw output has a recoverable answer but parser/extractor/judge/scorer reads it incorrectly. | Raw, extracted, reference, score; inspect at least 5 failed samples in gap analysis, or all if fewer. | Fix parser/extractor/judge/scoring only. |
| `tool_or_dataset_mismatch` | Tool path, prompt, adapter, split, subset, version, metric, or dataset identity differs from target. | Tool config, dataset files/counts, split/subset/version, metric, prompt/scoring path. | Fix identity/path/config and rerun formal round. |
| `model_answer_incorrect` | Output is complete, correctly extracted/scored, formal path verified, and no execution issue remains. | Complete output, correct scoring, formal-method alignment, thinking enabled when expected. | Treat as model capability unless new non-model evidence appears. |
| `other_non_model_issue` | Concrete recoverable tool/request/format/normalization/execution issue not covered above. | Raw outputs, logs, extraction, scoring, observable failure mode. | Repair/rerun only when concrete, auditable, material, recoverable. |

## Rerun Rules

- Repair/rerun when a recoverable non-model issue materially affects the score gap or should recover at least `1.0` point.
- If the dominant gap is verified `model_answer_incorrect`, record model capability and continue.
- Without a reference score, skip only delta comparison; still repair concrete material non-model issues.

## Probes And Score Merging

- Diagnostic probes differ from the formal round in tool path, prompt/request shape, scoring flow, sample set, or Step 5 parameter policy.
- Preserve probes as evidence only.
- Update an official score only from a full formal rerun or a formal subset rerun using the same tool, scoring flow, prompt/request policy, and Step 5 parameter policy.
- Formal subset rerun requires exact affected sample ids and a fair, additive, auditable merge.
