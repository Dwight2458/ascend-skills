#!/usr/bin/env python3
"""解析 msprof op 输出的 CSV 文件，提取关键性能指标并标记瓶颈。

用法:
    python parse_msprof_csv.py <profiling_dir>
    python parse_msprof_csv.py ./output_data/OPPROF_20260321_001

输出:
    结构化的性能指标摘要。Task Duration 输出 us，Block Dim 不带单位；
    利用率 / 未命中率输出百分比并标记超阈值瓶颈项。
"""

import argparse
import csv
import glob
import os
import re
import sys


# BUR 瓶颈阈值
BOTTLENECK_THRESHOLD = 80.0

# 关键指标及其含义
PIPE_METRICS = {
    "aiv_vec_ratio": "Vector 利用率",
    "aiv_scalar_ratio": "Scalar 利用率",
    "aiv_mte2_ratio": "MTE2 (GM→UB) 利用率",
    "aiv_mte3_ratio": "MTE3 (UB→GM) 利用率",
    "aiv_icache_miss_rate": "iCache 未命中率",
}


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
    """读取 CSV 文件，返回行列表（每行为 dict）。"""
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader)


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


def parse_basic_info(prof_dir):
    """解析 OpBasicInfo.csv。"""
    rows = read_csv(os.path.join(prof_dir, "OpBasicInfo.csv"))
    if not rows:
        return None
    duration_key = find_task_duration_column(rows[0])
    if duration_key is None:
        return [{"error": "缺少 Task Duration(us) 列，不能提取主性能指标"}]
    block_key = None
    op_type_key = None
    for key in rows[0]:
        k = key.strip().lower()
        if "block" in k and "dim" in k:
            block_key = key
        elif "op" in k and "type" in k:
            op_type_key = key

    results = []
    for row in rows:
        info = {}
        info["task_duration_us"] = parse_float(row.get(duration_key))
        if block_key is not None:
            info["block_dim"] = parse_float(row.get(block_key))
        if op_type_key is not None:
            info["op_type"] = row[op_type_key].strip() if row[op_type_key] else ""
        results.append(info)
    return results


def parse_pipe_utilization(prof_dir):
    """解析 PipeUtilization.csv。"""
    rows = read_csv(os.path.join(prof_dir, "PipeUtilization.csv"))
    if not rows:
        return None
    results = []
    for row in rows:
        metrics = {}
        for col_name, display_name in PIPE_METRICS.items():
            # 兼容列名大小写和前后空格
            for key in row:
                if key.strip().lower() == col_name.lower():
                    metrics[display_name] = parse_float(row[key])
                    break
        results.append(metrics)
    return results


def parse_memory_l0(prof_dir):
    """解析 MemoryL0.csv（L0A/L0B/L0C 利用率）。"""
    rows = read_csv(os.path.join(prof_dir, "MemoryL0.csv"))
    if not rows:
        return None
    results = []
    for row in rows:
        metrics = {}
        for key in row:
            k = key.strip().lower()
            if "l0a" in k:
                metrics["L0A 利用率"] = parse_float(row[key])
            elif "l0b" in k:
                metrics["L0B 利用率"] = parse_float(row[key])
            elif "l0c" in k:
                metrics["L0C 利用率"] = parse_float(row[key])
        results.append(metrics)
    return results


def print_section(title, data):
    """打印一个指标段落。"""
    print(f"\n{'=' * 50}")
    print(f"  {title}")
    print(f"{'=' * 50}")
    if data is None:
        print("  (CSV 文件不存在或为空)")
        return
    for i, row in enumerate(data):
        if len(data) > 1:
            print(f"\n  --- Kernel {i} ---")
        for name, value in row.items():
            if value is None:
                print(f"  {name}: N/A")
            elif isinstance(value, float):
                marker = ""
                if name == "task_duration_us":
                    print(f"  {name}: {value:.2f} us")
                    continue
                if name == "block_dim":
                    block_dim = int(value) if value.is_integer() else value
                    print(f"  {name}: {block_dim}")
                    continue
                if "利用率" in name and value > BOTTLENECK_THRESHOLD:
                    marker = " *** 瓶颈 ***"
                elif "Scalar" in name and value > 50:
                    marker = " *** 偏高 ***"
                elif "iCache" in name and value > 20:
                    marker = " *** 偏高 ***"
                print(f"  {name}: {value:.2f}%{marker}")
            else:
                print(f"  {name}: {value}")


def main():
    global BOTTLENECK_THRESHOLD

    parser = argparse.ArgumentParser(description="解析 msprof op 输出 CSV，提取关键性能指标")
    parser.add_argument("profiling_dir", help="profiling 输出目录路径（含 OPPROF_* 或直接含 CSV）")
    parser.add_argument("--threshold", type=float, default=BOTTLENECK_THRESHOLD,
                        help=f"BUR 瓶颈判定阈值（默认 {BOTTLENECK_THRESHOLD}%%）")
    args = parser.parse_args()

    BOTTLENECK_THRESHOLD = args.threshold

    prof_dir = find_profiling_dir(args.profiling_dir)
    if prof_dir is None:
        print(f"错误: 在 {args.profiling_dir} 中找不到 profiling 数据", file=sys.stderr)
        sys.exit(1)

    print(f"Profiling 数据目录: {prof_dir}")

    # 基础信息
    basic = parse_basic_info(prof_dir)
    if basic:
        print_section("基础信息 (OpBasicInfo)", basic)

    # 流水线利用率
    pipe = parse_pipe_utilization(prof_dir)
    if pipe:
        print_section("流水线利用率 (PipeUtilization)", pipe)

    # L0 内存
    l0 = parse_memory_l0(prof_dir)
    if l0:
        print_section("L0 内存利用率 (MemoryL0)", l0)

    print(f"\n{'=' * 50}")
    print(f"  瓶颈判定阈值: > {BOTTLENECK_THRESHOLD}%")
    print(f"{'=' * 50}")


if __name__ == "__main__":
    main()
