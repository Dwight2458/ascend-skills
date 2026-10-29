#!/usr/bin/env python3
"""对比优化前后的 msprof op profiling 数据。

用法:
    python compare_profiling.py <before_dir> <after_dir>
    python compare_profiling.py ./output_data/OPPROF_before ./output_data/OPPROF_after

输出:
    各指标的前后对比。Task Duration 是保留/回退主判据；
    利用率类指标用于解释瓶颈，不单独判定本轮优化成败。
"""

import argparse
import csv
import glob
import os
import re
import sys


def find_profiling_dir(base_path):
    """查找包含 OpBasicInfo.csv 的 profiling 目录。

    msprof op 可能输出为 output_data/OPPROF_*，也可能被上层流程放到
    output/profiling/final/case_<id>/OPPROF_*。传入父目录时递归选择最新
    的 OpBasicInfo.csv 所在目录。
    """
    base_path = os.path.abspath(os.path.expanduser(base_path))
    if os.path.isfile(base_path):
        if os.path.basename(base_path) == "OpBasicInfo.csv":
            base_path = os.path.dirname(base_path)
        else:
            return None
    if not os.path.isdir(base_path):
        return None

    candidates = []
    pattern = os.path.join(base_path, "**", "OpBasicInfo.csv")
    for csv_path in glob.glob(pattern, recursive=True):
        prof_dir = os.path.dirname(csv_path)
        try:
            mtime = os.path.getmtime(csv_path)
        except OSError:
            mtime = 0
        candidates.append((mtime, prof_dir))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[-1][1]


def read_csv(filepath):
    """读取 CSV 文件，返回行列表。"""
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def parse_float(value):
    """安全解析浮点数。"""
    if value is None:
        return None
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", str(value))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def column_tokens(key):
    return re.findall(r"[a-z0-9]+", key.strip().lower())


def find_task_duration_column(row):
    for key in row:
        tokens = column_tokens(key)
        if "task" in tokens and "duration" in tokens:
            return key
    return None


def extract_metrics(prof_dir):
    """从 profiling 目录提取所有关键指标，返回 dict。"""
    metrics = {}

    # OpBasicInfo: Task Duration
    rows = read_csv(os.path.join(prof_dir, "OpBasicInfo.csv"))
    if rows:
        duration_key = find_task_duration_column(rows[0])
        if duration_key is not None:
            values = [
                parse_float(r[duration_key])
                for r in rows
                if parse_float(r[duration_key]) is not None
            ]
            if values:
                metrics["Task Duration (us)"] = sum(values) / len(values)

    # PipeUtilization
    pipe_keys = {
        "aiv_vec_ratio": "Vector 利用率 (%)",
        "aiv_scalar_ratio": "Scalar 利用率 (%)",
        "aiv_mte2_ratio": "MTE2 利用率 (%)",
        "aiv_mte3_ratio": "MTE3 利用率 (%)",
        "aiv_icache_miss_rate": "iCache Miss (%)",
    }
    rows = read_csv(os.path.join(prof_dir, "PipeUtilization.csv"))
    if rows:
        for col_name, display_name in pipe_keys.items():
            for key in rows[0]:
                if key.strip().lower() == col_name.lower():
                    values = [parse_float(r[key]) for r in rows if parse_float(r[key]) is not None]
                    if values:
                        metrics[display_name] = sum(values) / len(values)
                    break

    # MemoryL0
    rows = read_csv(os.path.join(prof_dir, "MemoryL0.csv"))
    if rows:
        for key in rows[0]:
            k = key.strip().lower()
            target = None
            if "l0a" in k:
                target = "L0A 利用率 (%)"
            elif "l0b" in k:
                target = "L0B 利用率 (%)"
            elif "l0c" in k:
                target = "L0C 利用率 (%)"
            if target:
                values = [parse_float(r[key]) for r in rows if parse_float(r[key]) is not None]
                if values:
                    metrics[target] = sum(values) / len(values)

    return metrics


