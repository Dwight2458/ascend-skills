#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch GitHub repo content in a restricted network.

In this environment WebFetch / git clone / raw.githubusercontent all fail, but
the GitHub REST API is reachable. This module packages the three methods that
work, learned the hard way (see memory: ascend-offline-fetch-method):

  1. tarball  — whole repo as .tar.gz in ONE request (best for bulk download)
  2. tree     — recursive file listing of a ref (discover paths before fetching)
  3. file     — single file via contents raw API (HTTP 200 returns raw bytes)

Subcommands:
  python scripts/fetch_github.py tree   OWNER REPO [--ref REF] [--token T]
  python scripts/fetch_github.py file   OWNER REPO PATH [--ref REF] [-o OUT] [--token T]
  python scripts/fetch_github.py tarball OWNER REPO [--ref REF] -o out.tar.gz [--token T]

Auth:
  GitHub unauthenticated rate limit is ~60 req/hr. For bulk work set GITHUB_TOKEN
  (a fine-grained PAT with public-read) or pass --token. Token is NEVER written
  to disk — read from env or flag, used in-process only.

Exit 0 on success, non-zero on error.
"""
import argparse, os, sys, urllib.request, urllib.error, json, tarfile, io

UA = "offline-kb-fetch"


def _req(url, token=None, raw=False):
    """Open a URL. raw=True returns bytes; else returns parsed JSON or text."""
    hdr = {"User-Agent": UA}
    if token:
        hdr["Authorization"] = "token %s" % token
    if raw:
        # contents raw API: ask for the raw media type so we get bytes not JSON
        hdr["Accept"] = "application/vnd.github.v3.raw"
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    if raw:
        return data
    # JSON or text — try JSON, fall back to text
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return data.decode("utf-8", "replace")


def cmd_tree(args):
    url = "https://api.github.com/repos/%s/%s/git/trees/%s?recursive=1" % (
        args.owner, args.repo, args.ref)
    try:
        data = _req(url, args.token)
    except urllib.error.HTTPError as e:
        print("HTTP %d: %s" % (e.code, e.read()[:200]), file=sys.stderr)
        return 1
    tree = data.get("tree", []) if isinstance(data, dict) else []
    truncated = data.get("truncated", False) if isinstance(data, dict) else False
    blobs = [t for t in tree if t.get("type") == "blob"]
    for t in blobs:
        print(t["path"])
    print("\n[tree: %d files%s]" % (len(blobs), ", TRUNCATED" if truncated else ""),
          file=sys.stderr)
    return 0


def cmd_file(args):
    url = "https://api.github.com/repos/%s/%s/contents/%s?ref=%s" % (
        args.owner, args.repo, args.path, args.ref)
    try:
        data = _req(url, args.token, raw=True)
    except urllib.error.HTTPError as e:
        print("HTTP %d: %s" % (e.code, e.read()[:200]), file=sys.stderr)
        return 1
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "wb") as f:
            f.write(data)
        print("saved %s (%d bytes)" % (args.out, len(data)))
    else:
        try:
            sys.stdout.write(data.decode("utf-8"))
        except UnicodeDecodeError:
            sys.stdout.buffer.write(data)
    return 0


def cmd_tarball(args):
    url = "https://api.github.com/repos/%s/%s/tarball/%s" % (
        args.owner, args.repo, args.ref)
    try:
        data = _req(url, args.token, raw=True)
    except urllib.error.HTTPError as e:
        print("HTTP %d: %s" % (e.code, e.read()[:200]), file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(data)
    # sanity: confirm it's a real gzip tarball, not an HTML error page
    if not data[:2] == b"\x1f\x8b":
        print("WARNING: output doesn't start with gzip magic — may be an error "
              "page, not a tarball. Check %s" % args.out, file=sys.stderr)
        return 2
    n = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        n = len(tf.getnames())
    print("saved %s (%d bytes, %d entries)" % (args.out, len(data), n))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN"),
                    help="GitHub PAT (default: $GITHUB_TOKEN). Never written to disk.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_tree = sub.add_parser("tree", help="list all file paths in a ref (recursive)")
    p_tree.add_argument("owner")
    p_tree.add_argument("repo")
    p_tree.add_argument("--ref", default="main", help="branch/tag/sha (default main)")
    p_tree.set_defaults(func=cmd_tree)

    p_file = sub.add_parser("file", help="fetch a single file's raw content")
    p_file.add_argument("owner")
    p_file.add_argument("repo")
    p_file.add_argument("path", help="path within repo, e.g. docs/index.md")
    p_file.add_argument("--ref", default="main")
    p_file.add_argument("-o", "--out", help="write to path (default: stdout)")
    p_file.set_defaults(func=cmd_file)

    p_tb = sub.add_parser("tarball", help="download whole repo as .tar.gz")
    p_tb.add_argument("owner")
    p_tb.add_argument("repo")
    p_tb.add_argument("--ref", default="main")
    p_tb.add_argument("-o", "--out", required=True, help="output .tar.gz path")
    p_tb.set_defaults(func=cmd_tarball)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
