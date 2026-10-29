#!/usr/bin/env python3
"""AclNN 算子测试编排器：数据生成 → C++ 执行 → 精度验证。"""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import numpy as np

# ============ Agent 填写区 ============
def reference_impl(inputs: dict, attrs: dict) -> dict:
    """NumPy 参考实现。inputs/attrs 键名对应 test_config.json 中的定义。
    使用 float32 计算以保证数值稳定性，返回值无需手动转 dtype。
    示例（AddCustom）：
        x = inputs["x"].astype(np.float32)
        y = inputs["y"].astype(np.float32)
        return {"z": x + y}
    """
    raise NotImplementedError("Agent 须填写参考实现")
# ============ Agent 填写区结束 ============

DTYPE_MAP = {
    "float16": np.float16,
    "float32": np.float32,
    "hifloat32": np.float32,
    "int32": np.int32,
    "int16": np.int16,
    "int64": np.int64,
    "int8": np.int8,
    "uint8": np.uint8,
    "uint16": np.uint16,
    "uint32": np.uint32,
    "uint64": np.uint64,
    "bool": np.bool_,
}

STORAGE_DTYPE_MAP = {
    **DTYPE_MAP,
    "bfloat16": np.uint16,
}
# float8_e4m3 需要项目按 CANN/框架的实际编码补充打包/解包逻辑。

# 精度阈值（CANN 社区标准）：MERE/MARE 都必须 ≤ dtype 阈值
# 标准出处：CANN 官方 "浮点计算类算子精度验证（社区标准）"
# MARE = max(|a-g| / (|g| + 1e-7))
# MERE = mean(|a-g| / (|g| + 1e-7))
THRESHOLD = {
    "float16":     2 ** -10,   # ≈ 9.77e-4
    "float32":     2 ** -13,   # ≈ 1.22e-4
    "bfloat16":    2 ** -7,    # ≈ 7.81e-3
    "hifloat32":   2 ** -11,   # ≈ 4.88e-4
    "float8_e4m3": 2 ** -3,    # ≈ 0.125
}
INT_DTYPES = ("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64", "bool")
REQUIRED_SHAPE_CLASSES = [
    "tiny/small",
    "medium",
    "large",
    "xlarge_or_largest",
    "non_aligned_or_tail",
]


def float32_to_bfloat16_bits(values):
    """把 float32 转成 little-endian bfloat16 bit pattern（uint16）。"""
    fp32 = np.asarray(values, dtype=np.float32)
    bits = fp32.view(np.uint32)
    rounded = bits + np.uint32(0x7FFF) + ((bits >> np.uint32(16)) & np.uint32(1))
    return (rounded >> np.uint32(16)).astype(np.uint16)


def bfloat16_bits_to_float32(values):
    bits = np.asarray(values, dtype=np.uint16).astype(np.uint32) << np.uint32(16)
    return bits.view(np.float32)


def to_storage_array(values, dtype_str):
    if dtype_str == "bfloat16":
        return float32_to_bfloat16_bits(values)
    dtype = STORAGE_DTYPE_MAP.get(dtype_str)
    if dtype is None:
        raise ValueError(f"未知 dtype: {dtype_str}（支持 {list(STORAGE_DTYPE_MAP)}）")
    return np.asarray(values).astype(dtype)


def from_storage_array(values, dtype_str):
    if dtype_str == "bfloat16":
        return bfloat16_bits_to_float32(values)
    dtype = STORAGE_DTYPE_MAP.get(dtype_str)
    if dtype is None:
        raise ValueError(f"未知 dtype: {dtype_str}（支持 {list(STORAGE_DTYPE_MAP)}）")
    return np.asarray(values, dtype=dtype)


def stable_seed(*parts):
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], byteorder="little", signed=False)


def make_input_array(shape, dtype_str, rng):
    if dtype_str == "bfloat16":
        raw = rng.uniform(-1, 1, shape).astype(np.float32)
        return from_storage_array(to_storage_array(raw, dtype_str), dtype_str)
    if dtype_str in ("float16", "float32", "hifloat32"):
        return rng.uniform(-1, 1, shape).astype(DTYPE_MAP[dtype_str])
    if dtype_str == "bool":
        return rng.choice([False, True], size=shape).astype(np.bool_)
    if dtype_str in INT_DTYPES:
        dtype = DTYPE_MAP[dtype_str]
        if np.issubdtype(dtype, np.unsignedinteger):
            return rng.randint(0, 17, size=shape).astype(dtype)
        return rng.randint(-8, 9, size=shape).astype(dtype)
    raise ValueError(f"不支持的 dtype: {dtype_str}")


