#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Recursively walk a GitCode repo's contents tree and emit every .md file
path (basename -> full upstream path). Uses the contents API (dir listing)
since GitCode's recursive git-trees endpoint is unreliable (truncates blobs).

Usage:
  GITCODE_TOKEN=... python walk_repo_tree.py <repo> [--ref master] [--path root]
Writes JSON {basename: [fullpath,...], files:[fullpath,...]} to stdout.
"""
import os, sys, json, time, urllib.parse, urllib.request, base64, ssl

API = "https://gitcode.com/api/v5"
CTX = ssl.create_default_context()


def token():
    return os.environ.get("GITCODE_TOKEN", "")


# GitCode DOES rate-limit (429) without standard X-RateLimit headers, and the
# limit is stricter for recursive dir walks. We pace requests with a small
# inter-request delay and back off hard on 429.
_last_call = [0.0]
def get(url, retries=6):
    for i in range(retries):
        # pace: at least 0.4s between calls
        dt = time.time() - _last_call[0]
        if dt < 0.4:
            time.sleep(0.4 - dt)
        _last_call[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kb-fetch"})
            with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                # back off: 5, 10, 20, 40, 80s
                wait = 5 * (2 ** i)
                sys.stderr.write(f"429 rate-limited; sleeping {wait}s (try {i+1})\n")
                time.sleep(wait)
                continue
            if e.code == 404:
                return None
            raise
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(1.5 * (i + 1))
    return None


def list_dir(repo, path, ref):
    q = urllib.parse.urlencode({"ref": ref, "access_token": token()})
    url = f"{API}/repos/{repo}/contents/{urllib.parse.quote(path, safe='/')}?{q}"
    data = get(url)
    if data is None:
        return []
    arr = data if isinstance(data, list) else data.get("data", [])
    return arr if isinstance(arr, list) else []


def walk(repo, ref="master", path=""):
    """Yield every file entry recursively."""
    entries = list_dir(repo, path or ".", ref)
    for e in entries:
        t = e.get("type")
        p = e.get("path") or (path + "/" + e.get("name", ""))
        if t == "file":
            yield p, e.get("name", "")
        elif t == "dir":
            yield from walk(repo, ref, p)


def main():
    args = sys.argv[1:]
    repo = args[0]
    ref = "master"
    root = ""
    i = 1
    while i < len(args):
        if args[i] == "--ref":
            ref = args[i + 1]; i += 2
        elif args[i] == "--path":
            root = args[i + 1]; i += 2
        else:
            i += 1
    base = {}  # basename -> [paths]
    files = []
    for path, name in walk(repo, ref, root):
        files.append(path)
        if name.endswith(".md"):
            base.setdefault(name, []).append(path)
    json.dump({"repo": repo, "ref": ref, "files": files,
               "basename": base, "n_files": len(files),
               "n_md": len(base)}, sys.stdout, ensure_ascii=False)
    print(file=sys.stdout)  # trailing newline


if __name__ == "__main__":
    main()
