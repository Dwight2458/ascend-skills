#!/bin/bash
# 官网算子性能基线采集脚本
# 用法: collect_official_baseline.sh <官方算子名> <典型shape> <dtype> <op工作目录>

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
SKILL_DIR=$(dirname "$SCRIPT_DIR")

OFFICIAL_OP_NAME=${1:-Add}
TEST_SHAPE=${2:-"[1024,1024]"}
TEST_DTYPE=${3:-"float16"}
WORKDIR=${4:-$(pwd)}
OUTPUT_DIR="$WORKDIR/output"
mkdir -p "$OUTPUT_DIR"

for cmd in python3 cmake make; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "[ERROR] required command not found: $cmd" >&2
        exit 1
    fi
done

ENV_JSON="$WORKDIR/environment.json"
if [ ! -f "$ENV_JSON" ]; then
    ENV_JSON="$(dirname "$WORKDIR")/environment.json"
fi
SOC_VERSION="unknown"
CANN_VERSION="unknown"
if [ -f "$ENV_JSON" ] && command -v python3 >/dev/null 2>&1; then
    SOC_VERSION=$(python3 - "$ENV_JSON" <<'PY' || true
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    env = json.load(f)
print(env.get("npu", {}).get("soc_version") or "unknown")
PY
)
    CANN_VERSION=$(python3 - "$ENV_JSON" <<'PY' || true
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as f:
    env = json.load(f)
print(env.get("cann", {}).get("version") or "unknown")
PY
)
fi

if [ -f "$WORKDIR/ascend_set_env.path" ]; then
    ASCEND_SET_ENV="$(cat "$WORKDIR/ascend_set_env.path")"
elif [ -f "$(dirname "$WORKDIR")/ascend_set_env.path" ]; then
    ASCEND_SET_ENV="$(cat "$(dirname "$WORKDIR")/ascend_set_env.path")"
elif [ -f /usr/local/Ascend/ascend-toolkit/set_env.sh ]; then
    ASCEND_SET_ENV=/usr/local/Ascend/ascend-toolkit/set_env.sh
else
    ASCEND_SET_ENV=""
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
if [ "$CANN_VERSION" = "unknown" ] && [ -n "${ASCEND_HOME_PATH:-}" ] && [ -f "$ASCEND_HOME_PATH/version.cfg" ]; then
    CANN_VERSION="$(grep -E 'Version=|version=' "$ASCEND_HOME_PATH/version.cfg" | head -1 | cut -d= -f2 || true)"
    [ -n "$CANN_VERSION" ] || CANN_VERSION="unknown"
fi
if ! command -v msprof >/dev/null 2>&1; then
    echo "[ERROR] required command not found after sourcing Ascend environment: msprof" >&2
    exit 1
fi

echo "[Step 1] 创建官方基线测试工程模板目录"
TEMPLATE_DIR="$SKILL_DIR/assets/official_baseline_templates/$OFFICIAL_OP_NAME"
if [ ! -d "$TEMPLATE_DIR" ]; then
    echo "[WARN] 模板目录不存在，请手动创建测试工程"
    echo "模板路径: $TEMPLATE_DIR"
    exit 1
fi

echo "[Step 2] 复制测试工程到工作目录"
TEST_DIR="$WORKDIR/${OFFICIAL_OP_NAME}_OfficialBaseline"
mkdir -p "$TEST_DIR"
cp -r "$TEMPLATE_DIR"/. "$TEST_DIR/"

echo "[Step 3] 编译官方基线测试工程"
BUILD_DIR="$TEST_DIR/build"
mkdir -p "$BUILD_DIR"
cmake -B "$BUILD_DIR" "$TEST_DIR"
make -C "$BUILD_DIR"

echo "[Step 4] 运行官方基线测试"
OP_NAME_LOWER=$(printf "%s" "$OFFICIAL_OP_NAME" | tr '[:upper:]' '[:lower:]')
EXECUTABLE="$BUILD_DIR/official_${OP_NAME_LOWER}_baseline"
if [ ! -x "$EXECUTABLE" ]; then
    echo "[ERROR] official baseline executable not found or not executable: $EXECUTABLE" >&2
    exit 1
fi
"$EXECUTABLE" "$TEST_SHAPE" "$TEST_DTYPE" "0"

echo "[Step 5] 采集官方算子性能数据"
PROF_DIR="$OUTPUT_DIR/profiling_official"
mkdir -p "$PROF_DIR"

msprof op --application="$EXECUTABLE $TEST_SHAPE $TEST_DTYPE 0" \
          --output="$PROF_DIR" \
          --aic-metrics=BasicInfo \
          --launch-count=1 --warm-up=0 --kill=on

