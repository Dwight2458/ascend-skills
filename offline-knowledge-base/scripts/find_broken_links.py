#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Find broken intra-doc markdown links in the knowledge base.

Scans knowledge/ for markdown links of the form ](sibling.md) or ](./path)
that point to OTHER .md files (not http/https), resolves them relative to the
linking file's directory, and reports which targets are MISSING on disk.

This is the authoritative way to find the ~89 missing sibling files behind the
broken-TOC stubs (PROVENANCE.md §5).

Exit 0 always; prints a report.
"""
import os, re, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = "knowledge"

# markdown link to a .md target, relative path in parens; skip http/https/anchors
LINK_RE = re.compile(r'\]\(([^)]+\.md)(?:#[^)]*)?\)')

def main():
    # First pass: build an index of every .md basename in the KB so we can
    # tell a genuine fetch candidate (basename exists NOWHERE) from a
    # path-mismatch false positive (basename exists under another category).
    basename_to_dirs = collections.defaultdict(set)
    for dirpath, _, files in os.walk(KB):
        for name in files:
            if name.endswith(".md"):
                basename_to_dirs[name].add(dirpath)
    n_unique_basenames = len(basename_to_dirs)

    path_mismatch = []   # target missing HERE but basename exists elsewhere
    genuine_missing = []  # basename exists NOWHERE in KB -> fetch candidate
    by_source_dir_mismatch = collections.defaultdict(list)
    by_source_dir_genuine = collections.defaultdict(list)
    total_links = 0
    files_scanned = 0
    for dirpath, _, files in os.walk(KB):
        for name in files:
            if not name.endswith(".md"):
                continue
            fp = os.path.join(dirpath, name)
            files_scanned += 1
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    text = f.read()
            except Exception:
                continue
            for m in LINK_RE.finditer(text):
                target = m.group(1)
                total_links += 1
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                t = target.lstrip()
                if t.startswith("./"):
                    t = t[2:]
                resolved = os.path.normpath(os.path.join(dirpath, t))
                if not os.path.exists(resolved):
                    b = os.path.basename(t)
                    rel = os.path.relpath(resolved, KB).replace("\\", "/")
                    lf_rel = os.path.relpath(fp, ROOT).replace("\\", "/")
                    if b in basename_to_dirs:
                        path_mismatch.append((lf_rel, rel, b))
                        by_source_dir_mismatch[dirpath].append(b)
                    else:
                        genuine_missing.append((lf_rel, rel, b))
                        by_source_dir_genuine[dirpath].append(b)
    print("files scanned:           %d" % files_scanned)
    print("intra-md links:         %d" % total_links)
    print("unique basenames in KB: %d" % n_unique_basenames)
    print("broken links (total):   %d" % (len(path_mismatch) + len(genuine_missing)))
    print("  path-mismatch:        %d  (basename exists elsewhere; fix link, not fetch)" % len(path_mismatch))
    print("  genuine missing:      %d  (basename NOWHERE; fetch candidate)" % len(genuine_missing))
    print()
    # GENUINE FETCH CANDIDATES first — this is the actionable P2-3 list
    print("=== GENUINE FETCH CANDIDATES (basename exists nowhere in KB) ===")
    if not genuine_missing:
        print("  none")
    genuine_uniq = collections.defaultdict(set)
    for d, bns in by_source_dir_genuine.items():
        for b in bns:
            genuine_uniq[os.path.relpath(d, KB).replace("\\", "/")].add(b)
    for d in sorted(genuine_uniq):
        bns = sorted(genuine_uniq[d])
        print("  %s  (%d unique)" % (d, len(bns)))
        for b in bns:
            print("      - %s" % b)
    print()
    print("=== PATH-MISMATCH (basename exists elsewhere; count only) ===")
    for d in sorted(by_source_dir_mismatch):
        bns = sorted(set(by_source_dir_mismatch[d]))
        print("  %s  (%d links, %d unique)" % (
            os.path.relpath(d, KB).replace("\\", "/"),
            len(by_source_dir_mismatch[d]), len(bns)))
    return 0

if __name__ == "__main__":
    sys.exit(main())