def compare(golden, actual, dtype_str):
    """对比 golden 与 actual，返回 (passed, metrics)。

    判定规则（CANN 社区标准）：
    - 整数类: 精确匹配
    - 浮点类: MARE ≤ threshold **AND** MERE ≤ threshold
    """
    g_raw = np.asarray(golden).reshape(-1)
    a_raw = np.asarray(actual).reshape(-1)

    if g_raw.shape != a_raw.shape:
        return False, {"passed": False, "error": f"形状不匹配: golden {g_raw.shape} vs actual {a_raw.shape}"}
    if g_raw.size == 0:
        return True, {"passed": True, "empty": True, "total": 0}

    # 整数类型精确匹配
    if dtype_str in INT_DTYPES:
        mismatches = int(np.sum(g_raw != a_raw))
        passed = mismatches == 0
        return passed, {"passed": passed, "mismatches": mismatches, "total": len(g_raw)}

    # 浮点类型：MERE/MARE 都要 ≤ threshold
    threshold = THRESHOLD.get(dtype_str)
    if threshold is None:
        return False, {"passed": False, "error": f"未知 dtype: {dtype_str}（支持 {list(THRESHOLD) + list(INT_DTYPES)}）"}

    g = g_raw.astype(np.float32)
    a = a_raw.astype(np.float32)
    abs_err = np.abs(g - a)
    denom = np.abs(g) + 1e-7
    rel_err = abs_err / denom

    mare = float(np.max(rel_err))   # Maximum Relative Error
    mere = float(np.mean(rel_err))  # Mean    Relative Error
    passed = (mare <= threshold) and (mere <= threshold)

    metrics = {
        "passed": passed,
        "threshold": threshold,
        "MARE": mare,
        "MERE": mere,
        "max_abs_err": float(np.max(abs_err)),
        "mean_abs_err": float(np.mean(abs_err)),
        "cosine_sim": float(np.dot(g, a) / (np.linalg.norm(g) * np.linalg.norm(a) + 1e-12)),
    }

    # 失败时输出相对误差最大的前 5 个元素
    if not passed:
        top_idx = np.argsort(-rel_err)[:5]
        metrics["first_failures"] = [
            {"index": int(i), "expected": float(g[i]), "actual": float(a[i]),
             "abs_diff": float(abs_err[i]), "rel_err": float(rel_err[i])}
            for i in top_idx
        ]
    return passed, metrics


def parse_shape_dim(value, field_name):
    if isinstance(value, bool):
        raise ValueError(f"{field_name} 维度不能是布尔值: {value}")
    if isinstance(value, int):
        dim = value
    elif isinstance(value, str):
        text = value.strip()
        if not re.fullmatch(r"[+-]?\d+", text):
            raise ValueError(f"{field_name} 维度必须是整数: {value}")
        dim = int(text)
    else:
        raise ValueError(f"{field_name} 维度必须是整数: {value}")
    if dim < 0:
        raise ValueError(f"{field_name} 维度必须是非负整数: {value}")
    return dim


def normalize_shape(value, field_name):
    """把 shape 字段统一成 int list。支持 [2,3] / "2,3"。"""
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return [parse_shape_dim(value, field_name)]
    if isinstance(value, str):
        parts = [p.strip() for p in value.split(",") if p.strip()]
        if not parts:
            raise ValueError(f"{field_name} 为空")
        return [parse_shape_dim(p, field_name) for p in parts]
    if isinstance(value, (list, tuple)):
        return [parse_shape_dim(v, field_name) for v in value]
    raise ValueError(f"{field_name} 必须是 int/list/string，实际为 {type(value).__name__}")


def resolve_tensor_shape(case, tensor_desc, kind):
    """解析单个 input/output 的 shape。

    优先级：
    1. case.input_shapes/output_shapes.<tensor_name>
    2. case.<tensor_name>_shape
    3. tensor_desc.shape
    4. case.shape（兼容单 shape 模板）
    """
    name = tensor_desc["name"]
    grouped_key = "input_shapes" if kind == "input" else "output_shapes"
    grouped = case.get(grouped_key, {})
    if isinstance(grouped, dict) and name in grouped:
        return normalize_shape(grouped[name], f"{grouped_key}.{name}")
    if f"{name}_shape" in case:
        return normalize_shape(case[f"{name}_shape"], f"{name}_shape")
    if "shape" in tensor_desc:
        return normalize_shape(tensor_desc["shape"], f"{kind}.{name}.shape")
    if "shape" in case:
        return normalize_shape(case["shape"], "shape")
    raise ValueError(f"Case {case.get('id', '?')}: 缺少 {kind} '{name}' 的 shape")


