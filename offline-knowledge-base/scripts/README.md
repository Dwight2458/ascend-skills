# scripts/ — maintenance tools for the offline knowledge base

These scripts keep the `offline-knowledge-base` skill (`/.claude/skills/offline-knowledge-base/`)
maintainable without re-deriving the fetch process from scratch each time. They
package the methods that were proven to work in this restricted network during
the original build (method rationale was recorded in build-session memory
`ascend-offline-fetch-method`, which did not migrate with the repo — this README
is the authoritative reference now).

## Quick reference

| script | what it does | when to run |
|---|---|---|
| `validate_index.py` | checks `knowledge_index.md` for dangling links; surfaces TOC stubs | after any edit to the index; CI-style smoke test |
| `fetch_github.py` | fetch GitHub repo content (tarball / file / tree) | pulling a new vllm-ascend release; ad-hoc single-file fetch |
| `fetch_gitcode.py` | fetch GitCode (CANN org) content (file / tree) | pulling CANN tool docs; Chinese-path files |
| `refresh.sh` | tarball an upstream ref, diff vs local KB, emit new/changed manifest | deciding what a version bump actually changes |

All scripts are safe to run from the repo root with no arguments beyond the
basics shown in `--help`. None of them touch the live `knowledge/` tree —
`refresh.sh` writes to a temp staging dir and a manifest, nothing else.

## Secrets

**No token is ever written to disk.** Both fetch scripts read the token from an
environment variable (`GITHUB_TOKEN` / `GITCODE_TOKEN`) or a `--token` flag, use
it in-process for the HTTP request, and drop it. `.gitignore` excludes
`*.token`, `.env`, `.env.*`, `secrets.json` as a backstop. Pass tokens inline:

```bash
# GitHub — one-off, token stays in env for this shell only
export GITHUB_TOKEN=ghp_xxx
python scripts/fetch_github.py tree vllm-project vllm-ascend --ref v0.24.0

# GitCode
export GITCODE_TOKEN=yyM...
python scripts/fetch_gitcode.py tree cann/docs --path docs/zh/troubleshooting
```

---

## validate_index.py

Checks the routing table (`knowledge_index.md`) the agent consults at query
time. The #1 silent-rot risk is a path in the index pointing at a file that no
longer exists — the agent would `Read` a missing file mid-diagnosis. This
catches that before the agent ever hits it.

```bash
# default — check links + list suspected stub files (stubs are info-only)
python scripts/validate_index.py

# just the link check, skip stub listing
python scripts/validate_index.py --no-stubs

# point at a different repo root (default: parent of scripts/)
python scripts/validate_index.py --root /path/to/repo
```

**Exit codes**: `0` clean · `1` dangling links found · `2` index/kb missing.

Key implementation detail: the index cites paths as `knowledge/...` **relative
to the skill root** (`.claude/skills/offline-knowledge-base/`), not the repo
root. The resolver joins against the skill root — checking against the repo
root was the original bug that falsely reported every link as dangling.

The ~27 TOC stub files in `11-cann-tools/` are surfaced for awareness but do
**not** fail validation. `SKILL.md` reminder #6 already routes the agent past
them to their linked sibling content files.

## fetch_github.py

Packages the three GitHub REST API methods that work when `git clone`,
`WebFetch`, and `raw.githubusercontent` all fail (which is the case in this
environment):

```bash
# 1. tree — list all file paths in a ref (recursive). Discover before fetching.
python scripts/fetch_github.py tree vllm-project vllm-ascend --ref v0.24.0

# 2. file — fetch a single file's raw bytes
python scripts/fetch_github.py file vllm-project vllm-ascend \
    docs/sources/models/README.md --ref v0.24.0 -o out.md

# 3. tarball — whole repo as .tar.gz in ONE request (best for bulk)
python scripts/fetch_github.py tarball vllm-project vllm-ascend \
    --ref v0.24.0 -o stage.tar.gz
```

- Unauthenticated rate limit is ~60 req/hr. Use `GITHUB_TOKEN` for bulk work.
- `tarball` validates the gzip magic bytes — if the API returned an HTML error
  page instead (common when the ref 404s), it warns and exits 2 rather than
  silently writing garbage.
- The contents-API `file` subcommand sets `Accept: application/vnd.github.v3.raw`
  so it returns raw bytes, not the JSON-wrapped base64 envelope.

## fetch_gitcode.py

GitCode hosts the CANN org's open-source mirrors. Two gotchas that bit the
original download are baked in:

```bash
# tree — list a directory's entries
python scripts/fetch_gitcode.py tree cann/docs --path docs/zh/troubleshooting

# file — fetch a single file (base64 content, auto-decoded)
python scripts/fetch_gitcode.py file cann/docs \
    "docs/zh/troubleshooting/使用说明.md" -o out.md
```

**Gotcha 1 — repo name drops the `cann-` prefix.** The GitCode full-names for
the CANN org repos are `cann/runtime`, `cann/hccl`, `cann/ge`, `cann/docs`,
`cann/oam-tools`, etc. — the `cann-` prefix seen in the GitHub mirror is
dropped. All default to the `master` branch (not `main`).

**Gotcha 2 — Chinese paths must be percent-encoded.** Paths with Chinese chars
(e.g. `使用说明.md`) must be run through `urllib.parse.quote(path, safe="/")`
before building the URL, or `urllib` raises
`UnicodeEncodeError('ascii', ..., 'ordinal not in range(128)')` when it
ASCII-encodes the HTTP request line. The **save path** (a UTF-8 string) is fine
via the Windows wide-char filesystem API — only the URL needs quoting. The
script handles this automatically.

**Gotcha 3 — token goes in the query string.** GitCode uses `?access_token=...`
query-param auth, not a header. The script wires that up; you just provide the
token via `GITCODE_TOKEN` or `--token`.

## refresh.sh

Given an upstream ref, fetches the whole-repo tarball, extracts it to a temp
staging dir, and classifies every source file against the local KB:

```bash
bash scripts/refresh.sh vllm-project vllm-ascend v0.24.0
# optional --token for private/rate-limited repos
```

Writes `refresh-manifest.txt` to the repo root with three buckets:

- **NEW** — basename not present locally (candidate to add)
- **CHANGED** — basename present but content differs (candidate to update)
- **SAME** — identical (no action)

**Matching is by basename, not full path** — deliberate. The local KB
renamed/flattened files during the original download
(`docs/zh/troubleshooting/使用说明.md` → `docs__zh__troubleshooting__使用说明.md`),
so path-equality would never match. Basename matching is a heuristic; review the
manifest by hand before acting on it. The staging tree is left at
`.refresh-stage/src` for inspection — `rm -rf .refresh-stage` when done.

## Network reality check

This environment has **no general internet**, but the GitHub REST API and
GitCode api/v5 are reachable. If a future fetch fails with a connection error,
the network policy may have tightened — the scripts will still work from a
machine with normal access, since they're plain `urllib` over HTTPS with no
proxy assumptions.
