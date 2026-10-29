#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch GitCode repo content via the api/v5 REST API.

GitCode hosts the CANN org's open-source mirrors (cann-runtime, cann-hccl,
cann-ge, cann-oam-tools, cann-docs, cann-bench, ...). The full-names DROP the
`cann-` prefix in the API path — `cann/runtime`, `cann/hccl`, etc. The default
branch for all of these is `master` (NOT main).

This packages the two methods that work (see memory: ascend-offline-fetch-method):

  1. tree    — list a directory's contents (JSON array of entries)
  2. file    — fetch a single file (base64 content, decode to bytes)

KEY GOTCHAS sedimented here (both bit me during the real download):
  - Chinese paths (e.g. `docs/zh/troubleshooting/使用说明.md`) MUST be
    percent-encoded with urllib.parse.quote(path, safe="/") before building the
    URL, else urllib raises UnicodeEncodeError('ascii', ..., 'ordinal not in
    range(128)') when it ASCII-encodes the HTTP request line. The SAVE path
    (a UTF-8 string) is fine via the Windows wide-char FS API — only the URL
    needs quoting.
  - The token goes in the query string as ?access_token=TOKEN (GitCode uses
    query-param auth, not a header). Pass it via env or --token; NEVER write
    it to disk (see .gitignore: *.token, .env, secrets.json).

Subcommands:
  python scripts/fetch_gitcode.py tree   ORG REPO [--ref REF] [--path PATH] [--token T]
  python scripts/fetch_gitcode.py file   ORG REPO PATH [--ref REF] [-o OUT] [--token T]

Exit 0 on success, non-zero on error.
"""
import argparse, os, sys, urllib.request, urllib.error, urllib.parse, json, base64

UA = "offline-kb-fetch"
API = "https://gitcode.com/api/v5"


def _url(repo, path, ref=None, token=None):
    """Build the GitCode contents URL for a repo+path, percent-encoding the path."""
    # repo is already "org/short" e.g. "cann/runtime" — the full-name drops cann-
    enc = urllib.parse.quote(path, safe="/")
    url = "%s/repos/%s/contents/%s" % (API, repo, enc)
    params = {}
    if ref:
        params["ref"] = ref
    if token:
        params["access_token"] = token
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return url


def _req_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def cmd_tree(args):
    url = _url(args.repo, args.path, args.ref, args.token)
    try:
        data = _req_json(url)
    except urllib.error.HTTPError as e:
        print("HTTP %d: %s" % (e.code, e.read()[:200]), file=sys.stderr)
        return 1
    entries = data if isinstance(data, list) else [data]
    for e in entries:
        if isinstance(e, dict):
            print("%-6s %s" % (e.get("type", "?"), e.get("path", "")))
    print("\n[tree: %d entries]" % len(entries), file=sys.stderr)
    return 0


def cmd_file(args):
    url = _url(args.repo, args.path, args.ref, args.token)
    try:
        data = _req_json(url)
    except urllib.error.HTTPError as e:
        print("HTTP %d: %s" % (e.code, e.read()[:200]), file=sys.stderr)
        return 1
    if not isinstance(data, dict) or data.get("type") != "file":
        print("ERROR: not a file (type=%r). Use `tree` to list a directory."
              % (data.get("type") if isinstance(data, dict) else type(data).__name__),
              file=sys.stderr)
        return 1
    enc = data.get("encoding", "")
    content = data.get("content", "")
    if enc == "base64":
        try:
            raw = base64.b64decode(content)
        except Exception as e:
            print("ERROR: base64 decode failed: %s" % e, file=sys.stderr)
            return 1
    else:
        raw = content.encode("utf-8") if isinstance(content, str) else (content or b"")
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "wb") as f:
            f.write(raw)
        print("saved %s (%d bytes)" % (args.out, len(raw)))
    else:
        try:
            sys.stdout.write(raw.decode("utf-8"))
        except UnicodeDecodeError:
            sys.stdout.buffer.write(raw)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--token", default=os.environ.get("GITCODE_TOKEN"),
                    help="GitCode access token (default: $GITCODE_TOKEN). Never written to disk.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_tree = sub.add_parser("tree", help="list a directory's entries (JSON array)")
    p_tree.add_argument("repo", help='org/short, e.g. "cann/runtime" (cann- prefix dropped)')
    p_tree.add_argument("--ref", default="master", help="branch/tag (default master — NOT main)")
    p_tree.add_argument("--path", default="", help="dir path within repo (default: root)")
    p_tree.set_defaults(func=cmd_tree)

    p_file = sub.add_parser("file", help="fetch a single file (base64 content)")
    p_file.add_argument("repo", help='org/short, e.g. "cann/docs"')
    p_file.add_argument("path", help="file path within repo; Chinese chars OK, auto-encoded")
    p_file.add_argument("--ref", default="master", help="branch/tag (default master)")
    p_file.add_argument("-o", "--out", help="write to path (default: stdout)")
    p_file.set_defaults(func=cmd_file)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
