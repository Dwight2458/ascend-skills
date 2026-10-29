#!/usr/bin/env python3
"""Build perf_report.json from msprof op profiling CSV files."""

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional


REQUIRED_SHAPE_CLASSES = [
    "tiny/small",
    "medium",
    "large",
    "xlarge_or_largest",
    "non_aligned_or_tail",
]


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def report_path(path: Path):
    """Use cwd-relative paths in reports when possible."""
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def parse_float(value):
    if value is None:
        return None
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", str(value))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def read_csv_rows(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def unique_in_order(values):
    result = []
    seen = set()
    for value in values:
        key = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def find_latest_basic_info(case_dir: Path) -> Optional[Path]:
    candidates = []
    if case_dir.is_file() and case_dir.name == "OpBasicInfo.csv":
        candidates.append(case_dir)
    elif case_dir.is_dir():
        candidates.extend(case_dir.glob("**/OpBasicInfo.csv"))

    existing = []
    for path in candidates:
        try:
            existing.append((path.stat().st_mtime, str(path), path))
        except OSError:
            continue
    if not existing:
        return None
    existing.sort()
    return existing[-1][2]


def find_column(row, *needles):
    for key in row:
        lower = key.strip().lower()
        if all(needle in lower for needle in needles):
            return key
    return None


def column_tokens(key):
    return re.findall(r"[a-z0-9]+", key.strip().lower())


def find_task_duration_column(row):
    for key in row:
        tokens = column_tokens(key)
        if "task" in tokens and "duration" in tokens:
            return key
    return None


def parse_basic_info(path: Path):
    rows = read_csv_rows(path)
    if not rows:
        raise ValueError(f"OpBasicInfo.csv 为空: {path}")

    duration_key = find_task_duration_column(rows[0])
    if duration_key is None:
        raise ValueError(f"OpBasicInfo.csv 缺少 Task Duration(us) 列: {path}")
    block_key = find_column(rows[0], "block", "dim")
    op_type_key = find_column(rows[0], "op", "type")

    duration_values = []
    block_values = []
    op_types = []

    for row in rows:
        duration = parse_float(row.get(duration_key))
        if duration is not None:
            duration_values.append(duration)

        if block_key is not None:
            block = parse_float(row.get(block_key))
            if block is not None:
                block_values.append(block)

        if op_type_key is not None and row.get(op_type_key):
            op_types.append(str(row[op_type_key]).strip())

    if not duration_values:
        raise ValueError(f"OpBasicInfo.csv 缺少可解析的 Task Duration 列: {path}")

    block_dim = None
    if block_values:
        first = block_values[0]
        block_dim = int(first) if float(first).is_integer() else first

    return {
        "task_duration_us": sum(duration_values) / len(duration_values),
        "task_duration_samples_us": duration_values,
        "block_dim": block_dim,
        "op_type": op_types[0] if op_types else "",
    }


def case_shape(case):
    if "shape" in case:
        return case["shape"]
    if "input_shapes" in case:
        return case["input_shapes"]
    if "output_shapes" in case:
        return case["output_shapes"]
    return None


def case_dtype(case):
    if "dtype" in case:
        return case["dtype"]
    if "input_dtypes" in case:
        return case["input_dtypes"]
    if "output_dtypes" in case:
        return case["output_dtypes"]
    return None


def dtype_compute_path(perf_case, case):
    for source in (perf_case, case):
        value = source.get("dtype_compute_path")
        if value:
            return value
    dtype = case_dtype(case)
    if isinstance(dtype, dict):
        return list(dtype.values())
    return dtype


