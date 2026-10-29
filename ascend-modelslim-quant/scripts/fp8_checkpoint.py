#!/usr/bin/env python3
"""Shared CPU-only inspection and planning for FP8 block checkpoints."""

from __future__ import annotations

import fnmatch
import json
import math
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

try:
    from safetensors import safe_open
except ImportError:  # pragma: no cover - exercised through the CLI error path
    safe_open = None


SCALE_SUFFIX = "_scale_inv"
UE8M0_SCALE_SUFFIX = ".scale"
FP8_DTYPES = {"F8_E4M3", "F8_E5M2", "F8_E4M3FN", "F8_E5M2FN"}
E4M3_DTYPES = {"F8_E4M3", "F8_E4M3FN"}
E8M0_DTYPES = {"F8_E8M0", "F8_E8M0FNU"}
FLOAT_DTYPES = {
    "F8_E4M3",
    "F8_E5M2",
    "F8_E4M3FN",
    "F8_E5M2FN",
    "F8_E8M0",
    "F8_E8M0FNU",
    "F16",
    "BF16",
    "F32",
    "F64",
}
DTYPE_BYTES = {
    "BOOL": 1,
    "U8": 1,
    "I8": 1,
    "F8_E4M3": 1,
    "F8_E5M2": 1,
    "F8_E4M3FN": 1,
    "F8_E5M2FN": 1,
    "F8_E8M0": 1,
    "F8_E8M0FNU": 1,
    "I16": 2,
    "U16": 2,
    "F16": 2,
    "BF16": 2,
    "I32": 4,
    "U32": 4,
    "F32": 4,
    "I64": 8,
    "U64": 8,
    "F64": 8,
}


class CheckpointValidationError(RuntimeError):
    """Raised when a checkpoint cannot be converted without guessing."""

    def __init__(self, errors: Iterable[str], warnings: Iterable[str] = ()) -> None:
        self.errors = tuple(errors)
        self.warnings = tuple(warnings)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class TensorInfo:
    name: str
    file: str
    shape: tuple[int, ...]
    dtype: str

    @property
    def numel(self) -> int:
        return math.prod(self.shape) if self.shape else 1

    @property
    def nbytes(self) -> int:
        return self.numel * dtype_nbytes(self.dtype)


@dataclass(frozen=True)
class AuxiliaryFileInfo:
    path: str
    size_bytes: int


@dataclass(frozen=True)
class LayoutRule:
    pattern: str
    row_splits: tuple[int, ...]


@dataclass(frozen=True)
class DequantPair:
    weight_name: str
    scale_name: str
    weight_format: str
    scale_format: str
    mode: str
    row_splits: tuple[int, ...]
    block_size: tuple[int, int]
    output_shape: tuple[int, int]


@dataclass(frozen=True)
class CheckpointPlan:
    input_dir: Path
    config: dict[str, Any]
    metadata: dict[str, Any]
    weight_map: dict[str, str]
    tensors: dict[str, TensorInfo]
    source_files: tuple[tuple[str, int], ...]
    auxiliary_files: tuple[AuxiliaryFileInfo, ...]
    excluded_source_files: tuple[str, ...]
    needs_dequantization: bool
    block_size: tuple[int, int] | None
    tp_size: int
    pairs: dict[str, DequantPair]
    scale_keys: frozenset[str]
    output_keys: tuple[str, ...]
    source_tensor_bytes: int
    expected_output_tensor_bytes: int
    estimated_peak_memory_bytes: int
    warnings: tuple[str, ...]

    @property
    def cross_file_pairs(self) -> int:
        return sum(
            self.weight_map[pair.weight_name] != self.weight_map[pair.scale_name]
            for pair in self.pairs.values()
        )

    @property
    def standard_pairs(self) -> int:
        return sum(pair.mode == "standard" for pair in self.pairs.values())

    @property
    def tp_aware_pairs(self) -> int:
        return sum(pair.mode == "tp_rows" for pair in self.pairs.values())

    @property
    def fp8_pairs(self) -> int:
        return sum(pair.weight_format == "fp8" for pair in self.pairs.values())

    @property
    def fp4_pairs(self) -> int:
        return sum(pair.weight_format == "fp4_e2m1_packed" for pair in self.pairs.values())

    @property
    def ue8m0_pairs(self) -> int:
        return sum(
            pair.scale_format in {"ue8m0", "e8m0_u8"}
            for pair in self.pairs.values()
        )

    @property
    def typed_ue8m0_pairs(self) -> int:
        return sum(pair.scale_format == "ue8m0" for pair in self.pairs.values())

    @property
    def u8_e8m0_pairs(self) -> int:
        return sum(pair.scale_format == "e8m0_u8" for pair in self.pairs.values())

    def output_shape(self, name: str) -> tuple[int, ...]:
        pair = self.pairs.get(name)
        return pair.output_shape if pair is not None else self.tensors[name].shape

    def output_nbytes(self, name: str) -> int:
        pair = self.pairs.get(name)
        if pair is not None:
            return math.prod(pair.output_shape) * 2
        return self.tensors[name].nbytes

    @property
    def auxiliary_bytes(self) -> int:
        return sum(item.size_bytes for item in self.auxiliary_files)

    def summary(self) -> dict[str, Any]:
        return {
            "input_dir": str(self.input_dir),
            "classification": (
                "fp8_dequant_required" if self.needs_dequantization else "direct_ptq_input"
            ),
            "source_file_count": len(self.source_files),
            "source_tensor_count": len(self.tensors),
            "source_tensor_bytes": self.source_tensor_bytes,
            "auxiliary_file_count": len(self.auxiliary_files),
            "auxiliary_file_bytes": self.auxiliary_bytes,
            "excluded_source_files": list(self.excluded_source_files),
            "output_tensor_count": len(self.output_keys),
            "expected_output_tensor_bytes": self.expected_output_tensor_bytes,
            "block_size": list(self.block_size) if self.block_size else None,
            "tp_size": self.tp_size,
            "dequant_pair_count": len(self.pairs),
            "fp8_pair_count": self.fp8_pairs,
            "fp4_pair_count": self.fp4_pairs,
            "ue8m0_pair_count": self.ue8m0_pairs,
            "typed_ue8m0_pair_count": self.typed_ue8m0_pairs,
            "u8_e8m0_pair_count": self.u8_e8m0_pairs,
            "standard_pair_count": self.standard_pairs,
            "tp_aware_pair_count": self.tp_aware_pairs,
            "cross_file_pair_count": self.cross_file_pairs,
            "scale_tensor_count": len(self.scale_keys),
            "estimated_peak_memory_bytes": self.estimated_peak_memory_bytes,
            "warnings": list(self.warnings),
        }


