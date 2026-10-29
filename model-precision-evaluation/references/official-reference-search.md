# Official Reference Search

Use this in Step 2 for exact dataset identity, published reference scores, metrics, splits/subsets/versions, and official dataset-level `temperature`, `top_p`, or `top_k`.

## Search Order

1. Model publisher release notes, blog, technical report, README, model card, repo releases, or docs.
2. Official benchmark page, repo, docs, metadata, or release notes.
3. Publisher-maintained domestic model pages such as ModelScope.
4. Official domestic repo mirrors only as access paths when the primary repo is hard to reach.

If `model_weight_path` exists, inspect `<model_weight_path>/README.md` before web search. Treat it as authoritative only when it clearly belongs to the model publisher and matches the served model package.

Partial site failure is not enough to skip Step 2. If network access is usable, try other official or permitted URLs before declaring information unreachable.

## Authority Rules

- Final evidence must be published by the model publisher or official benchmark owner.
- Domestic model pages are authoritative only when clearly maintained by the model publisher or official org and they state the exact benchmark claim.
- Repo mirrors are final evidence only when they clearly map to the official repo/release and preserve exact model, dataset, metric, subset, version, split, and score details.
- Local files, cached pages, copied notes, community leaderboards, blog summaries, screenshots, and search snippets are clues only unless they clearly point to official evidence.

## Capture

Record:

- exact dataset name
- score value or `unavailable`
- metric
- version, subset, and split
- model variant or checkpoint
- source URL or local official path
- official dataset-level `temperature`, `top_p`, or `top_k` only when explicitly tied to the exact dataset/subset/version/formal path

## Search Rules

- Search model name first, then add `benchmark`, `evaluation`, `score`, `results`, or the exact dataset name.
- Accept a score only when it is explicitly published by an authority source.
- Accept `temperature`, `top_p`, or `top_k` only when explicitly tied to the exact dataset path being used. General chat or inference suggestions do not qualify.
- If sources disagree, keep both URLs and prefer the newer source with exact metric, subset, version, split, evaluation setting, and sampling parameters.
- If only a benchmark family is mentioned, keep exact identity unresolved.
- If identity, score, or sampling parameters remain unresolved, do not promote them to official values. Keep them unresolved and fall back by workflow priority.

## Fallback Search Venues

Use these only to find official publications; they do not replace authority rules.

| Site | Use | URL |
|---|---|---|
| ModelScope models | Domestic official model pages and benchmark claims | `https://www.modelscope.cn/models` |
| HF Mirror models | Mirrored Hugging Face model cards when primary access is slow or blocked | `https://hf-mirror.com/models` |

Suggested search phrases:

- `<model_name> benchmark`
- `<model_name> <exact_dataset_name>`
- `<model_name> score`
