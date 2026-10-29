#!/usr/bin/env python3
"""Inspect a checkpoint and decide whether CPU FP8 dequantization is required."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from fp8_checkpoint import (
    CheckpointPlan,
    CheckpointValidationError,
    available_memory_bytes,
    build_checkpoint_plan,
    disk_free_bytes,
    human_bytes,
    paths_overlap,
    required_output_disk_bytes,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Classify and validate a possible FP8 block checkpoint"
    )
    parser.add_argument("--model-path", required=True, help="Checkpoint directory")
    parser.add_argument(
        "--output-path",
        help="Optional BF16 output path used only for disk-space validation",
    )
    parser.add_argument(
        "--block-size",
        type=int,
        nargs=2,
        metavar=("ROWS", "COLS"),
        help="Verified FP8 block size; normally read from config.json",
    )
    parser.add_argument(
        "--tp-size",
        type=int,
        help="TP size used to create scale rows; normally read from index metadata",
    )
    parser.add_argument(
        "--layout-config",
        help="JSON file with verified TP row-split rules for non-uniform layouts",
    )
    parser.add_argument(
        "--allow-config-override",
        action="store_true",
        help="Allow --block-size to override a conflicting config value",
    )
    parser.add_argument(
        "--allow-metadata-override",
        action="store_true",
        help="Allow --tp-size to override conflicting index metadata",
    )
    parser.add_argument(
        "--max-shard-size-gb",
        type=float,
        default=5.0,
        help="Planned BF16 shard size in GiB for peak-memory estimation",
    )
    parser.add_argument("--detailed", action="store_true", help="List every dequant pair")
    parser.add_argument("--json-output", help="Write the analysis report as JSON")
    return parser.parse_args()


def build_report(plan: CheckpointPlan, output_path: Path | None) -> tuple[dict, bool]:
    report = plan.summary()
    report["cpu_count"] = os.cpu_count()
    report["source_files"] = [
        {"name": name, "size_bytes": size} for name, size in plan.source_files
    ]
    report["resource_check_applied"] = plan.needs_dequantization
    resource_ok = True

    if plan.needs_dequantization:
        memory_available = available_memory_bytes()
        report["available_memory_bytes"] = memory_available
        report["memory_check"] = (
            "unverified"
            if memory_available is None
            else "pass"
            if memory_available >= plan.estimated_peak_memory_bytes
            else "fail"
        )
        if memory_available is not None and memory_available < plan.estimated_peak_memory_bytes:
            resource_ok = False

        required_disk = required_output_disk_bytes(plan)
        report["required_output_disk_bytes"] = required_disk
        if output_path is not None:
            overlaps = paths_overlap(plan.input_dir, output_path)
            free_disk = disk_free_bytes(output_path)
            report["output_path"] = str(output_path)
            report["output_path_check"] = "fail" if overlaps else "pass"
            report["available_output_disk_bytes"] = free_disk
            report["disk_check"] = "pass" if free_disk >= required_disk else "fail"
            if overlaps or free_disk < required_disk:
                resource_ok = False
        else:
            report["disk_check"] = "unverified"

    return report, resource_ok


def print_report(plan: CheckpointPlan, report: dict, detailed: bool) -> None:
    print("=" * 72)
    print("Checkpoint classification and integrity analysis")
    print("=" * 72)
    print(f"Input: {plan.input_dir}")
    print(f"Files: {len(plan.source_files)}")
    print(f"Tensors: {len(plan.tensors)}")
    print(f"Tensor bytes: {human_bytes(plan.source_tensor_bytes)}")
    print()

    if not plan.needs_dequantization:
        print("Dequantization gate: SKIP")
        print("No FP8 tensor and inverse-scale pair requires conversion.")
        print("Dequantization CPU, memory, disk, TP-layout, and write checks were not triggered.")
        return

    print("Dequantization gate: REQUIRED")
    print(f"Block size: {plan.block_size}")
    print(f"TP size for scale layout: {plan.tp_size}")
    print(f"FP8 pairs: {plan.fp8_pairs}")
    print(f"Packed FP4 pairs: {plan.fp4_pairs}")
    print(f"UE8M0 scale pairs: {plan.ue8m0_pairs}")
    print(f"U8-backed E8M0 scale pairs: {plan.u8_e8m0_pairs}")
    print(f"  Standard layout: {plan.standard_pairs}")
    print(f"  TP-aware row layout: {plan.tp_aware_pairs}")
    print(f"  Cross-file weight/scale pairs: {plan.cross_file_pairs}")
    print(f"Scale tensors removed from output: {len(plan.scale_keys)}")
    print(f"Expected output tensors: {len(plan.output_keys)}")
    print(f"Expected output tensor bytes: {human_bytes(plan.expected_output_tensor_bytes)}")
    print()

    print("CPU resource preflight (no NPU required)")
    print(f"  CPU count: {report.get('cpu_count')}")
    memory_available = report.get("available_memory_bytes")
    print(f"  Estimated peak memory: {human_bytes(plan.estimated_peak_memory_bytes)}")
    print(
        "  Available memory: "
        + (human_bytes(memory_available) if memory_available is not None else "unverified")
    )
    print(f"  Memory check: {report.get('memory_check')}")
    print(f"  Required output disk: {human_bytes(report['required_output_disk_bytes'])}")
    if "available_output_disk_bytes" in report:
        print(f"  Output path check: {report.get('output_path_check')}")
        print(f"  Available output disk: {human_bytes(report['available_output_disk_bytes'])}")
    print(f"  Disk check: {report.get('disk_check')}")

    if plan.warnings:
        print()
        print("Warnings")
        for warning in plan.warnings:
            print(f"  - {warning}")

    if detailed:
        print()
        print("Dequantization pairs")
        for pair in plan.pairs.values():
            weight = plan.tensors[pair.weight_name]
            scale = plan.tensors[pair.scale_name]
            print(
                f"  {pair.weight_name}: weight={list(weight.shape)} {weight.dtype}, "
                f"scale={list(scale.shape)} {scale.dtype}, mode={pair.mode}, "
                f"weight_format={pair.weight_format}, scale_format={pair.scale_format}, "
                f"block_size={list(pair.block_size)}, output_shape={list(pair.output_shape)}, "
                f"row_splits={list(pair.row_splits)}"
            )


def write_json_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


def main() -> int:
    args = parse_args()
    if args.max_shard_size_gb <= 0:
        print("ERROR: --max-shard-size-gb must be positive", file=sys.stderr)
        return 2

    model_path = Path(args.model_path).expanduser().resolve(strict=False)
    if args.json_output:
        report_path = Path(args.json_output).expanduser().resolve(strict=False)
        if report_path == model_path or model_path in report_path.parents:
            print(
                "ERROR: --json-output must be outside the source checkpoint directory",
                file=sys.stderr,
            )
            return 2

    try:
        plan = build_checkpoint_plan(
            model_path,
            block_size_override=tuple(args.block_size) if args.block_size else None,
            tp_size_override=args.tp_size,
            layout_config=Path(args.layout_config) if args.layout_config else None,
            allow_config_override=args.allow_config_override,
            allow_metadata_override=args.allow_metadata_override,
            max_shard_bytes=int(args.max_shard_size_gb * 1024**3),
        )
    except CheckpointValidationError as exc:
        print("Dequantization gate: BLOCKED", file=sys.stderr)
        for error in exc.errors:
            print(f"ERROR: {error}", file=sys.stderr)
        for warning in exc.warnings:
            print(f"WARNING: {warning}", file=sys.stderr)
        if args.json_output:
            write_json_report(
                Path(args.json_output),
                {
                    "classification": "blocked",
                    "errors": list(exc.errors),
                    "warnings": list(exc.warnings),
                },
            )
        return 2

    output_path = Path(args.output_path) if args.output_path else None
    report, resource_ok = build_report(plan, output_path)
    print_report(plan, report, args.detailed)
    report["preflight_status"] = "pass" if resource_ok else "fail"
    if args.json_output:
        write_json_report(Path(args.json_output), report)
    return 0 if resource_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