echo "[Step 6] 提取性能数据"
OFFICIAL_PERF_JSON="$OUTPUT_DIR/official_perf.json"
REPORT_PATH="$OUTPUT_DIR/official_baseline_report.md"

python3 - "$PROF_DIR" "$OFFICIAL_PERF_JSON" "$REPORT_PATH" "$OFFICIAL_OP_NAME" "$TEST_SHAPE" "$TEST_DTYPE" "$SOC_VERSION" "$CANN_VERSION" <<'PY'
import csv
import json
import sys
from datetime import datetime
from pathlib import Path


def parse_float(value):
    if value is None:
        return None
    try:
        return float(str(value).strip().rstrip("%"))
    except ValueError:
        return None


def find_column(row, predicate):
    for key in row:
        if predicate(key.strip().lower()):
            return key
    return None


prof_root, json_path, report_path, op_name, shape, dtype, soc, cann = sys.argv[1:]
csv_files = list(Path(prof_root).rglob("OpBasicInfo.csv"))
if not csv_files:
    raise SystemExit(f"[ERROR] OpBasicInfo.csv 不存在: {prof_root}")

basic_info = max(csv_files, key=lambda p: p.stat().st_mtime)
with basic_info.open("r", encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))
if not rows:
    raise SystemExit(f"[ERROR] OpBasicInfo.csv 为空: {basic_info}")

duration_key = find_column(rows[0], lambda k: "duration" in k)
block_key = find_column(rows[0], lambda k: "block" in k and "dim" in k)
op_key = find_column(rows[0], lambda k: "op" in k and ("name" in k or "kernel" in k))
if op_key is None:
    op_key = next(iter(rows[0].keys()))

if duration_key is None:
    raise SystemExit(f"[ERROR] OpBasicInfo.csv 缺少 Task Duration 列: {basic_info}")
if block_key is None:
    raise SystemExit(f"[ERROR] OpBasicInfo.csv 缺少 Block Dim 列: {basic_info}")

selected = None
for row in rows:
    duration = parse_float(row.get(duration_key))
    block_dim = parse_float(row.get(block_key))
    if duration is not None and block_dim is not None:
        selected = (row, duration, block_dim)
        break
if selected is None:
    raise SystemExit(f"[ERROR] OpBasicInfo.csv 无可解析的 Task Duration/Block Dim: {basic_info}")

row, task_duration, block_dim = selected
kernel_name = (row.get(op_key) or "unknown").strip() or "unknown"
block_value = int(block_dim) if float(block_dim).is_integer() else block_dim
profiling_dir = str(basic_info.parent)

payload = {
    "official_op_name": op_name,
    "official_op_kernel_name": kernel_name,
    "source": "msprof op",
    "metric": "Task Duration(us)",
    "task_duration_us": task_duration,
    "block_dim": block_value,
    "test_shape": shape,
    "test_dtype": dtype,
    "profiling_dir": profiling_dir,
    "op_basic_info_csv": str(basic_info),
}
Path(json_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

report = f"""# {op_name} 官网高级 API 算子基线测试报告

## 1. 基本信息

| 字段 | 值 |
|------|-----|
| 官网算子名称 | {op_name} |
| 测试日期 | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} |
| 测试环境 | {soc}, CANN {cann} |

## 2. 测试配置

| 字段 | 值 |
|------|-----|
| 测试 shape | {shape} |
| 数据类型 | {dtype} |
| 测试方法 | msprof op --aic-metrics=BasicInfo --launch-count=1 --warm-up=0 --kill=on |

## 3. 性能结果

| 指标 | 值 | 说明 |
|------|-----|------|
| Task Duration (us) | {task_duration} | msprof op 采集的纯算子耗时 |
| Block Dim | {block_value} | 使用的核数 |
| Op Kernel Name | {kernel_name} | profiling 中记录的内核名 |

## 4. 输出文件

| 文件 | 说明 |
|------|------|
| `output/official_perf.json` | 机器可读的官网基线结果 |
| `{profiling_dir}` | msprof op 原始 profiling 数据 |
| `{basic_info}` | 本次解析的 OpBasicInfo.csv |

## 5. 备注

本报告只记录官网基线性能；与自定义算子的加速比由 op-dev Phase 6 读取自定义算子最终 `perf_report.json` 后回填到 `development_record.md`。
"""
Path(report_path).write_text(report, encoding="utf-8")

print(f"[结果] Task Duration: {task_duration} us")
print(f"[结果] Block Dim: {block_value}")
print(f"[结果] Op Name: {kernel_name}")
print(f"[结果] OpBasicInfo.csv: {basic_info}")
PY

echo "[完成] 官网基线测试完成"
echo "性能数据: $OUTPUT_DIR/official_perf.json"
echo "基线报告: $OUTPUT_DIR/official_baseline_report.md"
echo "Profiling原始数据: $PROF_DIR"