def resolve_tensor_dtype(case, tensor_desc, kind):
    """解析单个 input/output 的 dtype，兼容全局 case.dtype。"""
    name = tensor_desc["name"]
    grouped_key = "input_dtypes" if kind == "input" else "output_dtypes"
    grouped = case.get(grouped_key, {})
    if isinstance(grouped, dict) and name in grouped:
        return grouped[name]
    if f"{name}_dtype" in case:
        return case[f"{name}_dtype"]
    if "dtype" in tensor_desc:
        return tensor_desc["dtype"]
    if "dtype" in case:
        return case["dtype"]
    raise ValueError(f"Case {case.get('id', '?')}: 缺少 {kind} '{name}' 的 dtype")


def format_cli_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(format_cli_value(v) for v in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def tensor_cli_name(tensor_desc):
    """返回 C++ CLI 使用的参数名；未配置 param_name 时兼容使用 JSON tensor name。"""
    return tensor_desc.get("param_name") or tensor_desc["name"]


def coverage_shape_class(value):
    """把常见 shape_class 别名归一到性能覆盖桶。"""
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


def normalize_not_applicable(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def append_extra_cli_args(cmd, case):
    """追加 case 级自定义参数，供动态 MatMul/MIX 等入口使用。"""
    for key in ("m", "n", "k", "batch", "head", "seq", "hidden"):
        if key in case:
            cmd += [f"--{key}", format_cli_value(case[key])]

    extra = case.get("cli_args", {})
    if isinstance(extra, dict):
        for key, value in extra.items():
            if value is True:
                cmd.append(f"--{key}")
            elif value is False or value is None:
                continue
            else:
                cmd += [f"--{key}", format_cli_value(value)]
    elif isinstance(extra, list):
        cmd += [str(v) for v in extra]
    return cmd


def build_cmd(exe, case, config, input_files, output_dir):
    """构建 C++ 可执行文件的命令行参数。"""
    cmd = [exe]
    first_input_shape = None
    for inp in config["inputs"]:
        cli_name = tensor_cli_name(inp)
        cmd += [f"--{cli_name}", input_files[inp["name"]]]
        input_shape = resolve_tensor_shape(case, inp, "input")
        if first_input_shape is None:
            first_input_shape = input_shape
        cmd += [f"--{cli_name}-shape", ",".join(map(str, input_shape))]
        cmd += [f"--{cli_name}-dtype", resolve_tensor_dtype(case, inp, "input")]

    if "shape" in case:
        cmd += ["--shape", ",".join(map(str, normalize_shape(case["shape"], "shape")))]
    elif first_input_shape is not None:
        cmd += ["--shape", ",".join(map(str, first_input_shape))]

    if "dtype" in case:
        cmd += ["--dtype", case["dtype"]]
    elif config["inputs"]:
        cmd += ["--dtype", resolve_tensor_dtype(case, config["inputs"][0], "input")]

    for out in config["outputs"]:
        cli_name = tensor_cli_name(out)
        try:
            output_shape = resolve_tensor_shape(case, out, "output")
            cmd += [f"--{cli_name}-shape", ",".join(map(str, output_shape))]
        except ValueError:
            pass
        try:
            cmd += [f"--{cli_name}-dtype", resolve_tensor_dtype(case, out, "output")]
        except ValueError:
            pass

    cmd += ["--case-id", str(case["id"])]
    cmd += ["--output-dir", output_dir]
    for attr in config.get("attrs", []):
        val = case.get("attrs", {}).get(attr["name"], attr.get("default"))
        if val is not None:
            cmd += [f"--{attr['name']}", format_cli_value(val)]
    return append_extra_cli_args(cmd, case)


def write_json(path, payload):
    with open(path, "w") as f:
        json.dump(payload, f, indent=2, default=str)


def write_array_file(path, array):
    with open(path, "wb") as f:
        array.tofile(f)
        f.flush()
        os.fsync(f.fileno())


def validate_config(config):
    """基础结构校验。错误越早暴露，越少浪费编译和上板时间。"""
    errors = []

    op_name = config.get("op_name")
    aclnn_prefix = config.get("aclnn_prefix")
    inputs = config.get("inputs", [])
    outputs = config.get("outputs", [])
    attrs = config.get("attrs", [])
    cases = config.get("cases", [])
    performance_cases = config.get("performance_cases", [])

    if not isinstance(inputs, list) or not inputs:
        errors.append("inputs 必须是非空数组")
    if not isinstance(outputs, list) or not outputs:
        errors.append("outputs 必须是非空数组")
    if not isinstance(cases, list) or not cases:
        errors.append("cases 必须是非空数组")
    if not isinstance(performance_cases, list) or not performance_cases:
        errors.append("performance_cases 必须是非空数组")
    if not isinstance(attrs, list):
        errors.append("attrs 必须是数组")

    def is_hashable(value):
        try:
            hash(value)
        except TypeError:
            return False
        return True

    def is_valid_cli_name(value):
        return isinstance(value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", value) is not None

    def is_valid_symbol_name(value):
        return isinstance(value, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value) is not None

    def id_key(value):
        return str(value)

    def validate_seed(field_name, value):
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            errors.append(f"{field_name} 必须是非负整数")

    def shape_contains_bool(value):
        if isinstance(value, bool):
            return True
        if isinstance(value, (list, tuple)):
            return any(shape_contains_bool(item) for item in value)
        return False

    def validate_shape_value(field_name, value):
        if shape_contains_bool(value):
            errors.append(f"{field_name} 维度不能是布尔值")
            return None
        try:
            shape = normalize_shape(value, field_name)
        except (TypeError, ValueError) as exc:
            errors.append(f"{field_name} 无效: {exc}")
            return None
        if shape is None:
            return None
        for dim in shape:
            if isinstance(dim, bool) or not isinstance(dim, int) or dim < 0:
                errors.append(f"{field_name} 维度必须是非负整数: {shape}")
                return None
        return shape

    def validate_dtype_value(field_name, value):
        if not isinstance(value, str) or value not in STORAGE_DTYPE_MAP:
            errors.append(
                f"{field_name} 必须是受支持 dtype: {', '.join(sorted(STORAGE_DTYPE_MAP))}"
            )
            return None
        return value

    def validate_shape_group(case_idx, case, group_key, known_names):
        if group_key not in case:
            return
        group = case[group_key]
        if not isinstance(group, dict):
            errors.append(f"cases[{case_idx}].{group_key} 必须是对象")
            return
        for name, value in group.items():
            if name not in known_names:
                errors.append(f"cases[{case_idx}].{group_key} 包含未知 tensor: {name}")
                continue
            validate_shape_value(f"cases[{case_idx}].{group_key}.{name}", value)

    def validate_dtype_group(case_idx, case, group_key, known_names):
        if group_key not in case:
            return
        group = case[group_key]
        if not isinstance(group, dict):
            errors.append(f"cases[{case_idx}].{group_key} 必须是对象")
            return
        for name, value in group.items():
            if name not in known_names:
                errors.append(f"cases[{case_idx}].{group_key} 包含未知 tensor: {name}")
                continue
            validate_dtype_value(f"cases[{case_idx}].{group_key}.{name}", value)

    if not is_valid_symbol_name(op_name):
        errors.append("op_name 必须是非空 C/C++ 标识符（字母/下划线开头，只含字母、数字、下划线）")
    if not is_valid_symbol_name(aclnn_prefix):
        errors.append("aclnn_prefix 必须是非空 C/C++ 标识符（例：aclnnAddCustom）")
    validate_seed("seed", config.get("seed"))

    def validate_tensor_section(section_name, items):
        if not isinstance(items, list):
            return []
        names = []
        cli_names = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"{section_name}[{idx}] 必须是对象")
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name:
                errors.append(f"{section_name}[{idx}] 缺少非空 name")
            elif "/" in name or "\\" in name or any(ch.isspace() for ch in name):
                errors.append(f"{section_name}[{idx}].name 不能包含路径分隔符或空白字符")
            else:
                names.append(name)
            if "shape" in item:
                validate_shape_value(f"{section_name}[{idx}].shape", item["shape"])
            if "dtype" in item:
                validate_dtype_value(f"{section_name}[{idx}].dtype", item["dtype"])
            param_name = item.get("param_name")
            if param_name is not None:
                if not is_valid_cli_name(param_name):
                    errors.append(
                        f"{section_name}[{idx}].param_name 必须是合法 CLI 名称"
                        "（字母/下划线开头，只含字母、数字、下划线、连字符）"
                    )
                else:
                    cli_names.append((param_name, section_name, idx))
            elif isinstance(name, str) and name:
                if not is_valid_cli_name(name):
                    errors.append(
                        f"{section_name}[{idx}].name 作为默认 CLI 名称不合法；"
                        "请填写合法 param_name"
                    )
                else:
                    cli_names.append((name, section_name, idx))
        if len(names) != len(set(names)):
            errors.append(f"{section_name}[].name 必须唯一")
        return cli_names

    cli_names = validate_tensor_section("inputs", inputs)
    cli_names += validate_tensor_section("outputs", outputs)
    input_names = {
        item["name"] for item in inputs
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item.get("name")
    }
    output_names = {
        item["name"] for item in outputs
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item.get("name")
    }
    attr_names = []
    for idx, item in enumerate(attrs if isinstance(attrs, list) else []):
        if not isinstance(item, dict):
            errors.append(f"attrs[{idx}] 必须是对象")
            continue
        name = item.get("name")
        if not is_valid_cli_name(name):
            errors.append(
                f"attrs[{idx}].name 必须是合法 CLI 名称"
                "（字母/下划线开头，只含字母、数字、下划线、连字符）"
            )
            continue
        attr_names.append(name)
        cli_names.append((name, "attrs", idx))
    if len(attr_names) != len(set(attr_names)):
        errors.append("attrs[].name 必须唯一")

    known_attr_names = set(attr_names)
    reserved_cli_names = {
        "shape", "dtype", "case-id", "output-dir",
        "m", "n", "k", "batch", "head", "seq", "hidden",
    }
    seen_cli = {}
    for cli_name, section_name, idx in cli_names:
        if cli_name in reserved_cli_names:
            errors.append(f"{section_name}[{idx}] 的 CLI 参数名使用了保留名称: {cli_name}")
        if cli_name in seen_cli:
            prev_section, prev_idx = seen_cli[cli_name]
            errors.append(
                f"{section_name}[{idx}] 与 {prev_section}[{prev_idx}] 的 CLI 参数名重复: {cli_name}"
            )
        else:
            seen_cli[cli_name] = (section_name, idx)
    generated_cli_names = set(seen_cli) | reserved_cli_names

    case_ids = []
    case_id_keys = []
    for idx, case in enumerate(cases if isinstance(cases, list) else []):
        if not isinstance(case, dict):
            errors.append(f"cases[{idx}] 必须是对象")
            continue
        if "id" not in case:
            errors.append(f"cases[{idx}] 缺少 id")
            continue
        if not is_hashable(case["id"]):
            errors.append(f"cases[{idx}].id 必须是可比较的标量值")
            continue
        case_ids.append(case["id"])
        case_id_keys.append(id_key(case["id"]))
        validate_seed(f"cases[{idx}].seed", case.get("seed"))
        if "shape" in case:
            validate_shape_value(f"cases[{idx}].shape", case["shape"])
        if "dtype" in case:
            validate_dtype_value(f"cases[{idx}].dtype", case["dtype"])
        validate_shape_group(idx, case, "input_shapes", input_names)
        validate_shape_group(idx, case, "output_shapes", output_names)
        validate_dtype_group(idx, case, "input_dtypes", input_names)
        validate_dtype_group(idx, case, "output_dtypes", output_names)
        for name in sorted(input_names | output_names):
            if f"{name}_shape" in case:
                validate_shape_value(f"cases[{idx}].{name}_shape", case[f"{name}_shape"])
            if f"{name}_dtype" in case:
                validate_dtype_value(f"cases[{idx}].{name}_dtype", case[f"{name}_dtype"])

        for tensor_section, items in (("inputs", inputs), ("outputs", outputs)):
            for tensor_desc in items if isinstance(items, list) else []:
                if not isinstance(tensor_desc, dict) or not tensor_desc.get("name"):
                    continue
                tensor_name = tensor_desc["name"]
                if tensor_section == "outputs":
                    try:
                        resolve_tensor_shape(case, tensor_desc, "output")
                    except (TypeError, ValueError):
                        pass
                else:
                    try:
                        resolved_shape = resolve_tensor_shape(case, tensor_desc, "input")
                        if any(dim < 0 for dim in resolved_shape):
                            errors.append(f"cases[{idx}] 输入 {tensor_name} shape 含负维度")
                    except (TypeError, ValueError) as exc:
                        errors.append(f"cases[{idx}] 输入 {tensor_name} shape 无法解析: {exc}")
                try:
                    dtype = resolve_tensor_dtype(
                        case,
                        tensor_desc,
                        "input" if tensor_section == "inputs" else "output",
                    )
                    validate_dtype_value(f"cases[{idx}] {tensor_section}.{tensor_name}.dtype", dtype)
                except ValueError as exc:
                    errors.append(f"cases[{idx}] {tensor_section}.{tensor_name} dtype 无法解析: {exc}")

        case_attrs = case.get("attrs", {})
        if not isinstance(case_attrs, dict):
            errors.append(f"cases[{idx}].attrs 必须是对象")
        else:
            unknown_attrs = sorted(set(case_attrs) - known_attr_names)
            if unknown_attrs:
                errors.append(
                    f"cases[{idx}].attrs 包含未在 attrs 定义的字段: "
                    + ", ".join(unknown_attrs)
                )

        cli_args = case.get("cli_args", {})
        if isinstance(cli_args, dict):
            for key in cli_args:
                if not is_valid_cli_name(key):
                    errors.append(f"cases[{idx}].cli_args key 必须是合法 CLI 名称: {key}")
                    continue
                if key in generated_cli_names:
                    errors.append(f"cases[{idx}].cli_args 与自动生成参数冲突: {key}")
        elif isinstance(cli_args, list):
            for arg_idx, value in enumerate(cli_args):
                if not isinstance(value, str) or not value:
                    errors.append(f"cases[{idx}].cli_args[{arg_idx}] 必须是非空字符串")
        elif cli_args is not None:
            errors.append(f"cases[{idx}].cli_args 必须是对象或字符串数组")
    if len(case_ids) != len(set(case_ids)):
        errors.append("cases[].id 必须唯一")
    if len(case_id_keys) != len(set(case_id_keys)):
        errors.append("cases[].id 转成字符串后必须唯一")

    case_id_set = set(case_id_keys)
    perf_ids = []
    for idx, perf in enumerate(performance_cases if isinstance(performance_cases, list) else []):
        if not isinstance(perf, dict):
            errors.append(f"performance_cases[{idx}] 必须是对象")
            continue
        if "case_id" not in perf:
            errors.append(f"performance_cases[{idx}] 缺少 case_id")
            continue
        if not is_hashable(perf["case_id"]):
            errors.append(f"performance_cases[{idx}].case_id 必须是可比较的标量值")
            continue
        perf_id = id_key(perf["case_id"])
        perf_ids.append(perf_id)
        if case_id_set and perf_id not in case_id_set:
            errors.append(f"performance_cases[{idx}].case_id={perf['case_id']} 不存在于 cases")
        shape_class = coverage_shape_class(perf.get("shape_class"))
        if not perf.get("shape_class"):
            errors.append(f"performance_cases[{idx}] 缺少 shape_class")
        elif shape_class is None:
            errors.append(
                f"performance_cases[{idx}].shape_class 无法识别: {perf.get('shape_class')}，"
                f"允许值/别名需归一到 {', '.join(REQUIRED_SHAPE_CLASSES)}"
            )
        if not perf.get("reason"):
            errors.append(f"performance_cases[{idx}] 缺少 reason")
    if len(perf_ids) != len(set(perf_ids)):
        errors.append("performance_cases[].case_id 不得重复")

    if case_ids and perf_ids:
        required_perf_count = min(5, len(case_id_set))
        if len(set(perf_ids)) < required_perf_count:
            errors.append(
                f"performance_cases 至少需要覆盖 {required_perf_count} 个不同 case"
            )
        if len(case_id_set) < 5 and set(perf_ids) != case_id_set:
            errors.append("总 case 少于 5 时，performance_cases 必须覆盖全部 case")
        shape_classes = {
            coverage_shape_class(perf.get("shape_class"))
            for perf in performance_cases
            if isinstance(perf, dict) and perf.get("shape_class")
        }
        missing_shape_classes = [
            item for item in REQUIRED_SHAPE_CLASSES if item not in shape_classes
        ]
        not_applicable = normalize_not_applicable(
            config.get("not_applicable") or config.get("performance_not_applicable")
        )
        if missing_shape_classes and not not_applicable:
            errors.append(
                "performance_cases 缺少覆盖类别且未提供 not_applicable/performance_not_applicable 原因: "
                + ", ".join(missing_shape_classes)
            )

    if errors:
        print("[ERROR] test_config.json 结构无效:")
        for item in errors:
            print(f"  - {item}")
        return False
    return True


def load_config(script_dir):
    config_path = os.path.join(script_dir, "test_config.json")
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"test_config.json 未找到: {config_path}")
    with open(config_path) as f:
        config = json.load(f)
    if not validate_config(config):
        raise ValueError("test_config.json 结构无效")
    return config


def find_case(config, case_id):
    for case in config["cases"]:
        if str(case["id"]) == str(case_id):
            return case
    raise ValueError(f"case id 不存在: {case_id}")


def prepare_case_inputs(config, case, input_dir):
    os.makedirs(input_dir, exist_ok=True)
    input_files = {}
    input_data = {}
    cid = case["id"]
    base_seed = case.get("seed", config.get("seed", 0))
    for inp in config["inputs"]:
        dtype_str = resolve_tensor_dtype(case, inp, "input")
        if dtype_str not in STORAGE_DTYPE_MAP:
            raise ValueError(f"输入 {inp['name']} dtype '{dtype_str}' 不在 DTYPE_MAP 中（支持: {list(STORAGE_DTYPE_MAP)}）")
        shape = resolve_tensor_shape(case, inp, "input")
        rng = np.random.RandomState(stable_seed(base_seed, cid, inp["name"], dtype_str, shape))
        data = make_input_array(shape, dtype_str, rng)
        path = os.path.join(input_dir, f"case{cid}_{inp['name']}.bin")
        write_array_file(path, to_storage_array(data, dtype_str))
        input_files[inp["name"]] = path
        input_data[inp["name"]] = data
    return input_files, input_data


def print_case_command(case_id, executable=None, output_dir=None):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    input_dir = os.path.join(project_dir, "input")
    output_dir = output_dir or os.path.join(project_dir, "output")
    os.makedirs(output_dir, exist_ok=True)

    config = load_config(script_dir)
    case = find_case(config, case_id)
    executable = executable or os.path.join(output_dir, config["aclnn_prefix"].lower() + "_test")
    input_files, _ = prepare_case_inputs(config, case, input_dir)
    cmd = build_cmd(executable, case, config, input_files, output_dir)
    print(shlex.join(cmd))


def run_all():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    input_dir = os.path.join(project_dir, "input")
    output_dir = os.path.join(project_dir, "output")
    os.makedirs(input_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    try:
        config = load_config(script_dir)
    except (FileNotFoundError, ValueError) as e:
        print(f"[ERROR] {e}")
        return 1

    # 可执行文件路径（CMake 输出到 ../output/）
    executable = os.path.join(output_dir, config["aclnn_prefix"].lower() + "_test")
    if not os.path.exists(executable):
        print(f"[ERROR] 可执行文件未找到: {executable}")
        return 1

    precision_results = []
    for case in config["cases"]:
        cid = case["id"]
        # 1. 生成输入数据
        input_files = {}
        input_data = {}
        try:
            input_files, input_data = prepare_case_inputs(config, case, input_dir)
        except ValueError as e:
            print(f"[ERROR] Case {cid}: {e}")
            precision_results.append({"id": cid, "passed": False, "error": str(e)})
            continue

        # 2. 计算 golden
        try:
            golden = reference_impl(input_data, case.get("attrs", {}))
        except Exception as e:
            print(f"[ERROR] Case {cid}: reference_impl 失败: {e}")
            precision_results.append({"id": cid, "passed": False, "error": f"reference_impl 失败: {e}"})
            continue
        golden_files = {}
        output_dtypes = {}
        for out in config["outputs"]:
            try:
                out_dtype_str = resolve_tensor_dtype(case, out, "output")
            except ValueError as e:
                print(f"[ERROR] Case {cid}: {e}")
                precision_results.append({"id": cid, "output": out["name"], "passed": False, "error": str(e)})
                continue
            if out_dtype_str not in STORAGE_DTYPE_MAP:
                print(f"[ERROR] Case {cid}: 输出 {out['name']} dtype '{out_dtype_str}' 不在 DTYPE_MAP 中")
                precision_results.append({"id": cid, "output": out["name"], "passed": False, "error": f"不支持的 dtype: {out_dtype_str}"})
                continue
            if out["name"] not in golden:
                precision_results.append({"id": cid, "output": out["name"], "passed": False, "error": "reference_impl 缺少该输出"})
                continue
            output_dtypes[out["name"]] = out_dtype_str
            g = to_storage_array(golden[out["name"]], out_dtype_str)
            path = os.path.join(output_dir, f"case{cid}_{out['name']}_golden.bin")
            write_array_file(path, g)
            golden_files[out["name"]] = path

        # 3. 调用 C++ 执行
        cmd = build_cmd(executable, case, config, input_files, output_dir)
        print(f"[INFO] Case {cid}: {' '.join(cmd)}")
        try:
            ret = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if ret.returncode != 0:
                print(f"[ERROR] Case {cid} 执行失败 (rc={ret.returncode})")
                if ret.stderr:
                    print(ret.stderr[:500])
                precision_results.append({"id": cid, "passed": False, "error": "执行失败"})
                continue
        except subprocess.TimeoutExpired:
            print(f"[ERROR] Case {cid} 超时")
            precision_results.append({"id": cid, "passed": False, "error": "超时"})
            continue

        # 4. 对比精度
        for out in config["outputs"]:
            if out["name"] not in golden_files:
                continue
            out_dtype_str = output_dtypes[out["name"]]
            out_dtype = STORAGE_DTYPE_MAP[out_dtype_str]
            actual_path = os.path.join(output_dir, f"case{cid}_{out['name']}_actual.bin")
            if not os.path.exists(actual_path):
                print(f"[ERROR] Case {cid} [{out['name']}]: 实际输出文件不存在")
                precision_results.append({"id": cid, "output": out["name"], "passed": False, "error": "无输出文件"})
                continue
            actual = from_storage_array(np.fromfile(actual_path, dtype=out_dtype), out_dtype_str)
            gold = from_storage_array(np.fromfile(golden_files[out["name"]], dtype=out_dtype), out_dtype_str)
            passed, metrics = compare(gold, actual, out_dtype_str)
            metrics["id"] = cid
            metrics["output"] = out["name"]
            metrics["label"] = case.get("label", "")
            precision_results.append(metrics)

    # 5. 输出报告
    print_report(precision_results)

    # 6. 保存报告
    comparison_report_path = os.path.join(output_dir, "comparison_report.json")
    precision_pass_count = sum(1 for r in precision_results if r.get("passed", False))
    total_count = len(precision_results)
    write_json(comparison_report_path, {
        "all_passed": total_count > 0 and precision_pass_count == total_count,
        "pass_count": precision_pass_count,
        "total_count": total_count,
        "results": precision_results,
    })
    print(f"\n精度报告已保存: {comparison_report_path}")

    all_passed = total_count > 0 and precision_pass_count == total_count
    return 0 if all_passed else 1


def print_report(precision_results):
    """输出精度验证报告。"""
    print("\n" + "=" * 70)
    print("  算子精度验证报告")
    print("=" * 70)

    for r in precision_results:
        cid = r.get("id", "?")
        out = r.get("output", "")
        label = r.get("label", "")
        status = "PASS" if r.get("passed", False) else "FAIL"
        tag = f" [{out}]" if out else ""
        desc = f" ({label})" if label else ""

        print(f"\n  Case {cid}{tag}{desc}: [{status}]")
        if "MARE" in r:
            threshold = r.get("threshold", 0.0)
            print(f"    MARE: {r['MARE']:.6e}   (阈值 ≤ {threshold:.6e})")
            print(f"    MERE: {r['MERE']:.6e}   (阈值 ≤ {threshold:.6e})")
            print(f"    余弦相似度:   {r['cosine_sim']:.8f}")
        elif "mismatches" in r:
            print(f"    不匹配数: {r['mismatches']} / {r['total']}")
        elif "error" in r:
            print(f"    错误: {r['error']}")

        if "first_failures" in r:
            print("    相对误差最大的 5 个元素:")
            for ff in r["first_failures"]:
                print(f"      [idx={ff['index']}] expected={ff['expected']:.6f} "
                      f"actual={ff['actual']:.6f} rel_err={ff['rel_err']:.6e}")

    print("\n" + "=" * 70)
    print("  汇总")
    print("=" * 70)
    pass_count = sum(1 for r in precision_results if r.get("passed", False))
    total = len(precision_results)
    for r in precision_results:
        cid = r.get("id", "?")
        status = "PASS" if r.get("passed", False) else "FAIL"
        print(f"  Case {cid}: [{status}]")
    print()

    if pass_count == total:
        print(f"  >>> 全部通过: {total}/{total} <<<")
    else:
        print(f"  >>> 通过: {pass_count}/{total} <<<")
    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description="AclNN 算子测试编排器")
    parser.add_argument("--prepare-case", help="只生成指定 case 的输入文件")
    parser.add_argument("--print-command", action="store_true", help="打印指定 case 的 C++ 可执行命令")
    parser.add_argument("--executable", help="指定 C++ 测试可执行文件路径")
    parser.add_argument("--output-dir", help="指定输出目录")
    args = parser.parse_args()

    if args.print_command:
        if args.prepare_case is None:
            print("[ERROR] --print-command 需要同时指定 --prepare-case <case_id>", file=sys.stderr)
            return 1
        try:
            print_case_command(args.prepare_case, args.executable, args.output_dir)
        except Exception as e:
            print(f"[ERROR] {e}", file=sys.stderr)
            return 1
        return 0

    if args.prepare_case is not None:
        try:
            script_dir = os.path.dirname(os.path.abspath(__file__))
            project_dir = os.path.dirname(script_dir)
            config = load_config(script_dir)
            case = find_case(config, args.prepare_case)
            prepare_case_inputs(config, case, os.path.join(project_dir, "input"))
        except Exception as e:
            print(f"[ERROR] {e}", file=sys.stderr)
            return 1
        return 0

    return run_all()


if __name__ == "__main__":
    sys.exit(main())
