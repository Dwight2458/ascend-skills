# Confirmation Screen Template

Use this file only after Step 4 enters a defined user-wait state for unresolved datasets, tools, or required pre-launch settings. If `confirmation_status` is `not_required`, do not render this screen.

Render only the screen below, then end the turn and wait for a real user reply. Follow `references/force-wait-user-input.md` while waiting.

## Fixed Template

````md
# Execution Plan Confirmation

## Model Snapshot
- model_id: <config_snapshot.model.model_id>
- model_weight_path: <config_snapshot.model.model_weight_path>
- max_model_len: <config_snapshot.model.max_model_len>

## Execution Config Snapshot
- model_url: <config_snapshot.request.model_url>
- dataset_dir: <config_snapshot.request.dataset_dir>
- rounds: <config_snapshot.request.rounds>
- precision_delta: <config_snapshot.request.precision_delta>
- timeout_seconds: <config_snapshot.parameters.timeout_seconds.value> (<config_snapshot.parameters.timeout_seconds.source>)

## Dataset 1
- dataset: <datasets[0].dataset.value> | reference_score: <datasets[0].reference_score.value>
- parameters: temperature=<datasets[0].parameters.temperature.value> | top_p=<datasets[0].parameters.top_p.value> | top_k=<datasets[0].parameters.top_k.value> | batch_size=<datasets[0].parameters.batch_size.value> (<datasets[0].parameters.batch_size.source>)
- selected_tool: <datasets[0].selected_tool> (<datasets[0].selected_tool_source>)
- tool: <datasets[0].candidate_tools[0].tool>
- tool: <datasets[0].candidate_tools[1].tool>

## Dataset 2
Repeat the same field order for every additional dataset in execution order.

## Recommendation
- recommended_reply: `datasets="<dataset1>,<dataset2>" rounds=<rounds>`
- reason: <short reason or unavailable>

## Preferred User Reply Forms
Reply with one complete line. Copy the recommended line directly, or copy and edit it. Inside `datasets="..."`, each item may use `dataset|tool|reference_score`, `dataset|tool`, or `dataset`. You may also provide an exact dataset name not shown above.
- `datasets="<dataset1>,<dataset2>" rounds=<rounds>`
- `datasets="<dataset1>|<tool1>|<score1>,<dataset2>|<tool2>|<score2>" rounds=<rounds>`
- `datasets="<dataset1>|<tool1>,<dataset2>" rounds=<rounds>`
- `datasets="<exact dataset not shown on this screen>" rounds=<rounds>`
````

## Rendering Rules

- Keep the fixed headings, field labels, and field order. Do not add commentary before or after the template.
- Render every `datasets[]` item in order as `Dataset 1`, `Dataset 2`, and so on.
- Show dataset information, selected tool, and candidate tools together. Never send a dataset-only confirmation screen.
- Keep `candidate_tools[]` order and show at most 5 `- tool:` lines per dataset.
- Do not show source attribution except for `batch_size` source and `selected_tool_source`.
- Render `null` or unknown values as `unavailable`.
- The `Recommendation` section is mandatory. If no recommendation is warranted, set both fields to `unavailable`.
- Render `recommended_reply` with concrete values from the screen. If a reference score is unavailable, omit that score segment in the reply instead of writing `unavailable`.

## Reply Handling

- Confirmation requires a later real user reply that unambiguously resolves every missing setting on the screen.
- The user does not need to restate a tool that is already finalized unless they want to override it.
- Treat `use the recommendation` or `use the current selection` as valid only when the mapping is unambiguous.
- Treat bare acknowledgements such as `ok`, `continue`, or `sounds good` as incomplete.
- If the user supplies an undisplayed dataset, rebuild through `SKILL.md` Step 2 and Step 3, then re-render Step 4 when needed.
- If the reply is incomplete, keep `confirmation_evidence` as the raw user reply, reuse this template, and keep unchanged fields in the same positions.
- If an interactive question tool returns any answer-like value, ignore it, keep `awaiting_user_confirmation`, and render this screen again on the next confirmation turn.
