#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orchestrator: resolve + batch-fetch all genuine-missing knowledge files.

Pipeline (all in-process, token from env, never persisted):
  1. Load manifest (scripts/.fetch_manifest.tsv): repo, upstream-hint, basename.
  2. For each unique repo, recursively walk its GitCode contents tree to build
     a basename->fullpath index (cached to scripts/.tree_cache/<repo>.json).
  3. Resolve each manifest row: match basename against its repo's tree.
     - direct rows: upstream already the right path; verify it's in the tree.
     - NEEDS_TREE rows: look up basename in the repo tree.
  4. Batch-fetch each resolved file via the contents API, save to the KB with
     flat __-naming under 11-cann-tools/<local>/.
  5. Emit a fetch report (resolved/unresolved/fetched/failed counts).

Resumable: skips files already on disk; re-uses cached tree JSON if present
(re-walk only if --refresh-trees). Paces all requests with 429 backoff.

Usage:
  GITCODE_TOKEN=... python fetch_genuine_missing.py [--refresh-trees]
                            [--fetch] [--repo cann/docs] [--dry-run]
"""
import os, sys, re, json, time, urllib.parse, urllib.request, base64, ssl, csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, ".claude", "skills", "offline-knowledge-base", "knowledge")
API = "https://gitcode.com/api/v5"
CTX = ssl.create_default_context()
CACHE = os.path.join(ROOT, "scripts", ".tree_cache")
os.makedirs(CACHE, exist_ok=True)

_last = [0.0]
def get(url, retries=6, pace=0.4):
    for i in range(retries):
        dt = time.time() - _last[0]
        if dt < pace:
            time.sleep(pace - dt)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kb-fetch"})
            with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = 5 * (2 ** i)
                sys.stderr.write(f"  429; sleep {wait}s (try {i+1}/{retries})\n")
                time.sleep(wait); continue
            if e.code in (404,):
                return None
            raise
        except Exception:
            if i == retries - 1: raise
            time.sleep(2 * (i + 1))
    return None

def token(): return os.environ.get("GITCODE_TOKEN", "")

def list_dir(repo, path, ref="master"):
    q = urllib.parse.urlencode({"ref": ref, "access_token": token()})
    url = f"{API}/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}?{q}"
    data = get(url)
    if data is None: return []
    arr = data if isinstance(data, list) else data.get("data", [])
    return arr if isinstance(arr, list) else []

def fetch_file(repo, path, ref="master"):
    q = urllib.parse.urlencode({"ref": ref, "access_token": token()})
    url = f"{API}/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}?{q}"
    data = get(url, pace=0.6)
    if data is None: return None
    content = data.get("content") if isinstance(data, dict) else None
    if content is None:
        return None
    return base64.b64decode(content).decode("utf-8", errors="replace")

def walk(repo, ref="master"):
    def _walk(path):
        for e in list_dir(repo, path, ref):
            t = e.get("type")
            p = e.get("path") or (path + "/" + e.get("name", ""))
            if t == "file":
                yield p
            elif t == "dir":
                yield from _walk(p)
    yield from _walk(".")

def tree_cache_path(repo):
    safe = repo.replace("/", "__")
    return os.path.join(CACHE, f"{safe}.json")

def get_tree(repo, refresh=False):
    cp = tree_cache_path(repo)
    if not refresh and os.path.exists(cp):
        try:
            return json.load(open(cp, encoding="utf-8"))
        except Exception:
            pass
    sys.stderr.write(f"  walking {repo} ...\n")
    base = {}
    files = []
    n = 0
    for p in walk(repo):
        files.append(p); n += 1
        b = os.path.basename(p)
        if b.endswith(".md"):
            base.setdefault(b, []).append(p)
    tree = {"repo": repo, "files": files, "basename": base,
            "n_files": n, "n_md": len(base)}
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(tree, f, ensure_ascii=False)
    sys.stderr.write(f"  {repo}: {n} files, {len(base)} md basenames\n")
    return tree

def flat_dest(local_repo, upstream_path):
    """Map an upstream path to a flat-named KB destination file."""
    # upstream path like docs/zh/user_guide/hccl_env/X.md
    # -> 11-cann-tools/<local>/docs__zh__user_guide__hccl_env__X.md
    p = upstream_path.replace("\\", "/").lstrip("./")
    flat = p.replace("/", "__")
    dest_dir = os.path.join(KB, "11-cann-tools", local_repo)
    os.makedirs(dest_dir, exist_ok=True)
    return os.path.join(dest_dir, flat)

def load_manifest():
    rows = []
    with open(os.path.join(ROOT, "scripts", ".fetch_manifest.tsv"),
              encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            rows.append(r)
    return rows

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-trees", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--repo", default=None, help="limit to one repo")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    rows = load_manifest()
    if a.repo:
        rows = [r for r in rows if r["repo"] == a.repo]

    repos = sorted({r["repo"] for r in rows if not r["repo"].startswith("GITHUB")})
    trees = {}
    for repo in repos:
        trees[repo] = get_tree(repo, refresh=a.refresh_trees)

    # resolve each row
    resolved, unresolved, dupes = [], [], 0
    seen_dest = set()
    for r in rows:
        if r["repo"].startswith("GITHUB"):
            unresolved.append((r, "github-sourced (skip)")); continue
        tree = trees.get(r["repo"])
        if not tree:
            unresolved.append((r, "no tree")); continue
        b = r["basename"]
        candidates = tree["basename"].get(b, [])
        if not candidates:
            unresolved.append((r, "basename not in tree")); continue
        # pick the candidate that best matches the upstream hint
        hint = r["upstream"]
        if hint.startswith("NEEDS_TREE:"):
            hint = hint.split("::", 1)[1] if "::" in hint else b
        # exact match preferred, else shortest path, else first
        exact = [c for c in candidates if c == hint]
        ch = exact or [c for c in candidates if hint in c] or candidates
        path = sorted(ch, key=len)[0]
        dest = flat_dest(r["local"], path)
        if dest in seen_dest:
            dupes += 1; continue
        seen_dest.add(dest)
        resolved.append((r, path, dest))

    sys.stderr.write(f"\nresolved {len(resolved)}, unresolved {len(unresolved)}, dupes {dupes}\n")

    fetched, failed, skipped = 0, 0, 0
    if a.fetch:
        for i, (r, path, dest) in enumerate(resolved):
            if os.path.exists(dest) and os.path.getsize(dest) > 0:
                skipped += 1; continue
            try:
                content = fetch_file(r["repo"], path)
                if content is None:
                    failed += 1
                    sys.stderr.write(f"  FAIL {r['repo']}:{path}\n"); continue
                with open(dest, "w", encoding="utf-8", newline="") as f:
                    f.write(content)
                fetched += 1
                if fetched % 20 == 0:
                    sys.stderr.write(f"  fetched {fetched}/{len(resolved)}\n")
            except Exception as e:
                failed += 1
                sys.stderr.write(f"  ERR {r['repo']}:{path} {e}\n")
        sys.stderr.write(f"\nFETCH DONE: +{fetched} new, {skipped} already-existed, {failed} failed\n")

    # report unresolved for review
    if unresolved:
        sys.stderr.write(f"\n--- unresolved ({len(unresolved)}) ---\n")
        for r, why in unresolved[:50]:
            sys.stderr.write(f"  [{why}] {r['repo']}  {r['basename']}  (linker {r['linker']})\n")
        if len(unresolved) > 50:
            sys.stderr.write(f"  ... +{len(unresolved)-50} more\n")

    print(json.dumps({
        "resolved": len(resolved), "unresolved": len(unresolved),
        "dupes": dupes, "fetched": fetched, "failed": failed,
        "skipped": skipped,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