def compare(before, after):
    """对比两组指标，输出结果；返回是否具备主判据。"""
    all_keys = list(dict.fromkeys(list(before.keys()) + list(after.keys())))

    primary_metric = "Task Duration (us)"
    lower_is_better = {
        primary_metric,
        "Scalar 利用率 (%)",
        "iCache Miss (%)",
    }
    reference_only = {
        "Vector 利用率 (%)",
        "MTE2 利用率 (%)",
        "MTE3 利用率 (%)",
        "L0A 利用率 (%)",
        "L0B 利用率 (%)",
        "L0C 利用率 (%)",
    }

    print(f"\n{'指标':<25} {'优化前':>12} {'优化后':>12} {'变化':>12} {'评价':>8}")
    print("-" * 72)

    for key in all_keys:
        val_before = before.get(key)
        val_after = after.get(key)

        if val_before is None or val_after is None:
            b_str = f"{val_before:.2f}" if val_before is not None else "N/A"
            a_str = f"{val_after:.2f}" if val_after is not None else "N/A"
            print(f"{key:<25} {b_str:>12} {a_str:>12} {'—':>12} {'—':>8}")
            continue

        diff = val_after - val_before
        if val_before != 0:
            pct = (diff / val_before) * 100
            change_str = f"{diff:+.2f} ({pct:+.1f}%)"
        else:
            change_str = f"{diff:+.2f}"

        if key in reference_only:
            verdict = "参考"
        elif key in lower_is_better:
            if diff < -0.5:
                verdict = "改善"
            elif diff > 0.5:
                verdict = "恶化"
            else:
                verdict = "持平"
        else:
            verdict = "参考"

        print(f"{key:<25} {val_before:>12.2f} {val_after:>12.2f} {change_str:>12} {verdict:>8}")

    if primary_metric in before and primary_metric in after:
        duration_diff = after[primary_metric] - before[primary_metric]
        if duration_diff < -0.5:
            primary_verdict = "改善"
        elif duration_diff > 0.5:
            primary_verdict = "恶化"
        else:
            primary_verdict = "持平"
        print(
            f"\n主判据: {primary_metric} {before[primary_metric]:.2f} -> "
            f"{after[primary_metric]:.2f} us，结论: {primary_verdict}"
        )
    else:
        print("\n主判据: 缺少 Task Duration (us)，不能判定本轮优化是否保留")
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description="对比优化前后 msprof op profiling 数据")
    parser.add_argument("before_dir", help="优化前 profiling 数据目录")
    parser.add_argument("after_dir", help="优化后 profiling 数据目录")
    args = parser.parse_args()

    before_dir = find_profiling_dir(args.before_dir)
    after_dir = find_profiling_dir(args.after_dir)

    if before_dir is None:
        print(f"错误: 在 {args.before_dir} 中找不到 profiling 数据", file=sys.stderr)
        sys.exit(1)
    if after_dir is None:
        print(f"错误: 在 {args.after_dir} 中找不到 profiling 数据", file=sys.stderr)
        sys.exit(1)

    print(f"优化前: {before_dir}")
    print(f"优化后: {after_dir}")

    before_metrics = extract_metrics(before_dir)
    after_metrics = extract_metrics(after_dir)

    primary_metric = "Task Duration (us)"
    if primary_metric not in before_metrics:
        print(f"错误: 优化前缺少 {primary_metric}，本轮优化对比无效", file=sys.stderr)
        sys.exit(1)
    if primary_metric not in after_metrics:
        print(f"错误: 优化后缺少 {primary_metric}，本轮优化对比无效", file=sys.stderr)
        sys.exit(1)

    if not before_metrics:
        print("错误: 优化前数据为空", file=sys.stderr)
        sys.exit(1)
    if not after_metrics:
        print("错误: 优化后数据为空", file=sys.stderr)
        sys.exit(1)

    if not compare(before_metrics, after_metrics):
        print("错误: 缺少 Task Duration (us)，本轮优化对比无效", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