def normalize_not_applicable(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def coverage_shape_class(value):
    """Normalize common aliases to the required coverage buckets."""
    if value is None:
        return None
    normalized = str(value).strip().lower().replace("-", "_")
    normalized = re.sub(r"\s+", "_", normalized)
    alias_map = {
        "tiny": "tiny/small",
        "small": "tiny/small",
        "tiny_small": "tiny/small",
        "tiny/small": "tiny/small",
        "medium": "medium",
        "large": "large",
        "xlarge": "xlarge_or_largest",
        "xl": "xlarge_or_largest",
        "largest": "xlarge_or_largest",
        "max": "xlarge_or_largest",
        "maximum": "xlarge_or_largest",
        "xlarge_or_largest": "xlarge_or_largest",
        "non_aligned": "non_aligned_or_tail",
        "nonaligned": "non_aligned_or_tail",
        "unaligned": "non_aligned_or_tail",
        "tail": "non_aligned_or_tail",
        "non_aligned_or_tail": "non_aligned_or_tail",
    }
    return alias_map.get(normalized)


def validate_performance_cases(config):
    cases = config.get("cases", [])
    performance_cases = config.get("performance_cases", [])
    if not isinstance(cases, list) or not cases:
        raise ValueError("test_config.json cases 必须是非空数组")
    if not isinstance(performance_cases, list) or not performance_cases:
        raise ValueError("test_config.json performance_cases 必须是非空数组")

    def is_hashable(value):
        try:
            hash(value)
        except TypeError:
            return False
        return True

    def id_key(value):
        return str(value)

    case_by_id = {}
    case_keys = []
    for idx, case in enumerate(cases):
        if not isinstance(case, dict) or "id" not in case:
            raise ValueError(f"cases[{idx}] 必须是包含 id 的对象")
        if not is_hashable(case["id"]):
            raise ValueError(f"cases[{idx}].id 必须是可比较的标量值")
        cid = id_key(case["id"])
        case_keys.append(cid)
        case_by_id[cid] = case
    if len(case_keys) != len(set(case_keys)):
        raise ValueError("cases[].id 转成字符串后必须唯一")

    selected_ids = []
    for idx, perf_case in enumerate(performance_cases):
        if not isinstance(perf_case, dict) or "case_id" not in perf_case:
            raise ValueError(f"performance_cases[{idx}] 必须是包含 case_id 的对象")
        if not is_hashable(perf_case["case_id"]):
            raise ValueError(f"performance_cases[{idx}].case_id 必须是可比较的标量值")
        cid = id_key(perf_case["case_id"])
        if cid not in case_by_id:
            raise ValueError(f"performance_cases[{idx}].case_id={cid} 不存在于 cases")
        selected_ids.append(cid)
        raw_shape_class = perf_case.get("shape_class")
        shape_class = coverage_shape_class(raw_shape_class)
        if not raw_shape_class:
            raise ValueError(f"performance_cases[{idx}] 缺少 shape_class")
        if shape_class is None:
            raise ValueError(
                f"performance_cases[{idx}].shape_class 无法识别: {raw_shape_class}，"
                f"允许值/别名需归一到 {', '.join(REQUIRED_SHAPE_CLASSES)}"
            )
        if not perf_case.get("reason"):
            raise ValueError(f"performance_cases[{idx}] 缺少 reason")
    if len(selected_ids) != len(set(selected_ids)):
        raise ValueError("performance_cases[].case_id 不得重复")

    required_count = min(5, len(case_by_id))
    if len(set(selected_ids)) < required_count:
        raise ValueError(f"performance_cases 至少需要覆盖 {required_count} 个不同 case")
    if len(case_by_id) < 5 and set(selected_ids) != set(case_by_id):
        raise ValueError("总 case 少于 5 时，performance_cases 必须覆盖全部 case")

    return case_by_id, performance_cases


def collect_report(test_config: Path, profiling_root: Path):
    config = load_json(test_config)
    case_by_id, performance_cases = validate_performance_cases(config)

    report_cases = []
    errors = []
    for perf_case in performance_cases:
        cid = str(perf_case["case_id"])
        case = case_by_id[cid]
        case_dir = profiling_root / f"case_{cid}"
        basic_info = find_latest_basic_info(case_dir)
        if basic_info is None:
            errors.append(f"case {cid}: 找不到 {case_dir}/**/OpBasicInfo.csv")
            continue

        try:
            metrics = parse_basic_info(basic_info)
        except ValueError as exc:
            errors.append(str(exc))
            continue

        raw_shape_class = perf_case.get("shape_class")
        normalized_shape_class = coverage_shape_class(raw_shape_class)
        report_case = {
            "case_id": perf_case["case_id"],
            "label": case.get("label", ""),
            "shape": case_shape(case),
            "dtype": case_dtype(case),
            "shape_class": normalized_shape_class,
            "reason": perf_case.get("reason"),
            "task_duration_us": metrics["task_duration_us"],
            "task_duration_samples_us": metrics["task_duration_samples_us"],
            "block_dim": metrics["block_dim"],
            "op_type": metrics["op_type"],
            "profiling_dir": report_path(basic_info.parent),
            "op_basic_info_csv": report_path(basic_info),
        }
        if raw_shape_class != normalized_shape_class:
            report_case["shape_class_raw"] = raw_shape_class
        report_cases.append(report_case)

    if errors:
        raise ValueError("\n".join(errors))

    durations = [case["task_duration_us"] for case in report_cases]
    shape_classes = unique_in_order([
        coverage_shape_class(case["shape_class"])
        for case in report_cases
        if case.get("shape_class")
    ])
    dtype_paths = unique_in_order([
        dtype_compute_path(perf_case, case_by_id[str(perf_case["case_id"])])
        for perf_case in performance_cases
    ])
    not_applicable = normalize_not_applicable(
        config.get("not_applicable") or config.get("performance_not_applicable")
    )
    missing_shape_classes = [
        item for item in REQUIRED_SHAPE_CLASSES if item not in shape_classes
    ]
    if missing_shape_classes and not not_applicable:
        raise ValueError(
            "performance_cases 缺少覆盖类别且 test_config.json 未提供 "
            f"not_applicable/performance_not_applicable 原因: {', '.join(missing_shape_classes)}"
        )

    summary = {
        "case_count": len(report_cases),
        "selected_case_ids": [case["case_id"] for case in report_cases],
        "coverage": {
            "shape_class": shape_classes,
            "dtype_compute_path": dtype_paths,
        },
        "not_applicable": not_applicable,
        "missing_shape_class": missing_shape_classes,
        "avg_task_duration_us": sum(durations) / len(durations) if durations else None,
        "min_task_duration_us": min(durations) if durations else None,
        "max_task_duration_us": max(durations) if durations else None,
    }

    return {
        "source": "msprof op",
        "metric": "Task Duration(us)",
        "cases": report_cases,
        "summary": summary,
        "profiling_dir": report_path(profiling_root),
    }


def main():
    parser = argparse.ArgumentParser(description="Build perf_report.json from msprof op output")
    parser.add_argument("--test-config", default="scripts/test_config.json",
                        help="Path to scripts/test_config.json")
    parser.add_argument("--profiling-root", default="output/profiling/final",
                        help="Root containing case_<id> profiling directories")
    parser.add_argument("--output", default="output/perf_report.json",
                        help="Output perf_report.json path")
    args = parser.parse_args()

    try:
        report = collect_report(
            Path(args.test_config).expanduser().resolve(),
            Path(args.profiling_root).expanduser().resolve(),
        )
        write_json(Path(args.output).expanduser().resolve(), report)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(f"perf_report.json written: {Path(args.output).expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
