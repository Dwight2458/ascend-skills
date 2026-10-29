#!/usr/bin/env python3
"""
路径 A: 校验新增的 op_plugin_functions.yaml 条目是否符合规范。

用法:
    python3 validate_yaml_entry.py <path/to/op_plugin_functions.yaml> <op_name>

校验项:
  1. op_name 出现在某个顶层 section (official / custom / acl_op) 下
  2. 顶层 section 与条目结构合法
  3. func 签名格式合法 (有 () 和 -> Tensor / Tensor(a!) / tuple)
  4. official/custom 带 op_api；acl_op section 带 acl_op
  5. custom 算子带 exposed: all_version
  6. inplace 函数名以下划线结尾且返回 Tensor(a!)
  7. gen_opapi.exec 为 aclnnXxx，out 为 mapping
  8. YAML 同一层级不存在重复 key (尤其是重复 official/custom/acl_op section)
  9. 匹配条目中不存在重复 func
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("ERROR: pip install pyyaml")


VALID_SECTIONS = {"official", "custom", "acl_op"}
FUNC_RE = re.compile(
    r"^([a-zA-Z_][a-zA-Z0-9_]*)(?:\.[A-Za-z0-9_]+)?\s*\((.*)\)\s*->\s*(.+)$"
)


class UniqueKeyLoader(yaml.SafeLoader):
    """PyYAML 默认会静默覆盖重复 key；op_plugin_functions.yaml 不能接受这种行为。"""


def construct_unique_mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=False)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    construct_unique_mapping,
)


def normalize_op_name(op_name: str) -> tuple[str, str]:
    bare = op_name.strip()
    if bare.startswith("npu_"):
        bare = bare[4:]
    return bare, f"npu_{bare}"


def validate_document_shape(doc: object) -> list[str]:
    errors = []
    if not isinstance(doc, dict):
        return ["yaml root must be a mapping with sections: official/custom/acl_op"]

    for section, entries in doc.items():
        if section not in VALID_SECTIONS:
            continue
        if not isinstance(entries, list):
            errors.append(f"section {section!r} must be a list")
            continue
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                errors.append(f"section {section!r} item {idx} must be a mapping")
    return errors


def find_entries(doc: dict, op_name: str) -> list[tuple[str, dict]]:
    """返回 [(section, entry)] 所有匹配的条目。"""
    found = []
    bare_name, npu_name = normalize_op_name(op_name)
    match_names = {bare_name, npu_name, f"{bare_name}_", f"{npu_name}_"}
    for section, entries in (doc or {}).items():
        if section not in VALID_SECTIONS or not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            func = entry.get("func", "")
            # 匹配函数名 (不含变体后缀如 .out / .Tensor)
            base = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\.?", func)
            if base and base.group(1) in match_names:
                found.append((section, entry))
    return found


def validate_duplicate_funcs(entries: list[tuple[str, dict]]) -> list[str]:
    errors = []
    seen: dict[str, str] = {}
    for section, entry in entries:
        func = entry.get("func", "")
        if not isinstance(func, str) or not func:
            continue
        if func in seen:
            errors.append(f"duplicate func registered in {seen[func]!r} and {section!r}: {func}")
        else:
            seen[func] = section
    return errors


def validate_entry(section: str, entry: dict) -> list[str]:
    errors = []
    func = entry.get("func", "")
    if not isinstance(func, str) or not func:
        errors.append("missing 'func' field")
        return errors

    # 1. 签名格式
    func_match = FUNC_RE.match(func)
    if not func_match:
        errors.append(f"func signature malformed (need '(...)  -> Type'): {func!r}")
        fname = func.split("(", 1)[0]
    else:
        fname = func_match.group(1)
        returns = func_match.group(3)

    # 2. inplace 函数检查
    if fname.endswith("_"):
        if not func_match or "Tensor(a!)" not in returns:
            errors.append(f"inplace function {fname!r} must return 'Tensor(a!)'")

    # 3. op_api 字段
    has_op_api = "op_api" in entry
    has_acl_op = "acl_op" in entry
    if section in {"official", "custom"} and not has_op_api:
        errors.append("official/custom entry missing 'op_api' field")
    if section == "acl_op" and not has_acl_op:
        errors.append("acl_op section entry missing 'acl_op' field")
    if has_op_api and not isinstance(entry["op_api"], str):
        errors.append("'op_api' must be a string such as 'all_version'")
    if has_acl_op and not isinstance(entry["acl_op"], str):
        errors.append("'acl_op' must be a string")

    # 4. custom 算子推荐 exposed
    if section == "custom":
        if not fname.startswith("npu_"):
            errors.append(f"custom op {fname!r} should start with 'npu_'")
        exposed = entry.get("exposed")
        if exposed != "all_version":
            errors.append("custom op must set 'exposed: all_version' (否则无法 torch_npu.xxx 调用)")

    # 5. gen_opapi 完整性
    if "gen_opapi" in entry:
        ga = entry["gen_opapi"]
        if not isinstance(ga, dict):
            errors.append("gen_opapi must be a mapping")
        else:
            exec_name = ga.get("exec")
            if not isinstance(exec_name, str) or not exec_name.startswith("aclnn"):
                errors.append("gen_opapi must contain 'exec: aclnnXxx'")
            out = ga.get("out")
            if out is not None and not isinstance(out, dict):
                errors.append("gen_opapi.out must be a mapping when present")

    return errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("yaml_path", type=Path)
    ap.add_argument("op_name", help="例: cumsum / my_op (不含 npu_ 前缀)")
    args = ap.parse_args()

    if not args.yaml_path.exists():
        sys.exit(f"ERROR: {args.yaml_path} not found")

    with open(args.yaml_path, encoding="utf-8") as f:
        try:
            doc = yaml.load(f, Loader=UniqueKeyLoader)
        except yaml.YAMLError as exc:
            sys.exit(f"ERROR: yaml parse failed or contains duplicate key: {exc}")

    shape_errors = validate_document_shape(doc)
    if shape_errors:
        for e in shape_errors:
            print(f"ERROR: {e}")
        sys.exit(1)

    entries = find_entries(doc, args.op_name)
    if not entries:
        bare_name, npu_name = normalize_op_name(args.op_name)
        sys.exit(
            f"ERROR: 在 {args.yaml_path} 中找不到 {bare_name!r} 或 {npu_name!r} "
            f"的条目 (检查 section: {', '.join(VALID_SECTIONS)})")

    print(f"找到 {len(entries)} 个匹配条目:")
    all_ok = True
    duplicate_errors = validate_duplicate_funcs(entries)
    if duplicate_errors:
        all_ok = False
        for e in duplicate_errors:
            print(f"  ❌ {e}")
    for section, entry in entries:
        func = entry.get("func", "<unknown>")
        print(f"  [{section}] {func}")
        errors = validate_entry(section, entry)
        if errors:
            all_ok = False
            for e in errors:
                print(f"    ❌ {e}")
        else:
            print(f"    ✅ OK")

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
