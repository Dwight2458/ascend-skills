#!/usr/bin/env bash
# refresh.sh — diff an upstream ref against the local knowledge base.
#
# Given a GitHub ref (tag/branch/sha), fetch the whole repo tarball, extract to
# a temp staging dir, then walk it and classify every source file as:
#   NEW      — basename not present anywhere under local knowledge/ (candidate to add)
#   CHANGED  — basename present locally but content differs (candidate to update)
#   SAME     — basename present and content identical (nothing to do)
#
# Matching is by BASENAME, not full path: the local KB renamed/flattened files
# during the original download (e.g. `docs/zh/troubleshooting/使用说明.md` →
# `docs__zh__troubleshooting__使用说明.md`), so path-equality would never match.
# Basename matching is a deliberate heuristic — review the manifest by hand.
#
# Usage:
#   bash scripts/refresh.sh OWNER REPO [REF] [--token T]
#   bash scripts/refresh.sh vllm-project vllm-ascend v0.24.0
#
# Output: writes manifest to refresh-manifest.txt in the repo root, plus leaves
# the staging tree at /tmp-like temp for inspection. Re-run cleans the old stage.
set -euo pipefail

OWNER="${1:?usage: refresh.sh OWNER REPO [REF] [--token T]}"
REPO="${2:?usage: refresh.sh OWNER REPO [REF] [--token T]}"
REF="${3:-main}"
shift 3 || true
TOKEN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN="${2:?--token needs a value}"; shift 2;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done

HERE="$(cd "$(dirname "$0")" && pwd)"
# skill root = parent of scripts/ (SKILL.md / references/ / knowledge/ live there)
SKILL_ROOT="$(cd "$HERE/.." && pwd)"
KB_ROOT="$SKILL_ROOT/knowledge"

if [ ! -d "$KB_ROOT" ]; then
  echo "ERROR: knowledge/ not found at $KB_ROOT" >&2
  exit 2
fi

# Temp staging — use a fixed dir under the OS temp so re-runs clean up cleanly.
STAGE="$SKILL_ROOT/.refresh-stage"
MANIFEST="$SKILL_ROOT/refresh-manifest.txt"
rm -rf "$STAGE"; mkdir -p "$STAGE"

TARBALL="$STAGE/repo.tar.gz"
echo ">> fetching tarball $OWNER/$REPO @ $REF ..."
TOKEN_ARG=()
[ -n "$TOKEN" ] && TOKEN_ARG=(--token "$TOKEN")
python "$HERE/fetch_github.py" tarball "$OWNER" "$REPO" --ref "$REF" \
  -o "$TARBALL" "${TOKEN_ARG[@]}"

echo ">> extracting to $STAGE/src ..."
mkdir -p "$STAGE/src"
# tarball top dir is a single prefix like OWNER-REPO-sha/; strip it
tar -xzf "$TARBALL" -C "$STAGE/src" --strip-components=1

# Build a basename → local-path index for the local KB once (fast lookup).
# Only track source extensions; skip the CANN flat dirs if huge — we index all.
echo ">> indexing local knowledge/ by basename ..."
LOCAL_IDX="$STAGE/local_index.txt"
: > "$LOCAL_IDX"
while IFS= read -r -d '' f; do
  # format: basename<TAB>fullpath  (basename may repeat; first wins on lookup)
  printf '%s\t%s\n' "$(basename "$f")" "$f"
done < <(find "$KB_ROOT" -type f \( -name '*.md' -o -name '*.py' -o -name '*.rst' -o -name '*.sh' -o -name '*.json' \) -print0) \
  > "$LOCAL_IDX"

NEW=0; CHANGED=0; SAME=0; SKIPPED=0
: > "$MANIFEST"
{
  echo "# refresh manifest — $OWNER/$REPO @ $REF"
  echo "# generated against local KB: $KB_ROOT"
  echo "# $(wc -l < "$LOCAL_IDX") local files indexed by basename"
  echo
  echo "## NEW (basename not in local KB — candidates to add):"
} >> "$MANIFEST"

while IFS= read -r -d '' f; do
  bn="$(basename "$f")"
  # rel path within staging for readability
  rel="${f#$STAGE/src/}"
  # find a local match (first hit by basename)
  local_path="$(grep -P -m1 "^$bn\t" "$LOCAL_IDX" | cut -f2 || true)"
  if [ -z "$local_path" ]; then
    echo "NEW      $rel" >> "$MANIFEST"
    NEW=$((NEW+1))
    continue
  fi
  # content compare — ignore, we just diff bytes
  if cmp -s "$f" "$local_path"; then
    SAME=$((SAME+1))
  else
    echo "CHANGED  $rel  ->  ${local_path#$KB_ROOT/}" >> "$MANIFEST"
    CHANGED=$((CHANGED+1))
  fi
done < <(find "$STAGE/src" -type f \( -name '*.md' -o -name '*.py' -o -name '*.rst' -o -name '*.sh' -o -name '*.json' \) -print0)

# also count upstream files we skipped (non-source exts) for completeness
SKIPPED=$(find "$STAGE/src" -type f ! \( -name '*.md' -o -name '*.py' -o -name '*.rst' -o -name '*.sh' -o -name '*.json' \) | wc -l)

{
  echo
  echo "## summary"
  printf '# NEW=%d  CHANGED=%d  SAME=%d  SKIPPED(non-source)=%d\n' \
    "$NEW" "$CHANGED" "$SAME" "$SKIPPED"
} >> "$MANIFEST"

echo
echo ">> done. manifest: $MANIFEST"
echo "   NEW=$NEW  CHANGED=$CHANGED  SAME=$SAME  SKIPPED=$SKIPPED"
echo "   staging tree left at $STAGE/src (rm -rf it when done)"
