#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rewrite relative intra-directory links in CANN error-code index files to
use the flat `__`-prefixed filenames actually on disk.

Why: the remote tree stored ACL-Errors.md alongside EH0001-...md, so the index
links were bare `EH0001-Invalid_Argument.md`. Under this KB's flat naming the
files are saved as `docs__zh__error_code_ref__ACL-Errors__EH0001-...md` (the
directory prefix becomes part of the filename). So the index's bare relative
links don't resolve. This script rewrites each `](sibling.md)` in an error-code
index file to `](<dirprefix>__sibling.md)` where <dirprefix> is the index
file's own flat path up to and including the subdirectory name.

Only touches index pages under docs__zh__error_code_ref__ that end in
`-Errors.md` (ACL-Errors.md, DUMP-Errors.md, FE-Errors.md, RTS-Errors.md,
TEFusion-Errors.md, Profiling-Errors.md). Idempotent: re-running on already-
fixed files is a no-op because the target already starts with the prefix.

Exit 0; prints a per-file report.
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "knowledge", "11-cann-tools", "cann-runtime")
# A markdown link to a .md target: ](  path.md  optional #anchor  )
# Single capture group = "path.md" or "path.md#anchor". The literal `\(` after
# `\]` is essential — without it group(1) swallows the link's opening `(` and
# the rewrite wedges a stray `(` into the URL (the prior bug).
LINK_RE = re.compile(r'\]\(([^)]+\.md(?:#[^)]*)?)\)')


def main():
    fixes = 0
    files_touched = 0
    for name in os.listdir(RUNTIME):
        # only the error-code index pages, flat-named, ending in `-Errors.md`
        # (hyphen, not underscore — this skips code files like
        # EE4001-Model_Binding_Errors.md which end in `_Errors.md`).
        if not name.startswith("docs__zh__error_code_ref__"):
            continue
        if not name.endswith("-Errors.md"):
            continue
        fp = os.path.join(RUNTIME, name)
        if not os.path.isfile(fp):
            continue
        # dir prefix shared by this index's sibling files. For
        # docs__zh__error_code_ref__ACL-Errors__ACL-Errors.md the prefix is
        # docs__zh__error_code_ref__ACL-Errors__  (everything up to and
        # including the subdirectory segment, plus the flat separator).
        parts = name.split("__")
        # parts: [docs, zh, error_code_ref, ACL-Errors, ACL-Errors.md]
        dir_prefix = "__".join(parts[:-1]) + "__"
        try:
            text = open(fp, "r", encoding="utf-8").read()
        except Exception as e:
            print("SKIP (read err %s): %s" % (e, name))
            continue
        file_fixes = 0

        def repl(m):
            nonlocal file_fixes
            full = m.group(1)   # "EH0001-Invalid_Argument.md" or "EH0001.md#sec"
            if full.startswith(("http://", "https://", "mailto:")):
                return m.group(0)
            path, sep, anchor = full.partition("#")
            # already flat-prefixed or a real subpath? leave untouched
            if "/" in path or path.startswith(dir_prefix):
                return m.group(0)
            # bare sibling link -> prepend dir prefix; preserve any #anchor
            file_fixes += 1
            return "](" + dir_prefix + path + (sep + anchor if sep else "") + ")"

        new_text = LINK_RE.sub(repl, text)
        if file_fixes:
            open(fp, "w", encoding="utf-8", newline="").write(new_text)
            files_touched += 1
            fixes += file_fixes
            print("fixed %2d links in %s" % (file_fixes, name))
    print("\n[%d files touched, %d links rewritten]" % (files_touched, fixes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
