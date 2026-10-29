#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch all genuine-missing knowledge files via shallow git clone.

The recursive GitCode contents-API approach is rate-limited to uselessness
(429 every few calls, no X-RateLimit headers, long backoffs). A shallow
`git clone --depth 1` fetches the ENTIRE repo in one shot with no rate limit,
so we clone each needed repo once, build a basename->path index from the
local working tree, then copy resolved files into the KB with flat __-naming.

Pipeline:
  1. Load manifest (.fetch_manifest.tsv).
  2. For each unique repo: shallow-clone to scripts/.clones/<repo> (skip if
     already cloned unless --refresh-clones).
  3. Build basename->fullpath index per repo (scan the clone for *.md).
  4. Resolve each manifest row against its repo's index.
  5. Copy resolved files to KB flat-name destinations (skip if already present
     unless --overwrite).

Token: read from $GITCODE_TOKEN, used in-process only (never persisted).

Usage:
  GITCODE_TOKEN=... python fetch_via_clone.py [--refresh-clones]
                            [--repo cann/docs] [--dry-run] [--overwrite]
"""
import os, sys, re, json, subprocess, shutil, csv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, ".claude", "skills", "offline-knowledge-base", "knowledge")
CLONES = os.path.join(ROOT, "scripts", ".clones")
os.makedirs(CLONES, exist_ok=True)


def clone_repo(repo):
    """Shallow-clone a GitCode repo using oauth2 token auth."""
    dest = os.path.join(CLONES, repo.replace("/", "__"))
    if os.path.exists(os.path.join(dest, ".git")):
        return dest, False  # already cloned
    tok = os.environ.get("GITCODE_TOKEN", "")
    url = f"https://oauth2:{tok}@gitcode.com/{repo}.git"
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(
        ["git", "clone", "--depth", "1", "--branch", "master",
         "--single-branch", url, dest],
        env=env, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        sys.stderr.write(f"  CLONE FAIL {repo}: {r.stderr[:300]}\n")
        return None, False
    return dest, True


def index_clone(clone_dir):
    """basename -> [relpath] for all .md files in the clone."""
    base = {}
    for dp, _, fs in os.walk(clone_dir):
        if ".git" in dp.split(os.sep):
            continue
        for n in fs:
            if n.endswith(".md"):
                full = os.path.join(dp, n)
                rel = os.path.relpath(full, clone_dir).replace("\\", "/")
                base.setdefault(n, []).append(rel)
    return base


def flat_dest(local_repo, upstream_path):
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
    ap.add_argument("--refresh-clones", action="store_true")
    ap.add_argument("--repo", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args()

    if a.refresh_clones:
        shutil.rmtree(CLONES, ignore_errors=True)
        os.makedirs(CLONES, exist_ok=True)

    rows = load_manifest()
    if a.repo:
        rows = [r for r in rows if r["repo"] == a.repo]

    repos = sorted({r["repo"] for r in rows if not r["repo"].startswith("GITHUB")})
    indexes = {}
    for repo in repos:
        sys.stderr.write(f"cloning {repo} ...\n")
        clone_dir, _ = clone_repo(repo)
        if clone_dir is None:
            indexes[repo] = None
            continue
        indexes[repo] = index_clone(clone_dir)
        n = sum(len(v) for v in indexes[repo].values())
        sys.stderr.write(f"  {repo}: {len(indexes[repo])} md basenames, {n} paths\n")

    resolved, unresolved, dupes = [], [], 0
    seen_dest = set()
    for r in rows:
        if r["repo"].startswith("GITHUB"):
            unresolved.append((r, "github-sourced")); continue
        idx = indexes.get(r["repo"])
        if not idx:
            unresolved.append((r, "no clone")); continue
        b = r["basename"]
        candidates = idx.get(b, [])
        if not candidates:
            unresolved.append((r, "basename not in clone")); continue
        hint = r["upstream"]
        if hint.startswith("NEEDS_TREE:"):
            hint = hint.split("::", 1)[1] if "::" in hint else b
        exact = [c for c in candidates if c == hint]
        ch = exact or [c for c in candidates if hint and hint in c] or candidates
        path = sorted(ch, key=len)[0]
        dest = flat_dest(r["local"], path)
        if dest in seen_dest:
            dupes += 1; continue
        seen_dest.add(dest)
        resolved.append((r, path, dest))

    sys.stderr.write(f"\nresolved {len(resolved)}, unresolved {len(unresolved)}, "
                     f"dupes {dupes}\n")

    copied, skipped, failed = 0, 0, 0
    if not a.dry_run:
        for r, path, dest in resolved:
            if os.path.exists(dest) and os.path.getsize(dest) > 0 and not a.overwrite:
                skipped += 1; continue
            clone_dir = os.path.join(CLONES, r["repo"].replace("/", "__"))
            src = os.path.join(clone_dir, path.replace("/", os.sep))
            if not os.path.exists(src):
                failed += 1
                sys.stderr.write(f"  MISSING in clone: {r['repo']}:{path}\n")
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(src, dest)
            copied += 1
        sys.stderr.write(f"\nCOPY DONE: +{copied} new, {skipped} existed, {failed} failed\n")

    if unresolved:
        sys.stderr.write(f"\n--- unresolved ({len(unresolved)}) ---\n")
        by_repo = {}
        for r, why in unresolved:
            by_repo.setdefault(r["repo"], []).append((r["basename"], why))
        for repo, items in sorted(by_repo.items()):
            sys.stderr.write(f"  [{repo}] {len(items)} unresolved:\n")
            for b, why in items[:15]:
                sys.stderr.write(f"    {b}  ({why})\n")
            if len(items) > 15:
                sys.stderr.write(f"    ... +{len(items)-15} more\n")

    print(json.dumps({
        "resolved": len(resolved), "unresolved": len(unresolved),
        "dupes": dupes, "copied": copied, "failed": failed,
        "skipped": skipped,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