def required_output_disk_bytes(plan: CheckpointPlan) -> int:
    """Include output tensors, copied assets, config/index/report, and serialization slack."""
    config_path = plan.input_dir / "config.json"
    config_bytes = config_path.stat().st_size if config_path.exists() else 0
    base_bytes = plan.expected_output_tensor_bytes + plan.auxiliary_bytes + config_bytes
    overhead = max(1024**2, math.ceil(base_bytes * 0.05))
    return base_bytes + overhead


def dtype_nbytes(dtype: str) -> int:
    try:
        return DTYPE_BYTES[dtype]
    except KeyError as exc:
        raise ValueError(f"Unsupported safetensors dtype: {dtype}") from exc


def human_bytes(value: int) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.2f} {unit}"
        amount /= 1024
    return f"{amount:.2f} PiB"


def available_memory_bytes() -> int | None:
    candidates: list[int] = []
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                candidates.append(int(line.split()[1]) * 1024)
                break
    if not candidates:
        try:
            pages = os.sysconf("SC_AVPHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
        except (AttributeError, OSError, ValueError):
            pass
        else:
            candidates.append(int(pages * page_size))

    cgroup_v2_max = Path("/sys/fs/cgroup/memory.max")
    cgroup_v2_current = Path("/sys/fs/cgroup/memory.current")
    if cgroup_v2_max.exists() and cgroup_v2_current.exists():
        try:
            limit_text = cgroup_v2_max.read_text().strip()
            if limit_text != "max":
                limit = int(limit_text)
                current = int(cgroup_v2_current.read_text().strip())
                candidates.append(max(0, limit - current))
        except (OSError, ValueError):
            pass

    cgroup_v1_limit = Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    cgroup_v1_usage = Path("/sys/fs/cgroup/memory/memory.usage_in_bytes")
    if cgroup_v1_limit.exists() and cgroup_v1_usage.exists():
        try:
            limit = int(cgroup_v1_limit.read_text().strip())
            usage = int(cgroup_v1_usage.read_text().strip())
            if limit < 1 << 60:
                candidates.append(max(0, limit - usage))
        except (OSError, ValueError):
            pass

    return min(candidates) if candidates else None


def disk_free_bytes(path: Path) -> int:
    candidate = path.expanduser().resolve(strict=False)
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return shutil.disk_usage(candidate).free


def paths_overlap(first: Path, second: Path) -> bool:
    first_resolved = first.expanduser().resolve(strict=False)
    second_resolved = second.expanduser().resolve(strict=False)
    return (
        first_resolved == second_resolved
        or first_resolved in second_resolved.parents
        or second_resolved in first_resolved.parents
    )


def load_layout_rules(path: Path | None) -> tuple[LayoutRule, ...]:
    if path is None:
        return ()
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise CheckpointValidationError([f"Cannot read layout config {path}: {exc}"]) from exc

    rules_data = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(rules_data, list):
        raise CheckpointValidationError(
            [f"Layout config {path} must contain a top-level 'rules' list"]
        )

    rules: list[LayoutRule] = []
    errors: list[str] = []
    for index, item in enumerate(rules_data):
        if not isinstance(item, dict):
            errors.append(f"Layout rule {index} must be an object")
            continue
        pattern = item.get("pattern")
        row_splits = item.get("row_splits")
        if not isinstance(pattern, str) or not pattern:
            errors.append(f"Layout rule {index} has no valid pattern")
            continue
        if (
            not isinstance(row_splits, list)
            or not row_splits
            or not all(isinstance(value, int) and value > 0 for value in row_splits)
        ):
            errors.append(f"Layout rule {index} has invalid row_splits")
            continue
        rules.append(LayoutRule(pattern=pattern, row_splits=tuple(row_splits)))

    if errors:
        raise CheckpointValidationError(errors)
    return tuple(rules)


def _read_json(path: Path, required: bool = False) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise CheckpointValidationError([f"Required file is missing: {path}"])
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise CheckpointValidationError([f"Cannot parse {path}: {exc}"]) from exc
    if not isinstance(data, dict):
        raise CheckpointValidationError([f"Expected a JSON object in {path}"])
    return data


def _scan_safetensors(
    input_dir: Path,
) -> tuple[dict[str, TensorInfo], tuple[tuple[str, int], ...], list[str]]:
    if safe_open is None:
        raise CheckpointValidationError(
            ["safetensors is required for checkpoint inspection; no NPU package is required"]
        )

    files = sorted(input_dir.glob("*.safetensors"))
    if not files:
        raise CheckpointValidationError([f"No .safetensors files found in {input_dir}"])

    tensors: dict[str, TensorInfo] = {}
    errors: list[str] = []
    source_files: list[tuple[str, int]] = []
    for path in files:
        source_files.append((path.name, path.stat().st_size))
        try:
            with safe_open(str(path), framework="numpy", device="cpu") as handle:
                for name in handle.keys():
                    if name in tensors:
                        errors.append(
                            f"Duplicate tensor key {name!r} in {tensors[name].file} and {path.name}"
                        )
                        continue
                    tensor_slice = handle.get_slice(name)
                    dtype = str(tensor_slice.get_dtype())
                    shape = tuple(int(value) for value in tensor_slice.get_shape())
                    try:
                        dtype_nbytes(dtype)
                    except ValueError as exc:
                        errors.append(f"{path.name}:{name}: {exc}")
                        continue
                    tensors[name] = TensorInfo(
                        name=name,
                        file=path.name,
                        shape=shape,
                        dtype=dtype,
                    )
        except Exception as exc:  # safetensors exposes several backend exceptions
            errors.append(f"Cannot open safetensors header {path}: {exc}")

    return tensors, tuple(source_files), errors


def _inspect_auxiliary_safetensors(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        with safe_open(str(path), framework="numpy", device="cpu") as handle:
            for name in handle.keys():
                tensor_slice = handle.get_slice(name)
                dtype = str(tensor_slice.get_dtype())
                if (
                    dtype in FP8_DTYPES
                    or dtype in E8M0_DTYPES
                    or name.endswith(SCALE_SUFFIX)
                ):
                    errors.append(
                        f"Nested safetensors asset {path} contains quantized tensor {name!r} "
                        f"({dtype}); nested quantized assets require an explicit adapter"
                    )
    except Exception as exc:
        errors.append(f"Cannot open nested safetensors asset {path}: {exc}")
    return errors


def _is_generated_or_quant_metadata(path: Path) -> bool:
    name = path.name.lower()
    return name in {
        ".dequantization_incomplete",
        "analysis.json",
        "dequantization_report.json",
        "quant_config.json",
        "quantization_config.json",
        "quantize_config.json",
    }


def _discover_auxiliary_files(
    input_dir: Path,
    source_files: tuple[tuple[str, int], ...],
) -> tuple[tuple[AuxiliaryFileInfo, ...], tuple[str, ...], list[str], list[str]]:
    model_files = {name for name, _ in source_files}
    control_files = {"config.json", "model.safetensors.index.json"}
    weight_suffixes = {".bin", ".ckpt", ".pt", ".pth"}
    excluded_directories = {".cache", ".git", "__pycache__"}
    auxiliary: list[AuxiliaryFileInfo] = []
    excluded: list[str] = []
    warnings: list[str] = []
    errors: list[str] = []

    for path in sorted(input_dir.rglob("*")):
        relative = path.relative_to(input_dir)
        relative_text = relative.as_posix()
        if any(part in excluded_directories for part in relative.parts):
            continue
        if path.is_symlink():
            errors.append(
                f"Source contains symlink {relative_text!r}; resolve it into a regular file "
                "before conversion so file integrity can be verified"
            )
            continue
        if not path.is_file():
            continue
        if relative_text in model_files or relative_text in control_files:
            continue
        if _is_generated_or_quant_metadata(relative):
            excluded.append(relative_text)
            warnings.append(f"Excluding stale source quantization/report file: {relative_text}")
            continue
        if path.suffix.lower() in weight_suffixes:
            errors.append(
                f"Unindexed weight-like file {relative_text!r} cannot be validated or copied "
                "generically; convert it to indexed safetensors or provide an adapter"
            )
            continue
        if path.suffix.lower() == ".safetensors":
            errors.extend(_inspect_auxiliary_safetensors(path))
        auxiliary.append(
            AuxiliaryFileInfo(path=relative_text, size_bytes=path.stat().st_size)
        )

    return tuple(auxiliary), tuple(excluded), warnings, errors


def _load_weight_map(
    input_dir: Path,
    tensors: dict[str, TensorInfo],
) -> tuple[dict[str, str], dict[str, Any], list[str], list[str]]:
    index_path = input_dir / "model.safetensors.index.json"
    warnings: list[str] = []
    errors: list[str] = []

    if not index_path.exists():
        warnings.append(
            "model.safetensors.index.json is absent; the weight map was rebuilt from file headers"
        )
        return (
            {name: info.file for name, info in tensors.items()},
            {},
            warnings,
            errors,
        )

    index = _read_json(index_path, required=True)
    metadata = index.get("metadata", {})
    weight_map = index.get("weight_map")
    if not isinstance(metadata, dict):
        errors.append("Index metadata must be an object")
        metadata = {}
    if not isinstance(weight_map, dict):
        errors.append("Index weight_map must be an object")
        return {}, metadata, warnings, errors

    normalized: dict[str, str] = {}
    for name, filename in weight_map.items():
        if not isinstance(name, str) or not isinstance(filename, str):
            errors.append("Index weight_map entries must map string tensor names to filenames")
            continue
        normalized[name] = filename

    indexed_keys = set(normalized)
    actual_keys = set(tensors)
    for name in sorted(indexed_keys - actual_keys):
        errors.append(f"Index references missing tensor {name!r} in {normalized[name]}")
    for name in sorted(actual_keys - indexed_keys):
        errors.append(f"Tensor {name!r} in {tensors[name].file} is not listed in the index")
    for name in sorted(indexed_keys & actual_keys):
        if normalized[name] != tensors[name].file:
            errors.append(
                f"Index maps {name!r} to {normalized[name]}, but the tensor is in "
                f"{tensors[name].file}"
            )

    return normalized, metadata, warnings, errors


def _flatten_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, nested in value.items():
            yield str(key)
            yield from _flatten_strings(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            yield from _flatten_strings(nested)


def _quantization_configs(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        for key, nested in value.items():
            if key == "quantization_config" and isinstance(nested, dict):
                yield nested
            yield from _quantization_configs(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            yield from _quantization_configs(nested)


def is_fp8_quantization_config(config: dict[str, Any]) -> bool:
    text = " ".join(_flatten_strings(config)).lower()
    if "fp8" in text or "float8" in text or "e4m3" in text or "e5m2" in text:
        return True
    bit_value = config.get("num_bits", config.get("bits", config.get("weight_bits")))
    try:
        parsed_bits = int(bit_value)
    except (TypeError, ValueError):
        return False
    return parsed_bits == 8 and "float" in text


def _quantization_bit_values(value: Any) -> Iterable[int]:
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).lower() in {"bits", "num_bits", "weight_bits", "w_bit"}:
                try:
                    yield int(nested)
                except (TypeError, ValueError):
                    pass
            yield from _quantization_bit_values(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            yield from _quantization_bit_values(nested)


def is_explicit_non_fp8_quantization_config(config: dict[str, Any]) -> bool:
    if not config or is_fp8_quantization_config(config):
        return False
    text = " ".join(_flatten_strings(config)).lower()
    markers = (
        "gptq",
        "awq",
        "bitsandbytes",
        "bnb",
        "hqq",
        "gguf",
        "int4",
        "int8",
        "integer",
        "w4a",
        "w8a",
        "modelslim",
    )
    bit_values = tuple(_quantization_bit_values(config))
    return any(marker in text for marker in markers) or any(bits != 8 for bits in bit_values)


def config_has_quantization(config: dict[str, Any]) -> bool:
    return any(bool(item) for item in _quantization_configs(config))


def config_indicates_fp8(config: dict[str, Any]) -> bool:
    return any(is_fp8_quantization_config(item) for item in _quantization_configs(config))


def non_fp8_quantization_configs(config: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    return tuple(
        item
        for item in _quantization_configs(config)
        if is_explicit_non_fp8_quantization_config(item)
    )


def _config_string_values(value: Any, target_key: str) -> set[str]:
    result: set[str] = set()
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).lower() == target_key and isinstance(nested, str):
                result.add(nested.lower())
            result.update(_config_string_values(nested, target_key))
    elif isinstance(value, (list, tuple)):
        for nested in value:
            result.update(_config_string_values(nested, target_key))
    return result


def config_declares_ue8m0(config: dict[str, Any]) -> bool:
    return bool(_config_string_values(config, "scale_fmt") & {"ue8m0", "e8m0"})


def config_declares_mxfp8(config: dict[str, Any]) -> bool:
    return bool(_config_string_values(config, "quant_method") & {"mxfp8"})


def config_declares_packed_fp4(config: dict[str, Any]) -> bool:
    return bool(
        _config_string_values(config, "expert_dtype")
        & {"fp4", "float4", "e2m1", "float4_e2m1fn_x2"}
    )


def _config_block_sizes(config: dict[str, Any]) -> set[tuple[int, int]]:
    result: set[tuple[int, int]] = set()
    for quant_config in _quantization_configs(config):
        value = quant_config.get("weight_block_size", quant_config.get("block_size"))
        if (
            isinstance(value, (list, tuple))
            and len(value) == 2
            and all(isinstance(item, int) and item > 0 for item in value)
        ):
            result.add((int(value[0]), int(value[1])))
    return result


def _resolve_block_size(
    config: dict[str, Any],
    override: tuple[int, int] | None,
    allow_config_override: bool,
) -> tuple[tuple[int, int] | None, list[str], list[str]]:
    configured_values = _config_block_sizes(config)
    configured = next(iter(configured_values)) if len(configured_values) == 1 else None
    warnings: list[str] = []
    errors: list[str] = []
    if len(configured_values) > 1:
        errors.append(
            f"Conflicting FP8 block sizes in config.json: {sorted(configured_values)}"
        )
    if override is not None and (len(override) != 2 or any(value <= 0 for value in override)):
        errors.append(f"Invalid block size override: {override}")
        return None, warnings, errors
    if configured and override and configured != override:
        if allow_config_override:
            warnings.append(
                f"Using block size override {override} instead of config value {configured}"
            )
        else:
            errors.append(
                f"Block size override {override} conflicts with config value {configured}; "
                "use --allow-config-override only after verifying the checkpoint layout"
            )
    chosen = override or configured
    if chosen is None:
        errors.append(
            "Cannot determine FP8 block size from config.json; provide --block-size "
            "after inspection"
        )
    return chosen, warnings, errors


def _metadata_tp_size(metadata: dict[str, Any]) -> int | None:
    value = metadata.get("tp_size")
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _resolve_tp_size(
    metadata: dict[str, Any],
    override: int | None,
    allow_metadata_override: bool,
) -> tuple[int, list[str], list[str]]:
    configured = _metadata_tp_size(metadata)
    warnings: list[str] = []
    errors: list[str] = []
    if override is not None and override <= 0:
        errors.append(f"Invalid TP size override: {override}")
    if configured and override and configured != override:
        if allow_metadata_override:
            warnings.append(
                f"Using TP size override {override} instead of metadata value {configured}"
            )
        else:
            errors.append(
                f"TP size override {override} conflicts with metadata value {configured}; "
                "use --allow-metadata-override only after verifying tensor layouts"
            )
    return override or configured or 1, warnings, errors


def _match_layout_rule(name: str, rules: tuple[LayoutRule, ...]) -> LayoutRule | None:
    matches = [rule for rule in rules if fnmatch.fnmatchcase(name, rule.pattern)]
    if len(matches) > 1:
        patterns = ", ".join(rule.pattern for rule in matches)
        raise CheckpointValidationError(
            [f"Multiple layout rules match {name!r}: {patterns}; make the rules unambiguous"]
        )
    return matches[0] if matches else None


def _plan_fp8_pair(
    weight: TensorInfo,
    scale: TensorInfo,
    block_size: tuple[int, int],
    tp_size: int,
    layout_rules: tuple[LayoutRule, ...],
    scale_format: str,
) -> DequantPair:
    if len(weight.shape) != 2:
        raise CheckpointValidationError(
            [
                f"FP8 tensor {weight.name!r} is {len(weight.shape)}D; "
                "only 2D block weights are supported"
            ]
        )
    if len(scale.shape) != 2:
        raise CheckpointValidationError(
            [f"Scale tensor {scale.name!r} is {len(scale.shape)}D; expected a 2D block scale"]
        )
    if scale_format == "ue8m0":
        if scale.dtype not in E8M0_DTYPES:
            raise CheckpointValidationError(
                [f"UE8M0 scale tensor {scale.name!r} has unsupported dtype {scale.dtype}"]
            )
    elif scale_format == "e8m0_u8":
        if weight.dtype not in E4M3_DTYPES:
            raise CheckpointValidationError(
                [
                    f"U8-backed E8M0 weight {weight.name!r} must use E4M3, "
                    f"got {weight.dtype}"
                ]
            )
        if scale.dtype != "U8":
            raise CheckpointValidationError(
                [
                    f"U8-backed E8M0 scale tensor {scale.name!r} must use U8, "
                    f"got {scale.dtype}"
                ]
            )
    elif scale.dtype not in FLOAT_DTYPES or scale.dtype in FP8_DTYPES | E8M0_DTYPES:
        raise CheckpointValidationError(
            [f"Inverse-scale tensor {scale.name!r} has unsupported dtype {scale.dtype}"]
        )

    block_n, block_k = block_size
    rows, columns = weight.shape
    expected_columns = math.ceil(columns / block_k)
    if scale.shape[1] != expected_columns:
        raise CheckpointValidationError(
            [
                f"Column-scale mismatch for {weight.name!r}: weight={weight.shape}, "
                f"scale={scale.shape}, expected scale columns={expected_columns}"
            ]
        )

    expected_rows = math.ceil(rows / block_n)
    if scale.shape[0] == expected_rows:
        return DequantPair(
            weight_name=weight.name,
            scale_name=scale.name,
            weight_format="fp8",
            scale_format=scale_format,
            mode="standard",
            row_splits=(rows,),
            block_size=block_size,
            output_shape=weight.shape,
        )

    rule = _match_layout_rule(weight.name, layout_rules)
    if rule is not None:
        row_splits = rule.row_splits
        if sum(row_splits) != rows:
            raise CheckpointValidationError(
                [
                    f"Layout rule {rule.pattern!r} rows sum to {sum(row_splits)}, "
                    f"but {weight.name!r} has {rows} rows"
                ]
            )
        if len(row_splits) != tp_size:
            raise CheckpointValidationError(
                [
                    f"Layout rule {rule.pattern!r} has {len(row_splits)} row splits, "
                    f"but TP size is {tp_size}"
                ]
            )
    else:
        if tp_size <= 1:
            raise CheckpointValidationError(
                [
                    f"Scale rows do not match {weight.name!r} and no TP layout is available: "
                    f"weight={weight.shape}, scale={scale.shape}"
                ]
            )
        if rows % tp_size != 0:
            raise CheckpointValidationError(
                [
                    f"Cannot infer equal TP row splits for {weight.name!r}: {rows} rows are not "
                    f"divisible by TP size {tp_size}; provide a verified --layout-config"
                ]
            )
        row_splits = (rows // tp_size,) * tp_size

    expected_tp_scale_rows = sum(math.ceil(size / block_n) for size in row_splits)
    if scale.shape[0] != expected_tp_scale_rows:
        raise CheckpointValidationError(
            [
                f"TP scale-row mismatch for {weight.name!r}: scale rows={scale.shape[0]}, "
                f"expected={expected_tp_scale_rows} from row_splits={list(row_splits)}"
            ]
        )

    return DequantPair(
        weight_name=weight.name,
        scale_name=scale.name,
        weight_format="fp8",
        scale_format=scale_format,
        mode="tp_rows",
        row_splits=tuple(row_splits),
        block_size=block_size,
        output_shape=weight.shape,
    )


def _plan_fp4_pair(weight: TensorInfo, scale: TensorInfo) -> DequantPair:
    if weight.dtype != "I8" or len(weight.shape) != 2:
        raise CheckpointValidationError(
            [
                f"Packed FP4 tensor {weight.name!r} must be a 2D I8 tensor, "
                f"got {weight.dtype} {weight.shape}"
            ]
        )
    if scale.dtype not in E8M0_DTYPES or len(scale.shape) != 2:
        raise CheckpointValidationError(
            [
                f"Packed FP4 scale {scale.name!r} must be a 2D UE8M0 tensor, "
                f"got {scale.dtype} {scale.shape}"
            ]
        )
    rows, packed_columns = weight.shape
    logical_columns = packed_columns * 2
    expected_scale_shape = (rows, math.ceil(logical_columns / 32))
    if scale.shape != expected_scale_shape:
        raise CheckpointValidationError(
            [
                f"Packed FP4 scale mismatch for {weight.name!r}: weight={weight.shape} "
                f"(logical shape={(rows, logical_columns)}), scale={scale.shape}, "
                f"expected={expected_scale_shape}"
            ]
        )
    return DequantPair(
        weight_name=weight.name,
        scale_name=scale.name,
        weight_format="fp4_e2m1_packed",
        scale_format="ue8m0",
        mode="row_groups",
        row_splits=(rows,),
        block_size=(1, 32),
        output_shape=(rows, logical_columns),
    )


def _estimate_peak_memory(
    tensors: dict[str, TensorInfo],
    pairs: dict[str, DequantPair],
    output_keys: tuple[str, ...],
    block_size: tuple[int, int] | None,
    max_shard_bytes: int,
) -> int:
    peak = max_shard_bytes
    for name in output_keys:
        info = tensors[name]
        pair = pairs.get(name)
        if pair is None:
            peak = max(peak, max(max_shard_bytes, info.nbytes))
            continue
        scale = tensors[pair.scale_name]
        output_bytes = math.prod(pair.output_shape) * 2
        if pair.weight_format == "fp4_e2m1_packed":
            row_workspace = min(128, pair.output_shape[0]) * pair.output_shape[1] * 8
        else:
            block_n = pair.block_size[0]
            row_workspace = min(block_n, info.shape[0]) * info.shape[1] * 2
        working_set = (
            max(max_shard_bytes, output_bytes)
            + info.nbytes
            + scale.nbytes
            + row_workspace
        )
        peak = max(peak, working_set)
    return math.ceil(peak * 1.25)


def build_checkpoint_plan(
    input_dir: Path,
    *,
    block_size_override: tuple[int, int] | None = None,
    tp_size_override: int | None = None,
    layout_config: Path | None = None,
    allow_config_override: bool = False,
    allow_metadata_override: bool = False,
    max_shard_bytes: int = 5 * 1024**3,
) -> CheckpointPlan:
    input_dir = input_dir.expanduser().resolve(strict=False)
    if not input_dir.is_dir():
        raise CheckpointValidationError([f"Input directory is not readable: {input_dir}"])
    if max_shard_bytes <= 0:
        raise CheckpointValidationError(["max_shard_bytes must be positive"])

    config = _read_json(input_dir / "config.json", required=True)
    tensors, source_files, scan_errors = _scan_safetensors(input_dir)
    weight_map, metadata, warnings, index_errors = _load_weight_map(input_dir, tensors)
    errors = [*scan_errors, *index_errors]

    fp8_names = sorted(name for name, info in tensors.items() if info.dtype in FP8_DTYPES)
    inverse_scale_names = {
        name for name in tensors if name.endswith(SCALE_SUFFIX)
    }
    ue8m0_scale_names = {
        name for name, info in tensors.items() if info.dtype in E8M0_DTYPES
    }
    fp8_from_config = config_indicates_fp8(config)
    quantized_from_config = config_has_quantization(config)
    non_fp8_configs = non_fp8_quantization_configs(config)
    ue8m0_declared = config_declares_ue8m0(config)
    mxfp8_declared = config_declares_mxfp8(config)
    packed_fp4_declared = config_declares_packed_fp4(config)
    packed_fp4_names = sorted(
        name
        for name, info in tensors.items()
        if packed_fp4_declared and info.dtype == "I8" and name.endswith(".weight")
    )
    modelslim_markers = sorted(
        path.name for path in input_dir.glob("quant_model_description*.json")
    )
    modelslim_markers.extend(
        path.name for path in input_dir.glob("quant_model_weight*.safetensors")
    )
    if modelslim_markers:
        errors.append(
            "ModelSlim output markers were found; do not recursively dequantize or "
            "quantize this directory: "
            + ", ".join(modelslim_markers[:5])
        )

    has_quantized_tensor_evidence = bool(
        fp8_names or inverse_scale_names or ue8m0_scale_names or packed_fp4_names
    )
    if not has_quantized_tensor_evidence:
        if inverse_scale_names:
            errors.append(
                f"Found {len(inverse_scale_names)} inverse-scale tensors but no FP8 tensors; "
                "checkpoint is inconsistent"
            )
        if fp8_from_config:
            errors.append(
                "config.json declares FP8 quantization but tensor headers contain no FP8 tensors; "
                "do not run dequantization until the metadata conflict is resolved"
            )
        elif quantized_from_config:
            errors.append(
                "config.json declares a non-FP8 quantized checkpoint; it is not a direct PTQ input"
            )
        if errors:
            raise CheckpointValidationError(errors, warnings)
        output_keys = tuple(sorted(tensors))
        source_bytes = sum(info.nbytes for info in tensors.values())
        return CheckpointPlan(
            input_dir=input_dir,
            config=config,
            metadata=metadata,
            weight_map=weight_map,
            tensors=tensors,
            source_files=source_files,
            auxiliary_files=(),
            excluded_source_files=(),
            needs_dequantization=False,
            block_size=None,
            tp_size=1,
            pairs={},
            scale_keys=frozenset(),
            output_keys=output_keys,
            source_tensor_bytes=source_bytes,
            expected_output_tensor_bytes=source_bytes,
            estimated_peak_memory_bytes=0,
            warnings=tuple(warnings),
        )

    auxiliary_files, excluded_files, auxiliary_warnings, auxiliary_errors = (
        _discover_auxiliary_files(input_dir, source_files)
    )
    warnings.extend(auxiliary_warnings)
    errors.extend(auxiliary_errors)

    if fp8_names:
        block_size, block_warnings, block_errors = _resolve_block_size(
            config, block_size_override, allow_config_override
        )
        tp_size, tp_warnings, tp_errors = _resolve_tp_size(
            metadata, tp_size_override, allow_metadata_override
        )
    else:
        block_size, block_warnings, block_errors = None, [], []
        tp_size, tp_warnings, tp_errors = 1, [], []
    warnings.extend(block_warnings)
    warnings.extend(tp_warnings)
    errors.extend(block_errors)
    errors.extend(tp_errors)
    if non_fp8_configs and fp8_names:
        errors.append(
            "config.json mixes FP8 tensors with one or more non-FP8 quantization_config "
            "objects; generic dequantization would corrupt component metadata"
        )
    if not fp8_from_config:
        warnings.append(
            "FP8 tensors were detected from safetensors headers, but config.json does not "
            "clearly declare FP8; conversion relies on the proven tensor/scale contract"
        )

    layout_rules = load_layout_rules(layout_config)
    pairs: dict[str, DequantPair] = {}
    if block_size is not None:
        for name in fp8_names:
            weight = tensors[name]
            if not name.endswith(".weight"):
                errors.append(
                    f"FP8 tensor {name!r} is not a .weight tensor; automatic conversion "
                    "is unsupported"
                )
                continue
            inverse_scale_name = f"{name}{SCALE_SUFFIX}"
            ue8m0_scale_name = f"{name[:-len('.weight')]}{UE8M0_SCALE_SUFFIX}"
            present_scales = [
                scale_name
                for scale_name in (inverse_scale_name, ue8m0_scale_name)
                if scale_name in tensors
            ]
            if len(present_scales) != 1:
                errors.append(
                    f"FP8 weight {name!r} must have exactly one scale tensor; "
                    f"found={present_scales}, expected one of "
                    f"{inverse_scale_name!r} or {ue8m0_scale_name!r}"
                )
                continue
            scale_name = present_scales[0]
            scale = tensors[scale_name]
            if scale_name == ue8m0_scale_name and scale.dtype == "U8":
                scale_format = "e8m0_u8"
            elif scale_name == ue8m0_scale_name:
                scale_format = "ue8m0"
            elif scale.dtype == "U8":
                scale_format = "e8m0_u8"
            elif mxfp8_declared and scale.dtype in E8M0_DTYPES:
                scale_format = "ue8m0"
            else:
                scale_format = "inverse_scale"
            direct_e8m0 = scale_format in {"ue8m0", "e8m0_u8"}
            if direct_e8m0 and scale_name == ue8m0_scale_name and not ue8m0_declared:
                errors.append(
                    f"FP8 weight {name!r} uses UE8M0 scale {scale_name!r}, but config.json "
                    "does not explicitly declare scale_fmt=ue8m0"
                )
                continue
            if direct_e8m0 and scale_name == inverse_scale_name and not mxfp8_declared:
                errors.append(
                    f"FP8 weight {name!r} uses E8M0 codes in {scale_name!r}, but "
                    "config.json does not explicitly declare quant_method=mxfp8"
                )
                continue
            if mxfp8_declared and not direct_e8m0:
                errors.append(
                    f"MXFP8 weight {name!r} requires an E8M0 {inverse_scale_name!r} scale, "
                    f"got {scale.dtype} {scale_name!r}"
                )
                continue
            if mxfp8_declared and block_size != (1, 32):
                errors.append(
                    f"MXFP8 weight {name!r} requires block size (1, 32), "
                    f"got {block_size}"
                )
                continue
            try:
                pairs[name] = _plan_fp8_pair(
                    weight,
                    scale,
                    block_size,
                    tp_size,
                    layout_rules,
                    scale_format,
                )
            except CheckpointValidationError as exc:
                errors.extend(exc.errors)

    for name in packed_fp4_names:
        scale_name = f"{name[:-len('.weight')]}{UE8M0_SCALE_SUFFIX}"
        scale = tensors.get(scale_name)
        if scale is None:
            errors.append(f"Missing UE8M0 scale {scale_name!r} for packed FP4 weight {name!r}")
            continue
        if not ue8m0_declared:
            errors.append(
                f"Packed FP4 weight {name!r} requires config.json scale_fmt=ue8m0"
            )
            continue
        try:
            pairs[name] = _plan_fp4_pair(tensors[name], scale)
        except CheckpointValidationError as exc:
            errors.extend(exc.errors)

    paired_scale_names = {pair.scale_name for pair in pairs.values()}
    for scale_name in sorted(inverse_scale_names):
        weight_name = scale_name[: -len(SCALE_SUFFIX)]
        weight = tensors.get(weight_name)
        if weight is None:
            errors.append(f"Orphan scale tensor {scale_name!r} has no base weight")
        elif weight.dtype not in FP8_DTYPES:
            errors.append(
                f"Scale tensor {scale_name!r} points to non-FP8 weight dtype {weight.dtype}"
            )

    for scale_name in sorted(ue8m0_scale_names):
        if not scale_name.endswith(UE8M0_SCALE_SUFFIX):
            errors.append(
                f"UE8M0 tensor {scale_name!r} is not a .scale tensor; its role is ambiguous"
            )
            continue
        weight_name = f"{scale_name[:-len(UE8M0_SCALE_SUFFIX)]}.weight"
        weight = tensors.get(weight_name)
        if weight is None:
            errors.append(f"Orphan UE8M0 scale tensor {scale_name!r} has no base weight")
        elif weight.dtype == "I8" and not packed_fp4_declared:
            errors.append(
                f"UE8M0 scale {scale_name!r} points to I8 weight {weight_name!r}, but "
                "config.json does not explicitly declare expert_dtype=fp4"
            )
        elif weight.dtype not in FP8_DTYPES and weight.dtype != "I8":
            errors.append(
                f"UE8M0 scale {scale_name!r} points to unsupported weight dtype {weight.dtype}"
            )
        elif scale_name not in paired_scale_names:
            errors.append(
                f"UE8M0 scale {scale_name!r} has no proven dequantization pair"
            )

    planned_fp8 = sum(pair.weight_format == "fp8" for pair in pairs.values())
    planned_fp4 = sum(pair.weight_format == "fp4_e2m1_packed" for pair in pairs.values())
    if planned_fp8 != len(fp8_names):
        errors.append(
            f"Only {planned_fp8} of {len(fp8_names)} FP8 tensors have a proven "
            "dequantization plan"
        )
    if planned_fp4 != len(packed_fp4_names):
        errors.append(
            f"Only {planned_fp4} of {len(packed_fp4_names)} packed FP4 tensors have a "
            "proven dequantization plan"
        )
    if errors:
        raise CheckpointValidationError(errors, warnings)

    scale_keys = frozenset(paired_scale_names)
    output_keys = tuple(sorted(set(tensors) - set(scale_keys)))
    source_bytes = sum(info.nbytes for info in tensors.values())
    expected_output_bytes = 0
    for name in output_keys:
        info = tensors[name]
        pair = pairs.get(name)
        expected_output_bytes += (
            math.prod(pair.output_shape) * 2 if pair is not None else info.nbytes
        )

    peak_memory = _estimate_peak_memory(
        tensors,
        pairs,
        output_keys,
        block_size,
        max_shard_bytes,
    )
    return CheckpointPlan(
        input_dir=input_dir,
        config=config,
        metadata=metadata,
        weight_map=weight_map,
        tensors=tensors,
        source_files=source_files,
        auxiliary_files=auxiliary_files,
        excluded_source_files=excluded_files,
        needs_dequantization=True,
        block_size=block_size,
        tp_size=tp_size,
        pairs=pairs,
        scale_keys=scale_keys,
        output_keys=output_keys,
        source_tensor_bytes=source_bytes,
        expected_output_tensor_bytes=expected_output_bytes,
        estimated_peak_memory_bytes=peak_memory,
        warnings=tuple(warnings),
    )
