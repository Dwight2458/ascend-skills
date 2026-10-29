#!/bin/bash

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
BUILD_DIR="$SCRIPT_DIR/build"
TEST_SHAPE=${1:-"[1024,1024]"}
TEST_DTYPE=${2:-"float16"}
DEVICE_ID=${3:-"0"}

ASCEND_SET_ENV=""
for candidate in \
    "$SCRIPT_DIR/../ascend_set_env.path" \
    "$SCRIPT_DIR/../../ascend_set_env.path"; do
    if [ -f "$candidate" ]; then
        ASCEND_SET_ENV="$(cat "$candidate")"
        break
    fi
done
if [ -z "$ASCEND_SET_ENV" ] && [ -f /usr/local/Ascend/ascend-toolkit/set_env.sh ]; then
    ASCEND_SET_ENV=/usr/local/Ascend/ascend-toolkit/set_env.sh
elif [ -z "$ASCEND_SET_ENV" ] && [ -f "$HOME/Ascend/ascend-toolkit/set_env.sh" ]; then
    ASCEND_SET_ENV="$HOME/Ascend/ascend-toolkit/set_env.sh"
fi
if [ -n "$ASCEND_SET_ENV" ]; then
    if [ ! -f "$ASCEND_SET_ENV" ]; then
        echo "[ERROR] ascend set_env.sh not found: $ASCEND_SET_ENV" >&2
        exit 1
    fi
    set +u
    source "$ASCEND_SET_ENV"
    set -u
fi
export LD_LIBRARY_PATH=/usr/local/Ascend/driver/lib64/driver:${LD_LIBRARY_PATH:-}

mkdir -p "$BUILD_DIR"

echo "[编译官方基线测试工程]"
command -v cmake >/dev/null 2>&1 || { echo "[ERROR] cmake not found" >&2; exit 1; }
command -v make >/dev/null 2>&1 || { echo "[ERROR] make not found" >&2; exit 1; }
cmake -B "$BUILD_DIR" "$SCRIPT_DIR"
make -C "$BUILD_DIR"

echo "[运行官方基线测试]"
if [ ! -x "$BUILD_DIR/official_add_baseline" ]; then
    echo "[ERROR] executable not found: $BUILD_DIR/official_add_baseline" >&2
    exit 1
fi
"$BUILD_DIR/official_add_baseline" "$TEST_SHAPE" "$TEST_DTYPE" "$DEVICE_ID"

echo "[完成]"
