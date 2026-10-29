#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resolve ORPHN stub links: do the targets exist under a flattened name?

The 11-cann-tools/ files were downloaded with a FLATTENED name: the upstream
path `docs/zh/user_guides/env_vars/graph_building.md` became
`docs__zh__user_guides__env_vars__graph_building.md` (slashes → __). So a TOC
stub that links `[图编译](graph_building.md)` looks "orphan" under raw
basename match — the target `graph_building.md` doesn't exist as-is, but the
flattened sibling `...__graph_building.md` DOES.

This script re-checks every ORPHN stub's links two ways:
  (a) raw basename match anywhere in the same flattenable dir
  (b) "ends with __<target>" match in the stub's own subdir

If ALL links resolve after flattening, the stub is a TRUE TOC-stub (pruneable:
it only indexes content that lives in its flattened siblings). If some links
still don't resolve, those siblings were genuinely never downloaded.

Usage: python scripts/resolve_stub_links.py [--root PATH]
"""
import os, re, sys, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)
SKILL_REL = os.path.join(".claude", "skills", "offline-knowledge-base")
CANN_REL = os.path.join(SKILL_REL, "knowledge", "11-cann-tools")
LINK_RE = re.compile(r'\]\(([^)#]+?)(?:#[^)]*)?\)')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=DEFAULT_ROOT)
    args = ap.parse_args()
    cann = os.path.join(args.root, CANN_REL)
    if not os.path.isdir(cann):
        print("no cann dir", file=sys.stderr); return 2

    # index every cann file basename → set of full paths, once
    all_files = []  # (basename, fullpath)
    for root, _, files in os.walk(cann):
        for fn in files:
            all_files.append((fn, os.path.join(root, fn)))

    # find the ORPHN stubs (small files whose raw links miss, per analyze_stubs)
    orphns = []
    for root, _, files in os.walk(cann):
        for fn in files:
            if not fn.endswith(".md"):
                continue
            fp = os.path.join(root, fn)
            if os.path.getsize(fp) > 2000:
                continue
            body = open(fp, encoding="utf-8", errors="replace").read()
            links = [m for m in LINK_RE.findall(body)
                     if m and not m.startswith(("http://", "https://", "mailto:"))]
            stub_dir = os.path.dirname(fp)
            miss = [lk for lk in links
                    if not os.path.isfile(os.path.normpath(os.path.join(stub_dir, lk.replace("/", os.sep))))]
            if miss:
                orphns.append((fp, body, links, miss, stub_dir))

    print("=" * 80)
    print("ORPHN recheck — flattening-aware link resolution")
    print("=" * 80)
    true_toc, still_broken = [], []
    for fp, body, links, miss, stub_dir in sorted(orphns):
        rel = os.path.relpath(fp, os.path.join(args.root, SKILL_REL))
        unresolved = []
        for lk in miss:
            tgt_bn = os.path.basename(lk)
            # (a) raw basename anywhere
            hits = [p for bn, p in all_files if bn == tgt_bn]
            if hits:
                continue
            # (b) ends-with __<target> in same subdir (flattened sibling)
            flat_hits = [p for bn, p in all_files
                         if p.startswith(stub_dir + os.sep) and bn.endswith("__" + tgt_bn)]
            if flat_hits:
                continue
            # (c) ends-with __<target> anywhere in cann (cross-dir flatten)
            any_flat = [p for bn, p in all_files if bn.endswith("__" + tgt_bn)]
            if any_flat:
                continue
            unresolved.append(lk)
        if unresolved:
            still_broken.append((rel, len(links), len(miss), unresolved))
        else:
            true_toc.append(rel)

    print("\nTRUE-TOC stubs (all orphan links resolve after flattening → pruneable): %d"
          % len(true_toc))
    for r in true_toc:
        print("  " + r)
    print("\nSTILL-BROKEN stubs (some links have NO downloaded sibling — keep, or fetch missing): %d"
          % len(still_broken))
    for rel, nl, nm, unres in still_broken:
        print("  %s  (%d links, %d still-missing)" % (rel, nl, len(unres)))
        for u in unres[:6]:
            print("      unresolved: %s" % u)
        if len(unres) > 6:
            print("      ... +%d more" % (len(unres) - 6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
