#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate knowledge_index.md link integrity and surface dead links.

What this checks:
  1. LINK INTEGRITY — every `knowledge/...` path cited in the routing table
     must point to a real file on disk. Dangling links → the agent would
     Read a nonexistent file at query time. This is the #1 silent-rot risk.
  2. STUB DETECTION — files <500 bytes whose body is only a title + links
     (the TOC stub pages from the CANN repo). These are noise: the real
     content lives in their sibling files. Listed so you can prune them.

Exit codes:
  0 = clean (no dangling links). Stubs are reported but do not fail.
  1 = one or more dangling links found — fix before trusting the index.

Usage:
  python scripts/validate_index.py [--stubs] [--root PATH]
    --stubs   also list suspected stub files (info-only, default on)
    --root    skill root containing references/knowledge_index.md + knowledge/ (default: parent of scripts/)
"""
import os, re, sys, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
# skill root = parent of scripts/ (SKILL.md / references/ / knowledge/ live there)
DEFAULT_ROOT = os.path.dirname(HERE)
INDEX_REL = os.path.join("references", "knowledge_index.md")
KB_REL = "knowledge"

# a token that looks like a path: starts with knowledge/ and ends with a known ext
PATH_RE = re.compile(r'knowledge/[A-Za-z0-9_./\-]+\.(?:md|py|rst|sh|json)')
# also catch bare directory references like `knowledge/01-fault-diagnosis/`
DIR_RE = re.compile(r'`(knowledge/[A-Za-z0-9_./\-]+/)[`.]')


def main():
    ap = argparse.ArgumentParser(description="Validate knowledge_index.md links.")
    ap.add_argument("--root", default=DEFAULT_ROOT, help="skill root (default: parent of scripts/)")
    ap.add_argument("--stubs", action="store_true", default=True, help="also list suspected stub files")
    ap.add_argument("--no-stubs", dest="stubs", action="store_false")
    args = ap.parse_args()

    idx_path = os.path.join(args.root, INDEX_REL)
    kb_root = os.path.join(args.root, KB_REL)
    if not os.path.isfile(idx_path):
        print("ERROR: index not found at %s" % idx_path, file=sys.stderr)
        return 2
    if not os.path.isdir(kb_root):
        print("ERROR: knowledge/ not found at %s" % kb_root, file=sys.stderr)
        return 2

    with open(idx_path, encoding="utf-8") as f:
        text = f.read()

    # The index cites paths as `knowledge/...`, RELATIVE to the skill root
    # (= args.root, the dir containing references/ and knowledge/).
    skill_root = args.root

    # 1) explicit file paths cited in the index
    cited_files = sorted(set(PATH_RE.findall(text)))
    present, dangling = [], []
    for rel in cited_files:
        if os.path.isfile(os.path.join(skill_root, rel)):
            present.append(rel)
        else:
            dangling.append(rel)

    # 2) explicit directory references cited in the index
    cited_dirs = sorted(set(DIR_RE.findall(text)))
    dir_missing = [d for d in cited_dirs if not os.path.isdir(os.path.join(skill_root, d.rstrip("/")))]

    print("=" * 64)
    print("offline-knowledge-base — index validation")
    print("=" * 64)
    print("index:   %s" % os.path.relpath(idx_path, args.root))
    print("kb root: %s" % os.path.relpath(kb_root, args.root))
    total = 0
    for root, _, files in os.walk(kb_root):
        for fn in files:
            if fn.endswith((".md", ".py", ".rst", ".sh", ".json")):
                total += 1
    print("files on disk: %d" % total)
    print("file paths cited in index: %d" % len(cited_files))
    print("  present:  %d" % len(present))
    print("  dangling: %d" % len(dangling))
    print("dir refs cited in index:  %d" % len(cited_dirs))
    print("  missing dirs: %d" % len(dir_missing))

    if dangling:
        print("\n--- DANGLING FILE LINKS (must fix) ---")
        for d in dangling:
            print("  MISSING: %s" % d)
    if dir_missing:
        print("\n--- MISSING CITED DIRS ---")
        for d in dir_missing:
            print("  MISSING: %s" % d)

    # 3) stub detection — info only
    if args.stubs:
        stubs = []
        for root, _, files in os.walk(kb_root):
            for fn in files:
                if not fn.endswith(".md"):
                    continue
                fp = os.path.join(root, fn)
                try:
                    if os.path.getsize(fp) < 500:
                        body = open(fp, encoding="utf-8", errors="replace").read()
                        # a stub = short AND its non-whitespace body is basically a heading + links
                        nonlink = re.sub(r'\]\([^)]*\)', '', body)
                        nonlink = re.sub(r'^#.*$', '', nonlink, flags=re.M)
                        nonlink = re.sub(r'\s+', '', nonlink)
                        if len(nonlink) < 60:  # almost no prose
                            stubs.append(os.path.relpath(fp, args.root))
                except OSError:
                    pass
        stubs.sort()
        print("\n--- SUSPECTED STUB FILES (<500b, title+links only) ---")
        print("  count: %d (info-only; SKILL.md reminder #6 routes past these)" % len(stubs))
        for s in stubs[:20]:
            print("  %s" % s)
        if len(stubs) > 20:
            print("  ... and %d more" % (len(stubs) - 20))

    print("\n" + "=" * 64)
    if dangling:
        print("RESULT: FAIL — %d dangling link(s). Fix the index." % len(dangling))
        return 1
    print("RESULT: OK — no dangling links.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
