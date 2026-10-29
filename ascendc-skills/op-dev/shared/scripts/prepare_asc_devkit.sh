#!/usr/bin/env bash
set -u

MODE="plain"
if [ "${1:-}" = "--exports" ]; then
  MODE="exports"
fi

ASC_DEVKIT_URL="${ASC_DEVKIT_URL:-https://gitcode.com/cann/asc-devkit.git}"
CACHE_ROOT="${ASC_DEVKIT_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/ascend-ops}"
DEFAULT_DIR="$CACHE_ROOT/asc-devkit"
TARGET_DIR="${ASC_DEVKIT_DIR:-$DEFAULT_DIR}"
STATUS="fallback"
ASC_DEVKIT_PATH=""
API_DOC_PATH=""
WARN_MSG=""

add_candidate() {
  local path="$1"
  [ -n "$path" ] || return 0
  [ -d "$path" ] || return 0
  if [ -d "$path/docs/api/context" ] || [ -d "$path/docs/api" ] || [ -d "$path/.git" ]; then
    ASC_DEVKIT_PATH="$(cd "$path" && pwd)"
    return 1
  fi
  return 0
}

try_existing() {
  if [ -n "${ASC_DEVKIT_DIR:-}" ]; then
    add_candidate "$ASC_DEVKIT_DIR" || return 0
  fi
  add_candidate "$PWD/asc-devkit" || return 0
  add_candidate "$DEFAULT_DIR" || return 0
  return 0
}

update_existing() {
  local path="$1"
  if [ -d "$path/.git" ] && command -v git >/dev/null 2>&1; then
    git -C "$path" pull --ff-only --quiet >/dev/null 2>&1 || \
      WARN_MSG="git pull failed; using existing asc-devkit"
  fi
}

clone_if_possible() {
  command -v git >/dev/null 2>&1 || {
    WARN_MSG="git not found; keep existing local CANN docs/headers/examples flow"
    return 0
  }

  git ls-remote "$ASC_DEVKIT_URL" HEAD >/dev/null 2>&1 || {
    WARN_MSG="asc-devkit remote unavailable; keep existing local CANN docs/headers/examples flow"
    return 0
  }

  mkdir -p "$(dirname "$TARGET_DIR")" || {
    WARN_MSG="cannot create asc-devkit parent directory; keep existing local CANN docs/headers/examples flow"
    return 0
  }

  git clone --quiet "$ASC_DEVKIT_URL" "$TARGET_DIR" >/dev/null 2>&1 || {
    WARN_MSG="git clone failed; keep existing local CANN docs/headers/examples flow"
    return 0
  }

  if [ -n "${ASC_DEVKIT_REF:-}" ]; then
    git -C "$TARGET_DIR" checkout --quiet "$ASC_DEVKIT_REF" >/dev/null 2>&1 || \
      WARN_MSG="ASC_DEVKIT_REF checkout failed; using cloned default branch"
  fi

  ASC_DEVKIT_PATH="$(cd "$TARGET_DIR" && pwd)"
}

emit_exports() {
  printf 'export ASC_DEVKIT_STATUS=%q\n' "$STATUS"
  if [ -n "$ASC_DEVKIT_PATH" ]; then
    printf 'export ASC_DEVKIT_DIR=%q\n' "$ASC_DEVKIT_PATH"
    printf 'export API_DOC_DIR=%q\n' "$API_DOC_PATH"
    printf 'export EXAMPLE_DIR=%q\n' "$ASC_DEVKIT_PATH/examples"
    printf 'export IMPL_DIR=%q\n' "$ASC_DEVKIT_PATH/impl"
  fi
  if [ -n "$WARN_MSG" ]; then
    printf 'export ASC_DEVKIT_WARN=%q\n' "$WARN_MSG"
  fi
}

emit_plain() {
  printf 'STATUS=%s\n' "$STATUS"
  if [ -n "$ASC_DEVKIT_PATH" ]; then
    printf 'ASC_DEVKIT_DIR=%s\n' "$ASC_DEVKIT_PATH"
    printf 'API_DOC_DIR=%s\n' "$API_DOC_PATH"
    printf 'EXAMPLE_DIR=%s\n' "$ASC_DEVKIT_PATH/examples"
    printf 'IMPL_DIR=%s\n' "$ASC_DEVKIT_PATH/impl"
  fi
  if [ -n "$WARN_MSG" ]; then
    printf 'WARN=%s\n' "$WARN_MSG"
  fi
}

try_existing

if [ -n "$ASC_DEVKIT_PATH" ]; then
  update_existing "$ASC_DEVKIT_PATH"
else
  clone_if_possible
fi

if [ -n "$ASC_DEVKIT_PATH" ] && [ -d "$ASC_DEVKIT_PATH/docs/api/context" ]; then
  API_DOC_PATH="$ASC_DEVKIT_PATH/docs/api/context"
  STATUS="ready"
elif [ -n "$ASC_DEVKIT_PATH" ] && [ -d "$ASC_DEVKIT_PATH/docs/api" ]; then
  API_DOC_PATH="$ASC_DEVKIT_PATH/docs/api"
  STATUS="ready"
else
  STATUS="fallback"
fi

if [ "$MODE" = "exports" ]; then
  emit_exports
else
  emit_plain
fi
