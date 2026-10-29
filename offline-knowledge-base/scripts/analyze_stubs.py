#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Analyze TOC stub files in 11-cann-tools/ — are they safe to prune?

For each file under knowledge/11-cann-tools/ below a size threshold, extract
the markdown links it points to (sibling content files), and check whether
those siblings exist on disk. Output a table so we can decide: a stub is a
prune candidate if it (1) is not cited by knowledge_index.md and (2) its linked
siblings all exist (so we lose nothing by deleting the stub itself).

Usage:
  python scripts/analyze_stubs.py [--max-bytes N] [--root PATH]
"""
import os, re, sys, argparse, collections

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)
SKILL_REL = os.path.join(".claude", "skills", "offline-knowledge-base")
KB_REL = os.path.join(SKILL_REL, "knowledge")
INDEX_REL = os.path.join(SKILL_REL, "references", "knowledge_index.md")
CANN_REL = os.path.join(KB_REL, "11-cann-tools")

# markdown link [text](target) where target looks like a sibling file
LINK_RE = re.compile(r'\]\(([^)#]+?)(?:#[^)]*)?\)')
PATH_RE = re.compile(r'knowledge/[A-Za-z0-9_./\-]+\.(?:md|py|rst|sh|json)')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--max-bytes", type=int, default=2000,
                    help="size ceiling for 'stub' (default 2000 — matches original ~74 count)")
    args = ap.parse_args()

    cann_root = os.path.join(args.root, CANN_REL)
    index_path = os.path.join(args.root, INDEX_REL)
    if not os.path.isdir(cann_root):
        print("ERROR: %s not found" % cann_root, file=sys.stderr); return 2

    # gather files cited anywhere in the index (so we never prune a cited stub)
    cited = set()
    with open(index_path, encoding="utf-8") as f:
        cited = set(PATH_RE.findall(f.read()))

    rows = []
    for root, _, files in os.walk(cann_root):
        for fn in files:
            if not fn.endswith(".md"):
                continue
            fp = os.path.join(root, fn)
            sz = os.path.getsize(fp)
            if sz > args.max_bytes:
                continue
            body = open(fp, encoding="utf-8", errors="replace").read()
            # sibling links: resolve relative to the stub's own dir
            stub_dir = os.path.dirname(fp)
            links = []
            for m in LINK_RE.findall(body):
                # skip http/https and anchors
                if m.startswith(("http://", "https://", "mailto:")):
                    continue
                if not m:
                    continue
                links.append(m)
            present, missing = [], []
            for lk in links:
                # resolve relative to stub dir, normalize backslashes
                tgt = os.path.normpath(os.path.join(stub_dir, lk.replace("/", os.sep)))
                (present if os.path.isfile(tgt) else missing).append(lk)
            rel = os.path.relpath(fp, os.path.join(args.root, SKILL_REL))
            is_cited = rel.replace(os.sep, "/") in cited or fn in {c.split("/")[-1] for c in cited}
            rows.append((rel, sz, len(links), len(present), len(missing), is_cited, missing))

    rows.sort(key=lambda r: (r[5], r[6], r[1]))  # cited last, then by missing count
    print("=" * 80)
    print("stub analysis — 11-cann-tools/ (<= %d bytes)" % args.max_bytes)
    print("=" * 80)
    print("%-4s %-6s %-6s %-6s %-6s  %s" % ("OK?", "size", "links", "have", "miss", "file"))
    n_safe, n_cited, n_orphan_link = 0, 0, 0
    for rel, sz, nl, np_, nm, cited_q, missing in rows:
        ok = "YES" if (not cited_q and nm == 0) else ("CITE" if cited_q else "ORPHN")
        if ok == "YES": n_safe += 1
        elif ok == "CITE": n_cited += 1
        else: n_orphan_link += 1
        print("%-4s %-6d %-6d %-6d %-6d  %s" % (ok, sz, nl, np_, nm, rel))
        if missing:
            for m in missing[:3]:
                print("             missing sibling: %s" % m)
    print("\nsummary: %d stubs total | %d safe-to-prune | %d cited-by-index (keep) | %d have orphan links (review)"
          % (len(rows), n_safe, n_cited, n_orphan_link))
    print("\nSAFE-TO-PRUNE list (verbatim paths, relative to skill root):")
    for rel, sz, nl, np_, nm, cited_q, missing in rows:
        if not cited_q and nm == 0:
            print("  " + rel.replace(os.sep, "/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
