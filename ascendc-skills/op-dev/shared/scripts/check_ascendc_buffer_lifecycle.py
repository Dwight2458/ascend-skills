#!/usr/bin/env python3
"""Lightweight AscendC TBuf/TQue lifecycle scanner.

This is a conservative text scanner. It catches hard omissions such as
`workBuf.Get<T>()` without any `InitBuffer(workBuf, ...)` in the scanned files.
It does not prove full control-flow safety; conditional initialization still
requires manual review in codegen_review.md.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


DECL_TBUF = re.compile(r"\b(?:AscendC::)?TBuf\s*<[^;]+>\s+([A-Za-z_][A-Za-z0-9_]*)\s*;")
DECL_TQUE = re.compile(r"\b(?:AscendC::)?TQue\s*<[^;]+>\s+([A-Za-z_][A-Za-z0-9_]*)\s*;")
GET_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*Get\s*<")
ALLOC_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*AllocTensor\s*<")
INIT_RE = re.compile(r"\bInitBuffer\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*,")


def iter_files(paths: list[Path]) -> list[Path]:
    out: list[Path] = []
    for path in paths:
        if path.is_file():
            out.append(path)
        elif path.is_dir():
            for child in path.rglob("*"):
                if child.suffix in {".h", ".hpp", ".hh", ".cpp", ".cc", ".cxx"}:
                    out.append(child)
    return sorted(set(out))


def scan(files: list[Path]) -> int:
    declared_tbuf: dict[str, list[str]] = {}
    declared_tque: dict[str, list[str]] = {}
    init: dict[str, list[str]] = {}
    get_use: dict[str, list[str]] = {}
    alloc_use: dict[str, list[str]] = {}

    for file in files:
        try:
            lines = file.read_text(errors="ignore").splitlines()
        except OSError as exc:
            print(f"WARN cannot read {file}: {exc}", file=sys.stderr)
            continue
        for idx, line in enumerate(lines, 1):
            loc = f"{file}:{idx}"
            for match in DECL_TBUF.finditer(line):
                declared_tbuf.setdefault(match.group(1), []).append(loc)
            for match in DECL_TQUE.finditer(line):
                declared_tque.setdefault(match.group(1), []).append(loc)
            for match in INIT_RE.finditer(line):
                init.setdefault(match.group(1), []).append(loc)
            for match in GET_RE.finditer(line):
                get_use.setdefault(match.group(1), []).append(loc)
            for match in ALLOC_RE.finditer(line):
                alloc_use.setdefault(match.group(1), []).append(loc)

    failures = 0

    for name, uses in sorted(get_use.items()):
        if name in declared_tbuf and name not in init:
            failures += 1
            print(f"FAIL TBuf {name}: Get<T>() used but no InitBuffer({name}, ...) found")
            print(f"  declared: {', '.join(declared_tbuf[name])}")
            print(f"  used:     {', '.join(uses)}")

    for name, uses in sorted(alloc_use.items()):
        if name in declared_tque and name not in init:
            failures += 1
            print(f"FAIL TQue {name}: AllocTensor<T>() used but no InitBuffer({name}, ...) found")
            print(f"  declared: {', '.join(declared_tque[name])}")
            print(f"  used:     {', '.join(uses)}")

    for name in sorted((set(get_use) & set(declared_tbuf)) | (set(alloc_use) & set(declared_tque))):
        if name in init:
            kind = "TBuf" if name in declared_tbuf else "TQue"
            print(f"PASS {kind} {name}: InitBuffer found at {', '.join(init[name])}")

    if failures:
        print(f"SUMMARY FAIL: {failures} buffer lifecycle issue(s)")
        return 1

    print("SUMMARY PASS: no missing InitBuffer for declared TBuf/TQue usages")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check AscendC TBuf/TQue InitBuffer lifecycle.")
    parser.add_argument("paths", nargs="+", type=Path, help="Files or directories to scan")
    args = parser.parse_args()
    files = iter_files(args.paths)
    if not files:
        print("WARN no C/C++ files found")
        return 0
    return scan(files)


if __name__ == "__main__":
    raise SystemExit(main())
