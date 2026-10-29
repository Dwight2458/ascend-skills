# Summary Template

Use this structure for `result/<model_id>/summary.md`. Keep detailed evidence in each round directory.

```markdown
# Precision Evaluation Summary

## Global Overview

| Field | Value |
|---|---|
| Model URL | `<model_url>` |
| Model ID | `<model_id>` |
| Model Weight Path | `<model_weight_path or unknown>` |
| Serving backend | `<vllm / sglang / unknown>` |
| max_model_len | `<initial> -> <final>` |
| Deployment | `<initial> -> <final or unchanged/unknown>` |
| Dataset order | `<dataset1, dataset2, ...>` |
| Rounds per dataset | `<rounds>` |
| Dataset root | `<resolved dataset_root>` |
| Precision delta | `<precision_delta>%` |
| Generated at | `<UTC timestamp>` |

## Dataset: <dataset_name>

| Field | Value |
|---|---|
| Evaluation tool | `<tool>` |
| Tool source | `<user / curated_recommendation / agent_priority_default / agent_fallback>` |
| Total samples | `<total_samples>` |
| Successful samples | `<success_count>` |
| Finalized rounds | `<round_count>` |
| Average score | `<avg_score>` |
| Reference score | `<reference_score or unavailable>` |
| Average delta | `<avg_score - reference_score or unavailable>` |
| Dataset source | `<local_dataset_path / URL / unavailable>` |
| Evaluation method | `<official_pipeline / official_evaluator_with_adapter / generic_tool>` |
| Leaderboard-comparable | `<yes / partial / no>` |
| Comparability note | `<short reason>` |

### Effective Parameters

| Parameter | Value | Source |
|---|---|---|
| temperature | `<value or omitted>` | `<source>` |
| top_p | `<value or omitted>` | `<source>` |
| top_k | `<value or omitted>` | `<source>` |
| timeout_seconds | `<value>` | `<source>` |

Additional generation parameters: `<none or compact key=value(source) list>`.

### Round Results

| Round | Duration | Score | Reference | Delta | Rerun | Note |
|---:|---|---:|---:|---:|---|---|
| 1 | `<hh:mm:ss>` | `<score>` | `<ref>` | `<delta>` | `<yes/no>` | `<none or short abnormal note>` |

### Failure Breakdown By Round

#### Round 1

| Failure reason | Count | Ratio vs total |
|---|---:|---:|
| timeout | `<count>` | `<ratio>` |
| output_truncated | `<count>` | `<ratio>` |
| answer_extraction_error | `<count>` | `<ratio>` |
| model_answer_incorrect | `<count>` | `<ratio>` |
| other_non_model_issue | `<count>` | `<ratio>` |

### Round Request Audit

| Round | batch_size | batch source | retry | max_tokens | max_tokens source | max_tokens note |
|---:|---:|---|---|---|---|---|
| 1 | `<value>` | `<source>` | `<value or not_applicable>` | `<value or omitted>` | `<source>` | `<blank or short reason>` |

### Adjustments And Artifact Paths

| Stage | Change | Reason | Evidence |
|---|---|---|---|
| `<stage or none>` | `<change or none>` | `<reason or none>` | `<path or none>` |

- Round 1 artifacts: `result/<model_id>/<dataset>/round1/`
```

## Writing Notes

- Use one dataset section per dataset and report finalized rounds only.
- Include additional generation parameters only when actually sent.
- In `Adjustments And Artifact Paths`, include restart, rerun, repair, formal subset rerun, service/request parameter change, and tool fallback events. If none occurred, write `none`.
- Keep one failure table per round; do not merge rounds.
- In `Round Request Audit`, always show `retry` and `max_tokens source`; use `not_applicable` for retry when unavailable.
- If `max_tokens` was explicit, explain why; if omitted, write `omitted` or `omitted_by_policy`.
- `Delta` means `score - reference_score`; use `unavailable` when no official score exists.
