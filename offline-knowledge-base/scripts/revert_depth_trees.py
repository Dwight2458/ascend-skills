#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Revert SDK API-reference depth trees from 11-cann-tools (filter-by-scenario).

After fetching genuine-missing docs via shallow clone, the KB had +1753
untracked files, but genuine-missing diverged (949 -> 3068 -> 5290) because
the SDK doc repos (cann-asc-devkit SIMD/SIMT API, cann-ge dflow/llm_datadist
API) cross-reference each other deeply. Per the user decision
"按场景相关性筛选", only docs serving 故障诊断/性能优化/性能测评 are kept;
pure SDK signature depth trees are reverted (deleted from disk).

This script ONLY touches UNTRACKED files (git status `??`). The 592 committed
scenario-core files are never touched even if a glob matches -- the
untracked guard makes it safe.

Classification per repo (fnmatch on the flat filename, the part after
11-cann-tools/<repo>/):
  - match a revert_glob and no keep_glob  -> DELETE
  - match a keep_glob                     -> KEEP
  - neither (default-KEEP, conservative)  -> AMBIGUOUS (printed for review)

Token: none needed (pure local file ops + git porcelain). Idempotent:
re-running --apply is a no-op (already-deleted files vanish from the
untracked set).

Usage:
  python scripts/revert_depth_trees.py --dry-run    # review counts
  python scripts/revert_depth_trees.py --apply       # delete
  python scripts/revert_depth_trees.py --dry-run     # confirm 0 to revert
