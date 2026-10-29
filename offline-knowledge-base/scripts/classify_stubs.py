#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Classify 11-cann-tools/ files by REAL content, not byte size.

The original ~74-stub count and analyze_stubs.py's "safe-to-prune" list both
rely on a byte-size ceiling, which is WRONG: it lumps together
  - genuine error-code diagnostics (EK0005.md, 269b — error msg + fix)
  - section intro paragraphs (hccl_env__debug_related.md, 169b — real prose)
  - actual empty stubs (docs__zh__env-vars___dump_log.md, 10b = "# 日志")

The true stub signal is CONTENT SHAPE: after stripping headings, markdown
links, HTML comments, and code fences, is there any explanatory prose left?
If the remainder is < ~40 non-whitespace chars, the file adds nothing the
agent can't get from its sibling files — it's a stub.

This classifier walks every .md in 11-cann-tools/, computes prose-bytes, and
partitions into:
  STUB   — near-zero prose (prune candidate; confirm not index-cited first)
  REAL   — has genuine content (KEEP regardless of size)

It also re-checks STUB link targets with flattening-aware resolution, so each
STUB is tagged: links-resolve (pure index, safe) vs links-missing (siblings
never downloaded — stub is a broken TOC, deleting loses the only breadcrumb).

Usage: python scripts/classify_stubs.py [--root PATH] [--probe N]
"""
import os, re, sys, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)
SKILL_REL = "."
CANN_REL = os.path.join("knowledge", "11-cann-tools")
INDEX_REL = os.path.join("references", "knowledge_index.md")
LINK_RE = re.compile(r'\]\(([^)#]+?)(?:#[^)]*)?\)')
PATH_RE = re.compile(r'knowledge/[A-Za-z0-9_./\-]+\.(?:md|py|rst|sh|json)')


def prose_bytes(body):
    """Non-whitespace chars left after removing headings/links/comments —
    KEEPING code-fence content, because error-code reference files put their
    diagnostic value (error format strings, examples) inside ```text fences.
    Dropping fences would make a 269b error-code entry look like an empty stub."""
    s = body
    s = re.sub(r'<!--.*?-->', '', s, flags=re.S)   # HTML comments
    # NOTE: do NOT strip ``` fences — their content is the payload for ref files.
    # Only strip the fence markers themselves so they don't count as prose.
    s = re.sub(r'```[a-zA-Z]*\n?', '', s)
    s = re.sub(r'^#.*$', '', s, flags=re.M)        # ATX headings
    s = re.sub(r'\[[^\]]*\]\([^)]*\)', '', s)      # [text](url) links (whole)
    s = re.sub(r'\]\([^)]*\)', '', s)              # bare ](url) leftovers
    s = re.sub(r'!\[[^\]]*\]', '', s)              # ![alt] image markers
    s = re.sub(r'^\s*[-*+]\s*$', '', s, flags=re.M)  # empty list bullets
    s = re.sub(r'\s+', '', s)                      # all whitespace
    return len(s)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--probe", type=int, default=40,
                    help="prose-bytes ceiling for STUB (default 40)")
    args = ap.parse_args()
    cann = os.path.join(args.root, CANN_REL)
    idx_path = os.path.join(args.root, INDEX_REL)
    if not os.path.isdir(cann):
        print("no cann dir", file=sys.stderr); return 2

    cited = set()
    with open(idx_path, encoding="utf-8") as f:
        cited = set(PATH_RE.findall(f.read()))
    cited_basenames = {c.split("/")[-1] for c in cited}

    all_files = []
    for root, _, files in os.walk(cann):
        for fn in files:
            all_files.append((fn, os.path.join(root, fn)))

    stubs, reals = [], []
    for root, _, files in os.walk(cann):
        for fn in files:
            if not fn.endswith(".md"):
                continue
            fp = os.path.join(root, fn)
            body = open(fp, encoding="utf-8", errors="replace").read()
            pb = prose_bytes(body)
            rel = os.path.relpath(fp, os.path.join(args.root, SKILL_REL)).replace(os.sep, "/")
            if pb <= args.probe:
                stubs.append((rel, pb, body))
            else:
                reals.append((rel, pb))
    stubs.sort(key=lambda r: r[1])
    print("=" * 80)
    print("content-aware classification — 11-cann-tools/ (probe ceiling = %d prose-bytes)" % args.probe)
    print("=" * 80)
    print("REAL (has prose, KEEP): %d   STUB (near-zero prose): %d" % (len(reals), len(stubs)))

    print("\n--- STUB breakdown ---")
    safe_prune, broken_toc, cited_keep = [], [], []
    for rel, pb, body in stubs:
        is_cited = rel in cited or os.path.basename(rel) in cited_basenames
        if is_cited:
            cited_keep.append(rel); continue
        # flattening-aware link resolution
        links = [m for m in LINK_RE.findall(body)
                 if m and not m.startswith(("http://", "https://", "mailto:"))]
        stub_dir = os.path.dirname(os.path.join(args.root, SKILL_REL, *rel.split("/")))
        unresolved = []
        for lk in links:
            tgt_bn = os.path.basename(lk)
            if any(bn == tgt_bn for bn, _ in all_files):
                continue
            if any(p.startswith(stub_dir + os.sep) and bn.endswith("__" + tgt_bn)
                   for bn, p in all_files):
                continue
            if any(bn.endswith("__" + tgt_bn) for bn, _ in all_files):
                continue
            unresolved.append(lk)
        if unresolved:
            broken_toc.append((rel, pb, len(links), len(unresolved), unresolved))
        else:
            safe_prune.append((rel, pb, len(links)))

    print("  safe-to-prune (pure stub, all links resolve OR no links): %d" % len(safe_prune))
    for rel, pb, nl in safe_prune:
        print("    PRUNE  prose=%-4d links=%-2d  %s" % (pb, nl, rel))
    print("  broken-TOC (links to undownloaded siblings — fetch or keep): %d" % len(broken_toc))
    for rel, pb, nl, nu, unres in broken_toc:
        print("    KEEP?  prose=%-4d links=%-2d miss=%-2d  %s" % (pb, nl, nu, rel))
        for u in unres[:4]:
            print("             missing: %s" % u)
    print("  cited-by-index (do NOT delete): %d" % len(cited_keep))
    for r in cited_keep:
        print("    CITED  %s" % r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
