#!/usr/bin/env python3
"""CPU-only, streaming FP8 block-weight dequantization to BF16."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import os
import shutil
import sys
import time
from collections import OrderedDict, defaultdict
from pathlib import Path
from typing import Any

from fp8_checkpoint import (
    CheckpointPlan,
    CheckpointValidationError,
    DequantPair,
    TensorInfo,
    available_memory_bytes,
    build_checkpoint_plan,
    disk_free_bytes,
    dtype_nbytes,
    human_bytes,
    is_explicit_non_fp8_quantization_config,
    paths_overlap,
    required_output_disk_bytes,
)

try:
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file
except ImportError:  # pragma: no cover - exercised through the CLI error path
    torch = None
    safe_open = None
    save_file = None


INCOMPLETE_MARKER = ".dequantization_incomplete"
REPORT_NAME = "dequantization_report.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Dequantize supported FP8 block weights to BF16 using CPU and host memory"
    )
    parser.add_argument("--input-dir", required=True, help="Input checkpoint directory")
    parser.add_argument("--output-dir", required=True, help="Empty BF16 output directory")
    parser.add_argument(
        "--block-size",
        type=int,
        nargs=2,
        metavar=("ROWS", "COLS"),
        help="Verified block size; normally read from config.json",
    )
    parser.add_argument(
        "--tp-size",
        type=int,
        help="TP size used for scale generation; normally read from index metadata",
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
        help="Maximum output shard size in GiB (default: 5.0)",
    )
    parser.add_argument(
        "--verify-samples",
        type=int,
        default=32,
        help="Number of dequantized tensors to sample after writing (default: 32)",
    )
    parser.add_argument(
        "--cpu-threads",
        type=int,
        help="Set the PyTorch CPU thread count for dequantization",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run classification, matching, integrity, memory, and disk checks only",
    )
    return parser.parse_args()


def tensor_bytes(tensor: "torch.Tensor") -> int:
    return tensor.numel() * tensor.element_size()


def _torch_fp8_dtypes() -> set[Any]:
    if torch is None:
        return set()
    names = (
        "float8_e4m3fn",
        "float8_e5m2",
        "float8_e4m3fnuz",
        "float8_e5m2fnuz",
    )
    return {getattr(torch, name) for name in names if hasattr(torch, name)}


FP8_TORCH_DTYPES = _torch_fp8_dtypes()
E8M0_TORCH_DTYPE = (
    getattr(torch, "float8_e8m0fnu", None) if torch is not None else None
)
FP4_TABLE = (
    torch.tensor(
        [
            0.0,
            0.5,
            1.0,
            1.5,
            2.0,
            3.0,
            4.0,
            6.0,
            0.0,
            -0.5,
            -1.0,
            -1.5,
            -2.0,
            -3.0,
            -4.0,
            -6.0,
        ],
        dtype=torch.float32,
    )
    if torch is not None
    else None
)


def compatible_safetensors_dtypes(tensor: "torch.Tensor") -> frozenset[str]:
    names = {
        "torch.bool": frozenset({"BOOL"}),
        "torch.uint8": frozenset({"U8"}),
        "torch.int8": frozenset({"I8"}),
        "torch.int16": frozenset({"I16"}),
        "torch.uint16": frozenset({"U16"}),
        "torch.float16": frozenset({"F16"}),
        "torch.bfloat16": frozenset({"BF16"}),
        "torch.int32": frozenset({"I32"}),
        "torch.uint32": frozenset({"U32"}),
        "torch.float32": frozenset({"F32"}),
        "torch.int64": frozenset({"I64"}),
        "torch.uint64": frozenset({"U64"}),
        "torch.float64": frozenset({"F64"}),
        "torch.float8_e4m3fn": frozenset({"F8_E4M3", "F8_E4M3FN"}),
        "torch.float8_e5m2": frozenset({"F8_E5M2", "F8_E5M2FN"}),
        "torch.float8_e4m3fnuz": frozenset({"F8_E4M3", "F8_E4M3FN"}),
        "torch.float8_e5m2fnuz": frozenset({"F8_E5M2", "F8_E5M2FN"}),
        "torch.float8_e8m0fnu": frozenset({"F8_E8M0", "F8_E8M0FNU"}),
    }
    compatible = names.get(str(tensor.dtype))
    if compatible is None:
        raise ValueError(f"Unsupported runtime tensor dtype: {tensor.dtype}")
    return compatible


class StreamingShardWriter:
    """Write bounded groups of tensors, then finalize HuggingFace shard names."""

    def __init__(self, output_dir: Path, max_shard_bytes: int) -> None:
        self.output_dir = output_dir
        self.max_shard_bytes = max_shard_bytes
        self.buffer: OrderedDict[str, torch.Tensor] = OrderedDict()
        self.buffer_bytes = 0
        self.part_paths: list[Path] = []
        self.tensor_parts: dict[str, int] = {}
        self.total_tensor_bytes = 0

    def prepare(self, expected_bytes: int) -> None:
        if self.buffer and self.buffer_bytes + expected_bytes > self.max_shard_bytes:
            self.flush()

    def add(self, name: str, tensor: "torch.Tensor") -> None:
        if name in self.tensor_parts or name in self.buffer:
            raise ValueError(f"Duplicate output tensor name: {name}")
        if tensor.device.type != "cpu":
            raise ValueError(f"Output tensor {name!r} is not on CPU")
        if not tensor.is_contiguous():
            tensor = tensor.contiguous()
        size = tensor_bytes(tensor)
        self.prepare(size)
        self.buffer[name] = tensor
        self.buffer_bytes += size
        self.total_tensor_bytes += size

    def flush(self) -> None:
        if not self.buffer:
            return
        part_index = len(self.part_paths) + 1
        part_path = self.output_dir / f".dequant-part-{part_index:05d}.safetensors"
        save_file(dict(self.buffer), str(part_path), metadata={"format": "pt"})
        for name in self.buffer:
            self.tensor_parts[name] = part_index
        print(
            f"  Wrote temporary part {part_index:05d}: "
            f"{len(self.buffer)} tensors, {human_bytes(self.buffer_bytes)}"
        )
        self.part_paths.append(part_path)
        self.buffer.clear()
        self.buffer_bytes = 0
        gc.collect()

    def finalize(self) -> dict[str, Any]:
        self.flush()
        if not self.part_paths:
            raise ValueError("No output tensors were written")

        total_parts = len(self.part_paths)
        part_names: dict[int, str] = {}
        for index, source in enumerate(self.part_paths, 1):
            final_name = f"model-{index:05d}-of-{total_parts:05d}.safetensors"
            source.rename(self.output_dir / final_name)
            part_names[index] = final_name

        weight_map = {
            name: part_names[part_index]
            for name, part_index in sorted(self.tensor_parts.items())
        }
        index = {
            "metadata": {"total_size": self.total_tensor_bytes},
            "weight_map": weight_map,
        }
        index_path = self.output_dir / "model.safetensors.index.json"
        index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n")
        return index


def validate_runtime_tensor(name: str, tensor: "torch.Tensor", info: TensorInfo) -> None:
    if tuple(tensor.shape) != info.shape:
        raise ValueError(
            f"Runtime shape changed for {name!r}: got {tuple(tensor.shape)}, expected {info.shape}"
        )
    if tensor_bytes(tensor) != info.nbytes:
        raise ValueError(
            f"Runtime byte size changed for {name!r}: got {tensor_bytes(tensor)}, "
            f"expected {info.nbytes}"
        )
    runtime_dtypes = compatible_safetensors_dtypes(tensor)
    if info.dtype not in runtime_dtypes:
        raise ValueError(
            f"Runtime dtype changed for {name!r}: got {tensor.dtype}, expected {info.dtype}"
        )


def decode_scale_values(
    name: str,
    scale: "torch.Tensor",
    scale_format: str,
) -> "torch.Tensor":
    if scale_format == "e8m0_u8":
        if scale.dtype != torch.uint8:
            raise ValueError(
                f"MXFP8 scale tensor {name!r} must use torch.uint8, got {scale.dtype}"
            )
        if bool((scale == 255).any()):
            raise ValueError(f"MXFP8 scale tensor {name!r} contains E8M0 NaN code 255")
        return torch.exp2(scale.to(torch.float32) - 127.0)
    return scale.to(torch.float32)


def validate_scale_values(
    name: str,
    scale: "torch.Tensor",
    scale_format: str = "inverse_scale",
) -> int:
    scale_float = decode_scale_values(name, scale, scale_format)
    if not bool(torch.isfinite(scale_float).all()):
        raise ValueError(f"Scale tensor {name!r} contains NaN or Inf")
    if bool((scale_float < 0).any()):
        raise ValueError(f"Scale tensor {name!r} contains negative values")
    return int((scale_float == 0).sum().item())


def dequantize_pair(
    weight: "torch.Tensor",
    scale: "torch.Tensor",
    pair: DequantPair,
) -> "torch.Tensor":
    """Dispatch a proven FP8 or packed-FP4 pair to its bounded CPU decoder."""
    if weight.device.type != "cpu" or scale.device.type != "cpu":
        raise ValueError("Dequantization must run on CPU tensors")
    if pair.weight_format == "fp4_e2m1_packed":
        return dequantize_packed_fp4(weight, scale, pair)
    if pair.weight_format != "fp8":
        raise ValueError(f"Unsupported weight format {pair.weight_format!r}")

    if weight.dtype not in FP8_TORCH_DTYPES:
        raise ValueError(f"{pair.weight_name!r} is not a supported PyTorch FP8 dtype")

    block_n, block_k = pair.block_size
    rows, columns = weight.shape
    output = torch.empty((rows, columns), dtype=torch.bfloat16, device="cpu")

    weight_row_offset = 0
    scale_row_offset = 0
    for split_rows in pair.row_splits:
        scale_rows = math.ceil(split_rows / block_n)
        for local_scale_row in range(scale_rows):
            local_start = local_scale_row * block_n
            local_end = min(local_start + block_n, split_rows)
            row_start = weight_row_offset + local_start
            row_end = weight_row_offset + local_end
            scale_row = scale[scale_row_offset + local_scale_row]
            if pair.scale_format == "e8m0_u8":
                expanded_scale = decode_scale_values(
                    pair.scale_name, scale_row, pair.scale_format
                ).repeat_interleave(block_k)[:columns]
                converted = (
                    weight[row_start:row_end].to(torch.float32)
                    * expanded_scale.unsqueeze(0)
                ).to(torch.bfloat16)
            else:
                expanded_scale = (
                    scale_row.repeat_interleave(block_k)[:columns].to(torch.bfloat16)
                )
                converted = (
                    weight[row_start:row_end].to(torch.bfloat16)
                    * expanded_scale.unsqueeze(0)
                )
            if not bool(torch.isfinite(converted).all()):
                raise ValueError(
                    f"BF16 overflow or NaN while dequantizing {pair.weight_name!r} "
                    f"at rows [{row_start}, {row_end})"
                )
            output[row_start:row_end].copy_(converted)
        weight_row_offset += split_rows
        scale_row_offset += scale_rows

    if weight_row_offset != rows or scale_row_offset != scale.shape[0]:
        raise ValueError(
            f"Internal layout accounting failed for {pair.weight_name!r}: "
            f"weight_rows={weight_row_offset}/{rows}, "
            f"scale_rows={scale_row_offset}/{scale.shape[0]}"
        )
    return output


def dequantize_packed_fp4(
    weight: "torch.Tensor",
    scale: "torch.Tensor",
    pair: DequantPair,
) -> "torch.Tensor":
    if weight.dtype != torch.int8:
        raise ValueError(f"{pair.weight_name!r} is not a packed I8 FP4 tensor")
    if FP4_TABLE is None:
        raise RuntimeError("PyTorch is required for packed FP4 decoding")
    rows, logical_columns = pair.output_shape
    output = torch.empty(pair.output_shape, dtype=torch.bfloat16, device="cpu")
    row_chunk = 128
    for row_start in range(0, rows, row_chunk):
        row_end = min(row_start + row_chunk, rows)
        packed = weight[row_start:row_end].view(torch.uint8)
        low = packed & 0x0F
        high = (packed >> 4) & 0x0F
        values = torch.stack(
            (FP4_TABLE[low.long()], FP4_TABLE[high.long()]), dim=-1
        ).flatten(1)
        expanded_scale = (
            scale[row_start:row_end]
            .to(torch.float32)
            .repeat_interleave(pair.block_size[1], dim=1)[:, :logical_columns]
        )
        converted = (values * expanded_scale).to(torch.bfloat16)
        if not bool(torch.isfinite(converted).all()):
            raise ValueError(
                f"BF16 overflow or NaN while dequantizing {pair.weight_name!r} "
                f"at rows [{row_start}, {row_end})"
            )
        output[row_start:row_end].copy_(converted)
    return output


def verification_points(
    pair: DequantPair,
) -> list[tuple[int, int]]:
    rows, columns = pair.output_shape
    block_n, block_k = pair.block_size
    points = {
        (0, 0),
        (rows - 1, columns - 1),
        (min(block_n - 1, rows - 1), min(block_k - 1, columns - 1)),
        (min(block_n, rows - 1), min(block_k, columns - 1)),
        (rows // 2, columns // 2),
    }
    boundary = 0
    for split in pair.row_splits[:-1]:
        boundary += split
        points.add((boundary - 1, 0))
        points.add((boundary, columns - 1))
    return sorted(points)


def scale_position(
    pair: DequantPair,
    row: int,
    column: int,
) -> tuple[int, int]:
    block_n, block_k = pair.block_size
    if pair.weight_format == "fp4_e2m1_packed":
        return row, column // block_k
    weight_offset = 0
    scale_offset = 0
    for split_rows in pair.row_splits:
        if row < weight_offset + split_rows:
            local_row = row - weight_offset
            return scale_offset + local_row // block_n, column // block_k
        weight_offset += split_rows
        scale_offset += math.ceil(split_rows / block_n)
    raise IndexError(f"Row {row} is outside layout for {pair.weight_name!r}")


def verify_calculation(
    weight: "torch.Tensor",
    scale: "torch.Tensor",
    output: "torch.Tensor",
    pair: DequantPair,
) -> list[tuple[int, int, int]]:
    fingerprints: list[tuple[int, int, int]] = []
    for row, column in verification_points(pair):
        scale_row, scale_column = scale_position(pair, row, column)
        if pair.weight_format == "fp4_e2m1_packed":
            packed = weight[row, column // 2].view(torch.uint8)
            code = int((packed & 0x0F).item()) if column % 2 == 0 else int((packed >> 4).item())
            expected = (
                FP4_TABLE[code]
                * scale[scale_row, scale_column].to(torch.float32)
            ).to(torch.bfloat16)
        elif pair.scale_format == "e8m0_u8":
            decoded_scale = decode_scale_values(
                pair.scale_name,
                scale[scale_row, scale_column],
                pair.scale_format,
            )
            expected = (
                weight[row, column].to(torch.float32) * decoded_scale
            ).to(torch.bfloat16)
        else:
            expected = (
                weight[row, column].to(torch.bfloat16)
                * scale[scale_row, scale_column].to(torch.bfloat16)
            )
        actual = output[row, column]
        if not bool(torch.equal(expected, actual)):
            raise ValueError(
                f"Numerical mapping check failed for {pair.weight_name!r} at "
                f"[{row}, {column}] using scale [{scale_row}, {scale_column}]"
            )
        bits = int(actual.reshape(1).view(torch.int16).item())
        fingerprints.append((row, column, bits))
    return fingerprints


def evenly_sample(names: list[str], count: int) -> list[str]:
    if count <= 0 or not names:
        return []
    if count >= len(names):
        return names
    if count == 1:
        return [names[len(names) // 2]]
    indexes = {round(index * (len(names) - 1) / (count - 1)) for index in range(count)}
    return [names[index] for index in sorted(indexes)]


def prepare_output_dir(input_dir: Path, output_dir: Path) -> Path:
    input_resolved = input_dir.expanduser().resolve(strict=True)
    output_resolved = output_dir.expanduser().resolve(strict=False)
    if paths_overlap(input_resolved, output_resolved):
        raise ValueError(
            "Input and output directories must not be equal, ancestors, or descendants"
        )
    if output_resolved.exists() and any(output_resolved.iterdir()):
        raise ValueError(f"Output directory must be empty: {output_resolved}")
    output_resolved.mkdir(parents=True, exist_ok=True)
    (output_resolved / INCOMPLETE_MARKER).write_text(
        "Conversion did not complete validation. Remove this directory before retrying.\n"
    )
    return output_resolved


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def copy_auxiliary_files(plan: CheckpointPlan, output_dir: Path) -> list[dict[str, Any]]:
    copied: list[dict[str, Any]] = []
    for item in plan.auxiliary_files:
        source = plan.input_dir / item.path
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"Auxiliary source file changed or disappeared: {item.path}")
        if source.stat().st_size != item.size_bytes:
            raise ValueError(
                f"Auxiliary source size changed for {item.path}: "
                f"got {source.stat().st_size}, expected {item.size_bytes}"
            )
        source_digest_before = file_sha256(source)
        target = output_dir / item.path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        source_digest_after = file_sha256(source)
        target_digest = file_sha256(target)
        if source_digest_before != source_digest_after:
            raise ValueError(f"Auxiliary source changed while copying: {item.path}")
        if target.stat().st_size != item.size_bytes or target_digest != source_digest_before:
            raise ValueError(f"Auxiliary file copy integrity mismatch: {item.path}")
        copied.append(
            {
                "path": item.path,
                "size_bytes": item.size_bytes,
                "sha256": target_digest,
            }
        )

    config_path = plan.input_dir / "config.json"
    config = json.loads(config_path.read_text())
    has_packed_fp4 = any(
        pair.weight_format == "fp4_e2m1_packed" for pair in plan.pairs.values()
    )
    def normalize_config(value: Any) -> Any:
        if isinstance(value, dict):
            normalized = {}
            for key, nested in value.items():
                if key == "quantization_config":
                    if not isinstance(nested, dict):
                        raise ValueError("quantization_config must be an object")
                    if is_explicit_non_fp8_quantization_config(nested):
                        raise ValueError(
                            "Non-FP8 quantization_config reached output normalization"
                        )
                    continue
                if (
                    has_packed_fp4
                    and key == "expert_dtype"
                    and isinstance(nested, str)
                    and nested.lower()
                    in {"fp4", "float4", "e2m1", "float4_e2m1fn_x2"}
                ):
                    continue
                if (
                    key in {"dtype", "torch_dtype"}
                    and isinstance(nested, str)
                    and any(token in nested.lower() for token in ("fp8", "float8", "e4m3", "e5m2"))
                ):
                    normalized[key] = "bfloat16"
                else:
                    normalized[key] = normalize_config(nested)
            return normalized
        if isinstance(value, list):
            return [normalize_config(item) for item in value]
        return value

    config = normalize_config(config)
    config["dtype"] = "bfloat16"
    config["torch_dtype"] = "bfloat16"
    (output_dir / "config.json").write_text(
        json.dumps(config, indent=2, sort_keys=True) + "\n"
    )
    return copied


def validate_auxiliary_output(
    plan: CheckpointPlan,
    output_dir: Path,
    manifest: list[dict[str, Any]],
) -> dict[str, Any]:
    manifest_by_path = {item["path"]: item for item in manifest}
    expected_paths = {item.path for item in plan.auxiliary_files}
    if set(manifest_by_path) != expected_paths:
        raise ValueError("Auxiliary manifest does not match the preflight asset set")
    for relative in sorted(expected_paths):
        target = output_dir / relative
        item = manifest_by_path[relative]
        if not target.is_file() or target.is_symlink():
            raise ValueError(f"Auxiliary output file is missing or unsafe: {relative}")
        if target.stat().st_size != item["size_bytes"]:
            raise ValueError(f"Auxiliary output size mismatch: {relative}")
        if file_sha256(target) != item["sha256"]:
            raise ValueError(f"Auxiliary output checksum mismatch: {relative}")

    config = json.loads((output_dir / "config.json").read_text())
    if not isinstance(config, dict):
        raise ValueError("Output config.json must contain an object")
    if config.get("dtype") != "bfloat16" or config.get("torch_dtype") != "bfloat16":
        raise ValueError("Output config.json does not declare bfloat16")

    def contains_quantization_config(value: Any) -> bool:
        if isinstance(value, dict):
            if "quantization_config" in value:
                return True
            return any(contains_quantization_config(nested) for nested in value.values())
        if isinstance(value, list):
            return any(contains_quantization_config(nested) for nested in value)
        return False

    if contains_quantization_config(config):
        raise ValueError("Output config.json still contains quantization_config")
    if any(
        pair.weight_format == "fp4_e2m1_packed" for pair in plan.pairs.values()
    ) and str(config.get("expert_dtype", "")).lower() in {
        "fp4",
        "float4",
        "e2m1",
        "float4_e2m1fn_x2",
    }:
        raise ValueError("Output config.json still declares packed FP4 expert weights")
    return {
        "status": "pass",
        "file_count": len(expected_paths),
        "total_bytes": sum(item.size_bytes for item in plan.auxiliary_files),
        "sha256_verified": len(expected_paths),
    }


def expected_output_dtype(plan: CheckpointPlan, name: str) -> str:
    return "BF16" if name in plan.pairs else plan.tensors[name].dtype


def validate_output(
    plan: CheckpointPlan,
    output_dir: Path,
    fingerprints: dict[str, list[tuple[int, int, int]]],
) -> dict[str, Any]:
    index_path = output_dir / "model.safetensors.index.json"
    index = json.loads(index_path.read_text())
    weight_map = index.get("weight_map")
    metadata = index.get("metadata", {})
    if not isinstance(weight_map, dict):
        raise ValueError("Output index has no valid weight_map")

    expected_keys = set(plan.output_keys)
    actual_keys = set(weight_map)
    if expected_keys != actual_keys:
        missing = sorted(expected_keys - actual_keys)[:10]
        extra = sorted(actual_keys - expected_keys)[:10]
        raise ValueError(f"Output tensor-set mismatch: missing={missing}, extra={extra}")
    remaining_scales = sorted(actual_keys & set(plan.scale_keys))
    if remaining_scales:
        raise ValueError(
            f"Output index still contains dequantization scales: {remaining_scales[:10]}"
        )

    mapped_files = set(weight_map.values())
    actual_files = {path.name for path in output_dir.glob("*.safetensors")}
    if mapped_files != actual_files:
        raise ValueError(
            f"Output shard-set mismatch: mapped={sorted(mapped_files)}, "
            f"actual={sorted(actual_files)}"
        )

    seen: set[str] = set()
    logical_bytes = 0
    output_file_sizes: list[dict[str, Any]] = []
    for filename in sorted(actual_files):
        path = output_dir / filename
        if path.stat().st_size <= 0:
            raise ValueError(f"Output shard is empty: {path}")
        output_file_sizes.append({"name": filename, "size_bytes": path.stat().st_size})
        with safe_open(str(path), framework="pt", device="cpu") as handle:
            for name in handle.keys():
                if name in seen:
                    raise ValueError(f"Duplicate output tensor {name!r}")
                seen.add(name)
                if name not in expected_keys:
                    raise ValueError(f"Unexpected output tensor {name!r} in {filename}")
                if weight_map[name] != filename:
                    raise ValueError(
                        f"Output index maps {name!r} to {weight_map[name]}, but it is in {filename}"
                    )
                tensor_slice = handle.get_slice(name)
                shape = tuple(int(value) for value in tensor_slice.get_shape())
                dtype = str(tensor_slice.get_dtype())
                expected_shape = plan.output_shape(name)
                if shape != expected_shape:
                    raise ValueError(
                        f"Output shape mismatch for {name!r}: got {shape}, "
                        f"expected {expected_shape}"
                    )
                expected_dtype = expected_output_dtype(plan, name)
                if dtype != expected_dtype:
                    raise ValueError(
                        f"Output dtype mismatch for {name!r}: got {dtype}, "
                        f"expected {expected_dtype}"
                    )
                logical_bytes += math.prod(shape) * dtype_nbytes(dtype)

    if seen != expected_keys:
        raise ValueError(f"Output headers do not contain every indexed tensor")
    if logical_bytes != plan.expected_output_tensor_bytes:
        raise ValueError(
            f"Output logical byte count mismatch: got {logical_bytes}, "
            f"expected {plan.expected_output_tensor_bytes}"
        )
    if int(metadata.get("total_size", -1)) != logical_bytes:
        raise ValueError(
            f"Output index total_size mismatch: got {metadata.get('total_size')}, "
            f"expected {logical_bytes}"
        )

    verified_values = 0
    by_file: dict[str, list[str]] = defaultdict(list)
    for name in fingerprints:
        by_file[weight_map[name]].append(name)
    for filename, names in by_file.items():
        with safe_open(str(output_dir / filename), framework="pt", device="cpu") as handle:
            for name in names:
                tensor_slice = handle.get_slice(name)
                for row, column, expected_bits in fingerprints[name]:
                    value = tensor_slice[row : row + 1, column : column + 1]
                    actual_bits = int(value.contiguous().view(torch.int16).item())
                    if actual_bits != expected_bits:
                        raise ValueError(
                            f"Output readback mismatch for {name!r} at [{row}, {column}]"
                        )
                    verified_values += 1

    return {
        "status": "pass",
        "tensor_count": len(seen),
        "logical_tensor_bytes": logical_bytes,
        "shard_count": len(actual_files),
        "shards": output_file_sizes,
        "readback_tensor_count": len(fingerprints),
        "readback_value_count": verified_values,
    }


def run(args: argparse.Namespace) -> int:
    if args.max_shard_size_gb <= 0:
        raise ValueError("--max-shard-size-gb must be positive")
    if args.verify_samples < 0:
        raise ValueError("--verify-samples cannot be negative")
    if args.cpu_threads is not None and args.cpu_threads <= 0:
        raise ValueError("--cpu-threads must be positive")

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    max_shard_bytes = int(args.max_shard_size_gb * 1024**3)
    plan = build_checkpoint_plan(
        input_dir,
        block_size_override=tuple(args.block_size) if args.block_size else None,
        tp_size_override=args.tp_size,
        layout_config=Path(args.layout_config) if args.layout_config else None,
        allow_config_override=args.allow_config_override,
        allow_metadata_override=args.allow_metadata_override,
        max_shard_bytes=max_shard_bytes,
    )

    print("=" * 72)
    print("FP8 checkpoint dequantization preflight")
    print("=" * 72)
    print(f"Input: {plan.input_dir}")
    if not plan.needs_dequantization:
        print("Dequantization gate: SKIP")
        print("No output was created because this checkpoint does not require dequantization.")
        return 0

    if torch is None or safe_open is None or save_file is None:
        raise RuntimeError(
            "CPU PyTorch and safetensors are required for dequantization; "
            "no NPU package is required"
        )
    if plan.fp8_pairs and not FP8_TORCH_DTYPES:
        raise RuntimeError("This CPU PyTorch build exposes no supported FP8 dtype")
    if plan.typed_ue8m0_pairs and E8M0_TORCH_DTYPE is None:
        raise RuntimeError(
            "This CPU PyTorch build exposes no torch.float8_e8m0fnu dtype"
        )
    if args.cpu_threads is not None:
        torch.set_num_threads(args.cpu_threads)

    input_resolved = input_dir.expanduser().resolve(strict=True)
    output_resolved = output_dir.expanduser().resolve(strict=False)
    if paths_overlap(input_resolved, output_resolved):
        raise ValueError(
            "Input and output directories must not be equal, ancestors, or descendants"
        )

    available_memory = available_memory_bytes()
    required_disk = required_output_disk_bytes(plan)
    available_disk = disk_free_bytes(output_resolved)
    print("Dequantization gate: REQUIRED")
    print(f"CPU threads: {torch.get_num_threads()}")
    print(f"Block size: {plan.block_size}")
    print(f"TP size for scale layout: {plan.tp_size}")
    print(f"FP8 pairs: {plan.fp8_pairs}")
    print(f"Packed FP4 pairs: {plan.fp4_pairs}")
    print(f"UE8M0 scale pairs: {plan.ue8m0_pairs}")
    print(f"U8-backed E8M0 scale pairs: {plan.u8_e8m0_pairs}")
    print(f"Cross-file pairs: {plan.cross_file_pairs}")
    if plan.warnings:
        print("Warnings:")
        for warning in plan.warnings:
            print(f"  - {warning}")
    print(f"Estimated peak memory: {human_bytes(plan.estimated_peak_memory_bytes)}")
    print(
        "Available memory: "
        + (human_bytes(available_memory) if available_memory is not None else "unverified")
    )
    print(f"Required output disk: {human_bytes(required_disk)}")
    print(f"Available output disk: {human_bytes(available_disk)}")
    if available_memory is not None and available_memory < plan.estimated_peak_memory_bytes:
        raise RuntimeError("Insufficient host memory for the planned streaming conversion")
    if available_disk < required_disk:
        raise RuntimeError("Insufficient disk space for the BF16 output")
    if args.dry_run:
        print("Dry run complete; no output was written.")
        return 0

    output_resolved = prepare_output_dir(input_resolved, output_resolved)
    writer = StreamingShardWriter(output_resolved, max_shard_bytes)
    verification_names = set(evenly_sample(sorted(plan.pairs), args.verify_samples))
    fingerprints: dict[str, list[tuple[int, int, int]]] = {}
    zero_scale_values = 0
    started = time.time()

    keys_by_file: dict[str, list[str]] = defaultdict(list)
    for name in plan.output_keys:
        keys_by_file[plan.weight_map[name]].append(name)

    print("Processing tensors with CPU-only streaming output")
    processed = 0
    for filename in sorted(keys_by_file):
        source_path = input_resolved / filename
        with safe_open(str(source_path), framework="pt", device="cpu") as source_handle:
            for name in sorted(keys_by_file[filename]):
                info = plan.tensors[name]
                expected_bytes = plan.output_nbytes(name)
                writer.prepare(expected_bytes)

                tensor = source_handle.get_tensor(name)
                validate_runtime_tensor(name, tensor, info)
                pair = plan.pairs.get(name)
                if pair is None:
                    output_tensor = tensor
                else:
                    scale_info = plan.tensors[pair.scale_name]
                    scale_file = plan.weight_map[pair.scale_name]
                    if scale_file == filename:
                        scale = source_handle.get_tensor(pair.scale_name)
                    else:
                        with safe_open(
                            str(input_resolved / scale_file), framework="pt", device="cpu"
                        ) as scale_handle:
                            scale = scale_handle.get_tensor(pair.scale_name)
                    validate_runtime_tensor(pair.scale_name, scale, scale_info)
                    zero_scale_values += validate_scale_values(
                        pair.scale_name, scale, pair.scale_format
                    )
                    output_tensor = dequantize_pair(tensor, scale, pair)
                    calculation_fingerprint = verify_calculation(
                        tensor, scale, output_tensor, pair
                    )
                    if name in verification_names:
                        fingerprints[name] = calculation_fingerprint
                    del scale

                writer.add(name, output_tensor)
                processed += 1
                if processed % 100 == 0 or processed == len(plan.output_keys):
                    print(f"  Processed {processed}/{len(plan.output_keys)} output tensors")
                if pair is not None:
                    del tensor
                    del output_tensor
                if processed % 100 == 0:
                    gc.collect()

    index = writer.finalize()
    if int(index["metadata"]["total_size"]) != plan.expected_output_tensor_bytes:
        raise ValueError(
            f"Writer byte count mismatch: got {index['metadata']['total_size']}, "
            f"expected {plan.expected_output_tensor_bytes}"
        )
    copied_files = copy_auxiliary_files(plan, output_resolved)
    validation = validate_output(plan, output_resolved, fingerprints)
    auxiliary_validation = validate_auxiliary_output(plan, output_resolved, copied_files)

    report = {
        **plan.summary(),
        "output_dir": str(output_resolved),
        "cpu_count": os.cpu_count(),
        "torch_cpu_threads": torch.get_num_threads(),
        "available_memory_bytes_at_start": available_memory,
        "available_disk_bytes_at_start": available_disk,
        "zero_scale_value_count": zero_scale_values,
        "copied_auxiliary_files": copied_files,
        "duration_seconds": round(time.time() - started, 3),
        "validation": validation,
        "auxiliary_validation": auxiliary_validation,
    }
    (output_resolved / REPORT_NAME).write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n"
    )
    (output_resolved / INCOMPLETE_MARKER).unlink()

    print("=" * 72)
    print("Dequantization and post-write validation passed")
    print(f"Output: {output_resolved}")
    print(f"Output tensors: {validation['tensor_count']}")
    print(f"Output shards: {validation['shard_count']}")
    print(f"Readback tensors: {validation['readback_tensor_count']}")
    print(f"Elapsed: {report['duration_seconds']:.3f} seconds")
    if zero_scale_values:
        print(f"WARNING: observed {zero_scale_values} zero scale values")
    return 0


def main() -> int:
    try:
        return run(parse_args())
    except CheckpointValidationError as exc:
        print("Dequantization gate: BLOCKED", file=sys.stderr)
        for error in exc.errors:
            print(f"ERROR: {error}", file=sys.stderr)
        for warning in exc.warnings:
            print(f"WARNING: {warning}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