"""
import os, sys, json, subprocess, fnmatch, argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB = "knowledge"
CANN = os.path.join(KB, "11-cann-tools")

# Each repo -> (revert_globs, keep_globs). fnmatch on the flat filename.
# Full-revert repos use revert_globs=["*"] with default-KEEP still in effect,
# but the untracked guard means only untracked files matching "*" (i.e. all
# untracked) get deleted -- committed files are never touched.
RULES = {
    "cann-asc-devkit": (["*"], []),
    "cann-cann-learning-hub": (["*"], []),
    "torch-npu": (["*"], []),
    "cann-ge": (
        [
            "*__user_guides__dflow__*",
            "*__user_guides__llm_datadist__llm_datadist_api__*",
            "*__api__graph_engine_api__*",
            "*__design__modules__*",
            "*__design__*",
            "*__build__*",
            "*__contributions__*",
            "*__contribution__*",
            "CONTRIBUTING*.md",
            "SECURITY*.md",
            "README*.md",
            "CHANGELOG*.md",
        ],
        [
            "*__user_guides__env_vars__*",
            "*__user_guides__llm_datadist__llm_datadist_dev__*",
            "*__user_guides__atc_tools__*",
            "*__user_guides__dump__*",
            "*__user_guides__offline_compile*",
            "*__user_guides__understanding_ge_format*",
            "*__quick_install*",
        ],
    ),
    "cann-runtime": (
        [
            "*__api_ref__01_*",
            "*__api_ref__02_*",
            "*__api_ref__04_*",
            "*__api_ref__05_*",
            "*__api_ref__06_*",
            "*__api_ref__07_*",
            "*__api_ref__11-*",            # 11-01..11-11 (hyphen), NOT 11_ aggregate
            "*__api_ref__15_*",
            "*__api_ref__24_*",
            "*__api_ref__25-02_*",
            "*__api_ref__25-03_*",
            "*__api_ref__25-04_*",
            "*__api_ref__25-05_*",
            "*__guidelines__*",
            "CONTRIBUTING*.md",
            "SECURITY*.md",
            "README*.md",
        ],
        [
            "*__FAQ__*",
            "*__api_ref__25-01_*",
            "*__api_ref__13_*",
            "*__api_ref__18_*",
            "*__api_ref__19_*",
            "*__api_ref__22_*",
            "*__api_ref__23_*",
            "*__api_ref__11_memory_management.md",
        ],
    ),
    "cann-hccl": (
        [
            "*__api_ref__comm_op_interface__*",
            "*__api_ref__hccl_header_and_lib*",
            "*__build__*",
            "*__rfcs__*",
            "*__user_guide__references.md",
            "*__user_guide__api_comm_impl*",
            "*__user_guide__env_prep*",
            "*__user_guide__cluster_info_config*",
            "*__user_guide__api_ref.md",
            "CONTRIBUTING*.md",
            "SECURITY*.md",
            "README*.md",
        ],
        [
            "*__user_guide__hccl_env__*",
            "*__user_guide__fault_diagnosis__*",
            "*__user_guide__perf_analysis__*",
            "*__user_guide__recommended_config*",
            "*__user_guide__quick_start*",
            "*__user_guide__concepts*",
            "*__user_guide__framework_integration*",
            "*__user_guide__constraints*",
            "*__user_guide__hccl_intro*",
            "*__architecture*",
        ],
    ),
    "cann-amct": (
        [
            "*__api__*",
            "*__build*",
            "*__quick_install*",
            "CONTRIBUTING*.md",
            "SECURITY*.md",
            "README*.md",
            "CHANGELOG*.md",
        ],
        [
            "*__context__*",
            "*examples__*",
            "*AMCT_Pytorch_LLM*",
            "*compression_concepts*",
            "*algorithm_brief*",
        ],
    ),
    "cann-ops-test-kit": (["*"], []),       # scenario content already committed
    "cann-cann-recipes-infer": ([], ["*"]),  # all 5 design docs serve perf opt
}
# Repos with NO depth-tree waste -- keep everything untracked.
ALLKEEP = {
    "cann-docs", "cann-oam-tools", "cann-cann-bench",
    "cann-ascend-transformer-boost",
    "msprof", "msprobe", "mstt", "msmonitor",
}


def untracked_under(path):
    """Return the set of untracked file paths (POSIX rel-from-ROOT) under `path`.

    Uses `git status --porcelain -z` (NUL-delimited, no octal escaping) so
    real Unicode filenames (e.g. aclInit初始化失败常见原因排查.md) survive
    intact for fnmatch. Returns paths relative to ROOT with forward slashes.
    """
    rel = os.path.relpath(path, ROOT).replace("\\", "/")
    r = subprocess.run(
        ["git", "status", "--porcelain", "-z", "--", rel],
        cwd=ROOT, capture_output=True, encoding="utf-8",
    )
    out = set()
    for entry in r.stdout.split("\0"):
        if not entry:
            continue
        if entry.startswith("?? "):
            p = entry[3:].strip().replace("\\", "/")
            out.add(p)
    return out


def classify(repo, flat_name):
    """Return 'revert' | 'keep' | 'ambiguous' for one flat filename."""
    if repo in ALLKEEP:
        return "keep"
    if repo not in RULES:
        return "keep"  # unknown repo -> conservative keep
    revert_globs, keep_globs = RULES[repo]
    is_revert = any(fnmatch.fnmatch(flat_name, g) for g in revert_globs)
    is_keep = any(fnmatch.fnmatch(flat_name, g) for g in keep_globs)
    if is_revert and not is_keep:
        return "revert"
    if is_keep:
        return "keep"
    return "ambiguous"  # default-KEEP, conservative


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="print counts + ambiguous list, delete nothing")
    ap.add_argument("--apply", action="store_true",
                    help="actually os.remove() revert-classified files")
    args = ap.parse_args()
    if not (args.dry_run or args.apply):
        args.dry_run = True  # default to dry-run for safety
    if args.dry_run and args.apply:
        sys.stderr.write("error: --dry-run and --apply are mutually exclusive\n")
        return 2

    report = {}
    ambiguous_all = []
    total_revert = total_keep = total_ambig = 0
    deleted = 0

    # Only process repo dirs that exist on disk.
    repos = sorted(d for d in os.listdir(CANN)
                   if os.path.isdir(os.path.join(CANN, d)))
    print(f"{'repo':<28}{'untracked':>10}{'revert':>8}{'keep':>7}{'ambig':>7}")
    print("-" * 62)
    for repo in repos:
        rdir = os.path.join(CANN, repo)
        # untracked set (relative-to-ROOT POSIX paths) for THIS repo dir
        ut_paths = untracked_under(rdir)
        # map flat-name -> absolute path for files in this repo dir
        flat_to_abs = {}
        for n in os.listdir(rdir):
            if n.endswith(".md"):
                flat_to_abs[n] = os.path.join(rdir, n)

        r = k = a = 0
        for n in sorted(flat_to_abs):
            # only classify untracked files; committed files are invisible here
            rel = os.path.relpath(flat_to_abs[n], ROOT).replace("\\", "/")
            if rel not in ut_paths:
                continue  # committed (tracked) -- never touch
            verdict = classify(repo, n)
            if verdict == "revert":
                r += 1
                if args.apply:
                    try:
                        os.remove(flat_to_abs[n])
                        deleted += 1
                    except OSError as e:
                        sys.stderr.write(f"  REMOVE FAIL {rel}: {e}\n")
            elif verdict == "keep":
                k += 1
            else:
                a += 1
                ambiguous_all.append(f"{repo}/{n}")
        total_revert += r
        total_keep += k
        total_ambig += a
        report[repo] = {"untracked": r + k + a, "revert": r, "keep": k, "ambig": a}
        print(f"{repo:<28}{r+k+a:>10}{r:>8}{k:>7}{a:>7}")
    print("-" * 62)
    print(f"{'TOTAL':<28}{'':>10}{total_revert:>8}{total_keep:>7}{total_ambig:>7}")
    if args.apply:
        print(f"(deleted {deleted} files)")

    if ambiguous_all:
        print(f"\n--- AMBIGUOUS-kept ({len(ambiguous_all)}) ---")
        for f in ambiguous_all:
            print(f"  {f}")
        print("(default-KEEP per conservative policy; review and tighten globs if needed)")

    report["_TOTAL"] = {"revert": total_revert, "keep": total_keep,
                        "ambig": total_ambig, "deleted": deleted if args.apply else 0}
    print(json.dumps(report, ensure_ascii=False, indent=0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
