#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a fetch manifest: map each genuine-missing basename to (repo, upstream_path).

A "genuine-missing" link is a `](target.md)` whose target resolves to NO file
on disk AND whose basename appears NOWHERE in the KB (so it's not just a
path-mismatch — the file genuinely isn't fetched yet).

For each genuine-missing link we record the GitCode repo it belongs to (derived
from the linking file's position under 11-cann-tools/<repo>/) and:
  - if the link target has a '/' sub-path, that sub-path IS the upstream path
    tail (the file lived at that relative location upstream);
  - if it's a bare basename, we record the linking file's reconstructed upstream
    dir as a HINT but mark NEEDS_TREE — a recursive tree-walk must confirm the
    exact path (the basename may live in a different upstream subdir).

Output: scripts/.fetch_manifest.tsv  (repo, upstream, basename, linker, local)
"""
import os, re, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = os.path.join(ROOT, ".claude", "skills", "offline-knowledge-base", "knowledge")
LINK_RE = re.compile(r'\]\(([^)]+\.md(?:#[^)]*)?)\)')

# local subdir under 11-cann-tools/ -> GitCode full-name.
# NOTE: the 5 formerly-"Ascend/cann-*" repos live directly under cann/ on
# GitCode (Ascend/cann-amct -> cann/amct, etc.). torch-npu is NOT on GitCode
# (its 2 genuine-missing links are GitHub-sourced, fetched separately or skipped).
REPO_MAP = {
    "cann-runtime": "cann/runtime",
    "cann-hccl": "cann/hccl",
    "cann-ge": "cann/ge",
    "cann-docs": "cann/docs",
    "cann-cann-bench": "cann/cann-bench",
    "cann-oam-tools": "cann/oam-tools",
    "cann-cann-recipes-infer": "cann/cann-recipes-infer",
    "cann-cann-learning-hub": "cann/cann-learning-hub",
    "cann-amct": "cann/amct",
    "cann-asc-devkit": "cann/asc-devkit",
    "cann-ascend-transformer-boost": "cann/ascend-transformer-boost",
    "cann-ops-test-kit": "cann/ops-test-kit",
    "torch-npu": None,  # not on GitCode; GitHub-sourced, handled separately
    "msprof": "Ascend/msprof",
    "msprobe": "Ascend/msprobe",
    "msmonitor": "Ascend/msmonitor",
    "mstt": "Ascend/mstt",
}


def main():
    basename_index = collections.defaultdict(set)
    for dp, _, fs in os.walk(KB):
        for n in fs:
            if n.endswith(".md"):
                basename_index[n].add(dp)

    rows = []
    seen = set()
    for dp, _, fs in os.walk(KB):
        for n in fs:
            fp = os.path.join(dp, n)
            try:
                text = open(fp, encoding="utf-8").read()
            except Exception:
                continue
            for m in LINK_RE.finditer(text):
                tgt = m.group(1)
                if tgt.startswith(("http://", "https://", "mailto:")):
                    continue
                t = tgt.lstrip().lstrip("./")
                if "#" in t:
                    t = t.split("#", 1)[0]
                if not t:
                    continue
                resolved = os.path.normpath(os.path.join(dp, t))
                if os.path.exists(resolved):
                    continue  # resolves fine
                b = os.path.basename(t)
                if not b.endswith(".md"):
                    continue
                if b in basename_index:
                    continue  # path-mismatch (basename exists somewhere)
                # genuine-missing. Find repo from linking file location.
                rel = os.path.relpath(dp, KB).replace("\\", "/")
                parts = rel.split("/")
                if len(parts) < 2 or parts[0] != "11-cann-tools":
                    continue  # non-cann category; GitHub-sourced, skip
                repo_local = parts[1]
                repo = REPO_MAP.get(repo_local)
                if repo is None:
                    # torch-npu: not on GitCode; mark for separate GitHub fetch
                    rows.append(("GITHUB:torch-npu", upstream, b,
                                rel + "/" + n, repo_local, "GITHUB"))
                    continue  # unknown mapping

                # Reconstruct the linking file's upstream dir from its flat name.
                flatname = n[:-3]  # strip .md
                segs = flatname.split("__")
                updir = "/".join(segs[:-1]) if len(segs) > 1 else ""

                if "/" in t:
                    upstream = t  # explicit sub-path
                    kind = "direct"
                else:
                    upstream = (updir + "/" + t) if updir else t
                    kind = "NEEDS_TREE"
                key = (repo, upstream)
                if key in seen:
                    continue
                seen.add(key)
                rows.append((repo, upstream, b, rel + "/" + n, repo_local, kind))

    out = os.path.join(ROOT, "scripts", ".fetch_manifest.tsv")
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write("repo\tupstream\tbasename\tlinker\tlocal\tkind\n")
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    print("wrote %s (%d rows)" % (out, len(rows)))
    by_repo = collections.Counter(r[0] for r in rows)
    needs_tree = sum(1 for r in rows if r[5] == "NEEDS_TREE")
    direct = len(rows) - needs_tree
    print("\n=== by repo ===")
    for repo, cnt in sorted(by_repo.items(), key=lambda x: -x[1]):
        print("  %-38s %d" % (repo, cnt))
    print("\ndirect path (pullable now): %d" % direct)
    print("needs tree resolution:      %d" % needs_tree)
    return 0


if __name__ == "__main__":
    sys.exit(main())
