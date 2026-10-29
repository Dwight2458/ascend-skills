#!/usr/bin/env python3
"""AscendC 算子代际迁移静态扫描器。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Pattern


TEXT_SUFFIXES = {
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hpp",
    ".hh",
    ".json",
    ".yaml",
    ".yml",
    ".cmake",
    ".ini",
    ".txt",
    ".sh",
    ".py",
    ".md",
    ".tpl",
}

SKIP_DIRS = {
    ".git",
    ".svn",
    "__pycache__",
    "build",
    "cmake-build-debug",
    "cmake-build-release",
    "dist",
    "install",
    "node_modules",
    "output",
}

PATTERNS: Dict[str, Pattern[str]] = {
    "add_config_ascend310p": re.compile(r'AddConfig\s*\(\s*"ascend310p"'),
    "add_config_ascend950": re.compile(r'AddConfig\s*\(\s*"ascend950"'),
    "add_config_any": re.compile(r"AddConfig\s*\("),
    "op_aicore_config": re.compile(r"\bOpAICoreConfig\b"),
    "target_config_flags": re.compile(
        r"DynamicCompileStaticFlag|DynamicFormatFlag|DynamicRankSupportFlag|"
        r"DynamicShapeSupportFlag|NeedCheckSupportFlag|PrecisionReduceFlag|"
        r"ExtendCfgInfo|enableVectorCore\.flag|jitCompile\.flag|aclnnSupport\.value|"
        r"prebuildPattern\.value|coreType\.value"
    ),
    "op_file_value": re.compile(r'opFile\.value'),
    "support_compute_unit": re.compile(r"SUPPORT_COMPUTE_UNIT"),
    "soc_allowlist": re.compile(r"SUPPORT_COMPUTE_UNIT|ASCEND_SOC_UNITS|SOC_ARRAY"),
    "soc_test_config": re.compile(r"test_soc_config|GetSocModules|get_related_soc|UTExcludes"),
    "soc_exclude_route": re.compile(r"ascend310p.*exclude|exclude.*ascend310p", re.IGNORECASE),
    "binary_mode_config": re.compile(r"_binary\.json|_simplified_key\.ini|runtime_kb\.json|binary_mode_flag"),
    "simplified_key": re.compile(r"simplified_key|simplified_key_mode"),
    "runtime_kb": re.compile(r"runtime_kb"),
    "tiling_key": re.compile(r"tilingKey|tiling_key|TilingKey|tiling key", re.IGNORECASE),
    "ascend310p_literal": re.compile(r"ascend310p", re.IGNORECASE),
    "ascend950_literal": re.compile(r"ascend950|Ascend950|Ascend950PR|910B_95|\bA5\b", re.IGNORECASE),
    "ascend910_literal": re.compile(r"ascend910|ascend910b|ascend910_93|ascend910_95", re.IGNORECASE),
    "arch_literal": re.compile(r"arch22|arch35", re.IGNORECASE),
    "arch35_literal": re.compile(r"\barch35\b", re.IGNORECASE),
    "npu_arch_3510": re.compile(r"__NPU_ARCH__\s*(==|!=)\s*3510|dav-3510", re.IGNORECASE),
    "dtype_bf16": re.compile(r"DT_BF16|bfloat16|bf16", re.IGNORECASE),
    "dtype_fp16": re.compile(r"DT_FLOAT16|float16|fp16", re.IGNORECASE),
    "dtype_fp32": re.compile(r"DT_FLOAT\b|float32|fp32", re.IGNORECASE),
    "dtype_int4_or_s4": re.compile(r"int4b_t|int4x2|DT_INT4|\bs4\b", re.IGNORECASE),
    "dtype_lowbit_950": re.compile(r"fp4|fp8|mx_fp|mxfp|hifloat8|fp8_e8m0|fp4x2", re.IGNORECASE),
    "data_copy_pad": re.compile(r"\bDataCopyPad\s*\("),
    "data_copy_pad_custom": re.compile(
        r"\bDataCopyPad(Custom|ExtCustom)\s*\(|\bCopyGmToUbPad(Ext)?Compat\s*\("
    ),
    "data_copy_custom": re.compile(
        r"\bDataCopyCustom\s*(<|\()|\bDataCopy(Out)?Atomic(Compat)?\s*\(|\bCopyUbToGmTailSafe\s*\("
    ),
    "scalar_atomic": re.compile(r"\b(AscendC::)?AtomicAdd\s*\(|\bAtomicAddScalarCompat\s*\("),
    "plain_data_copy": re.compile(r"\bDataCopy\s*\("),
    "data_copy_ext": re.compile(r"DataCopyExtParams|DataCopyPadExtParams"),
    "aicore_200": re.compile(r"__CCE_AICORE__\s*==\s*200"),
    "aicore_220": re.compile(r"__CCE_AICORE__\s*==\s*220"),
    "aicore_any": re.compile(r"__CCE_AICORE__"),
    "npu_arch": re.compile(r"__NPU_ARCH__"),
    "hard_event": re.compile(r"HardEvent|SetFlag|WaitFlag|PipeBarrier"),
    "ub_scalar": re.compile(r"\.(GetValue|SetValue)\s*\("),
    "simd_vf": re.compile(r"__simd_vf__"),
    "simt_vf": re.compile(r"__simt_vf__|__launch_bounds__\s*\("),
    "asc_vf_call": re.compile(r"asc_vf_call\s*<"),
    "reg_vector_api": re.compile(
        r"AscendC::Reg::|vector_(float|half|bfloat|bool|int|uint)|"
        r"\basc_(load|store|add|mul|div|exp|sqrt|rsqrt|reciprocal)"
    ),
    "reg_mem_bar": re.compile(r"asc_mem_bar|LocalMemBar"),
    "simt_datacache": re.compile(r"DataCache|DataCacheCleanAndInvalid|dynUBufSize"),
    "simt_sync_or_warp": re.compile(
        r"asc_syncthreads|asc_threadfence|asc_shfl|asc_all|asc_any|asc_ballot|"
        r"asc_reduce|asc_atomic|warpSize|threadIdx|blockIdx"
    ),
    "simt_unroll": re.compile(r"#\s*pragma\s+unroll|pragma\s+unroll", re.IGNORECASE),
    "load_data_v2": re.compile(r"LoadData2DParamsV2|LoadData2DMxParams"),
    "fixpipe_c310": re.compile(r"FixpipeParamsC310|CO2Layout|CFG_ROW_MAJOR_UB|PFA_CFG_ROW_MAJOR_UB"),
    "dual_dst": re.compile(r"dualDstCtl|DUAL_DST|McgShfMode"),
    "dn2nz_nz2dn": re.compile(r"Dn2NzParams|DN2NZ|Dn2Nz|Nz2Dn|NZ2DN|SetFixpipeNz2ndFlag"),
    "sparse_cube": re.compile(r"LoadDataWithSparse|MmadWithSparse|Sparse", re.IGNORECASE),
    "subnormal_math": re.compile(
        r"\b(AscendC::)?(Ln|Sqrt|Rsqrt|Div|Reciprocal|Exp)\s*(<|\()|Subnormal",
        re.IGNORECASE,
    ),
    "cross_core_mode4": re.compile(r"CrossCore(Set|Wait)Flag|SYNC_MODE4|modeId\s*.*4"),
}

PATH_PATTERNS: Dict[str, Pattern[str]] = {
    "soc_test_config": re.compile(r"(^|/)tests/test_soc_config\.ya?ml$"),
    "soc_exclude_route": re.compile(r"(^|/)cmake/scripts/get_soc_version\.py$"),
    "binary_mode_config": re.compile(r"(^|/)op_host/config/ascend310p/.*(_binary\.json|_simplified_key\.ini|runtime_kb\.json)$"),
    "runtime_kb": re.compile(r"(^|/)op_host/config/ascend310p/.*runtime_kb\.json$"),
    "ascend950_config": re.compile(r"(^|/)op_host/config/ascend950/.*"),
    "arch35_literal": re.compile(r"(^|/)arch35(/|$)"),
}

PATTERN_NAMES = sorted(set(PATTERNS) | set(PATH_PATTERNS))
OP_FILE_VALUE_PATTERNS = (
    # ExtendCfgInfo("opFile.value", "xxx") / SetCfg("opFile.value", "xxx")
    re.compile(r'"opFile\.value"\s*,\s*"([^"]+)"'),
    re.compile(r"'opFile\.value'\s*,\s*'([^']+)'"),
    # JSON/YAML style: "opFile.value": "xxx"
    re.compile(r'"opFile\.value"\s*:\s*"([^"]+)"'),
    re.compile(r"'opFile\.value'\s*:\s*'([^']+)'"),
    # Loose assignment style seen in generated config snippets.
    re.compile(r"\bopFile\.value\b\s*=\s*['\"]([^'\"]+)['\"]"),
)


def is_generated_scan_result(path: Path) -> bool:
    if path.suffix != ".json":
        return False
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            head = f.read(4096)
    except OSError:
        return False
    if '"generator"' in head and "scan_ascendc_migration.py" in head:
        return True
    return all(token in head for token in ('"target"', '"scanned_files"', '"summary"', '"matches"'))


def iter_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if is_generated_scan_result(path):
            continue
        if path.is_file() and (path.suffix in TEXT_SUFFIXES or path.name == "CMakeLists.txt"):
            yield path


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1", errors="ignore")


def extract_op_file_values(text: str) -> List[str]:
    values: List[str] = []
    for pattern in OP_FILE_VALUE_PATTERNS:
        values.extend(match.strip() for match in pattern.findall(text) if match.strip())
    return sorted(set(values))


def classify(path: Path) -> str:
    text = str(path).replace("\\", "/")
    if "/op_host/" in text or text.endswith("_def.cpp"):
        return "host"
    if "/op_kernel/" in text or "/kernel/" in text:
        return "kernel"
    if (
        path.name == "CMakeLists.txt"
        or path.name in {"build.sh", "get_soc_version.py", "test_soc_config.yaml", "test_soc_config.yml"}
        or "/cmake/" in text
        or path.suffix in {".cmake", ".sh", ".json", ".yaml", ".yml"}
    ):
        return "build"
    return "other"


def scan(root: Path) -> dict:
    matches: Dict[str, List[dict]] = {name: [] for name in PATTERN_NAMES}
    file_counts = {"host": 0, "kernel": 0, "build": 0, "other": 0}
    scanned_files = 0

    for path in iter_files(root):
        scanned_files += 1
        role = classify(path)
        file_counts[role] += 1
        rel = path.relative_to(root)
        rel_text = str(rel).replace("\\", "/")
        for name, pattern in PATH_PATTERNS.items():
            if pattern.search(rel_text):
                matches[name].append(
                    {
                        "file": str(rel),
                        "line": 1,
                        "role": role,
                        "text": (
                            "文件路径命中，用于检查 310P binary/config 路由。"
                            if name in {"binary_mode_config", "runtime_kb"}
                            else "文件路径命中，用于检查 SoC 测试/变更路由。"
                        ),
                    }
                )
        for line_no, line in enumerate(read_text(path).splitlines(), 1):
            for name, pattern in PATTERNS.items():
                if pattern.search(line):
                    matches[name].append(
                        {
                            "file": str(rel),
                            "line": line_no,
                            "role": role,
                            "text": line.strip()[:240],
                        }
                    )

    summary = {name: len(matches[name]) for name in PATTERN_NAMES}
    op_inventory = build_op_inventory(root)
    a5_inventory = build_a5_inventory(root)
    findings = build_findings(summary, scanned_files, op_inventory, a5_inventory)
    return {
        "generator": "scan_ascendc_migration.py",
        "schema_version": 1,
        "target": str(root),
        "scanned_files": scanned_files,
        "file_counts": file_counts,
        "summary": summary,
        "findings": findings,
        "op_inventory": op_inventory,
        "a5_inventory": a5_inventory,
        "matches": matches,
    }


def build_op_inventory(root: Path) -> List[dict]:
    inventory: List[dict] = []
    code_suffixes = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"}
    host_text_suffixes = code_suffixes | {".json", ".ini", ".txt"}

    for host_dir in sorted(root.rglob("op_host")):
        op_root = host_dir.parent
        try:
            rel_op = op_root.relative_to(root)
        except ValueError:
            continue
        kernel_dir = op_root / "op_kernel"
        config310p = host_dir / "config" / "ascend310p"
        host_texts = []
        kernel_texts = []
        for path in host_dir.rglob("*"):
            if path.is_file() and path.suffix in host_text_suffixes:
                host_texts.append(read_text(path))
        if kernel_dir.exists():
            for path in kernel_dir.rglob("*"):
                if path.is_file() and path.suffix in code_suffixes:
                    kernel_texts.append(read_text(path))

        host_text = "\n".join(host_texts)
        kernel_text = "\n".join(kernel_texts)
        has_config310p = config310p.is_dir()
        has_add310p = bool(re.search(r'AddConfig\s*\(\s*"ascend310p"', host_text))
        if not has_add310p and not has_config310p and "ascend310p" not in host_text:
            continue

        config_files: List[str] = []
        if has_config310p:
            config_files = sorted(str(path.relative_to(op_root)) for path in config310p.rglob("*") if path.is_file())

        arch_dirs = sorted(
            {
                part
                for path in kernel_dir.rglob("*")
                if path.is_file()
                for part in path.relative_to(op_root).parts
                if part.startswith("arch") or part.startswith("ascend")
            }
        ) if kernel_dir.exists() else []

        inventory.append(
            {
                "op": str(rel_op),
                "host_add_config_310p": has_add310p,
                "host_config_dir_310p": has_config310p,
                "config_files_310p": config_files,
                "has_binary_json": any(name.endswith("_binary.json") for name in config_files),
                "has_simplified_key_ini": any(name.endswith("_simplified_key.ini") for name in config_files),
                "has_runtime_kb": any(name.endswith("runtime_kb.json") for name in config_files),
                "op_file_values": extract_op_file_values(host_text),
                "host_has_bf16": "DT_BF16" in host_text,
                "host_has_int8": "DT_INT8" in host_text,
                "host_has_fractal_nz": "FORMAT_FRACTAL_NZ" in host_text,
                "kernel_has_aicore_200": bool(re.search(r"__CCE_AICORE__\s*==\s*200", kernel_text)),
                "kernel_has_aicore_220": bool(re.search(r"__CCE_AICORE__\s*==\s*220", kernel_text)),
                "kernel_has_npu_arch": "__NPU_ARCH__" in kernel_text,
                "kernel_has_datacopy_pad": "DataCopyPad(" in kernel_text,
                "kernel_has_datacopy_pad_custom": bool(re.search(r"DataCopyPad(Custom|ExtCustom)\s*\(", kernel_text)),
                "kernel_has_datacopy_custom": "DataCopyCustom" in kernel_text,
                "kernel_has_scalar_atomic": bool(re.search(r"\b(AscendC::)?AtomicAdd\s*\(", kernel_text)),
                "kernel_arch_dirs": arch_dirs,
            }
        )
    return inventory


def build_a5_inventory(root: Path) -> List[dict]:
    inventory: List[dict] = []
    code_suffixes = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"}
    host_text_suffixes = code_suffixes | {".json", ".ini", ".txt", ".cmake", ".yaml", ".yml"}

    for host_dir in sorted(root.rglob("op_host")):
        op_root = host_dir.parent
        try:
            rel_op = op_root.relative_to(root)
        except ValueError:
            continue
        kernel_dir = op_root / "op_kernel"
        config950 = host_dir / "config" / "ascend950"
        host_texts = []
        kernel_texts = []
        build_texts = []

        for path in host_dir.rglob("*"):
            if path.is_file() and path.suffix in host_text_suffixes:
                host_texts.append(read_text(path))
        if kernel_dir.exists():
            for path in kernel_dir.rglob("*"):
                if path.is_file() and path.suffix in code_suffixes:
                    kernel_texts.append(read_text(path))
        for path in op_root.rglob("*"):
            if path.is_file() and (
                path.name == "CMakeLists.txt"
                or path.suffix in {".cmake", ".sh", ".json", ".yaml", ".yml", ".ini", ".txt"}
            ):
                if any(part in SKIP_DIRS for part in path.relative_to(op_root).parts):
                    continue
                build_texts.append(read_text(path))

        host_text = "\n".join(host_texts)
        kernel_text = "\n".join(kernel_texts)
        build_text = "\n".join(build_texts)
        combined_text = "\n".join([host_text, kernel_text, build_text])

        has_add950 = bool(re.search(r'AddConfig\s*\(\s*"ascend950"', host_text))
        has_config950 = config950.is_dir()
        has_950_text = bool(re.search(r"ascend950|Ascend950|Ascend950PR|dav-3510", combined_text, re.IGNORECASE))
        has_arch35_path = any(
            "arch35" in path.relative_to(op_root).parts
            for path in op_root.rglob("*")
            if path.is_file()
        )
        if not has_add950 and not has_config950 and not has_950_text and not has_arch35_path:
            continue

        config_files: List[str] = []
        if has_config950:
            config_files = sorted(str(path.relative_to(op_root)) for path in config950.rglob("*") if path.is_file())

        inventory.append(
            {
                "op": str(rel_op),
                "host_add_config_950": has_add950,
                "host_config_dir_950": has_config950,
                "config_files_950": config_files,
                "op_file_values": extract_op_file_values(host_text),
                "build_has_ascend950": bool(re.search(r"ascend950|Ascend950|Ascend950PR", build_text, re.IGNORECASE)),
                "build_has_dav3510": "dav-3510" in build_text,
                "kernel_has_arch35_path": has_arch35_path,
                "kernel_has_npu_arch_3510": bool(re.search(r"__NPU_ARCH__\s*(==|!=)\s*3510", kernel_text)),
                "kernel_has_simd_vf": "__simd_vf__" in kernel_text,
                "kernel_has_simt_vf": "__simt_vf__" in kernel_text,
                "kernel_has_vf_call": "asc_vf_call" in kernel_text,
                "kernel_has_reg_api": bool(re.search(r"AscendC::Reg::|vector_(float|half|bfloat|bool|int|uint)", kernel_text)),
                "kernel_has_reg_mem_bar": bool(re.search(r"asc_mem_bar|LocalMemBar", kernel_text)),
                "kernel_has_datacache": bool(re.search(r"DataCache|DataCacheCleanAndInvalid|dynUBufSize", kernel_text)),
                "kernel_has_load_data_v2": "LoadData2DParamsV2" in kernel_text or "LoadData2DMxParams" in kernel_text,
                "kernel_has_fixpipe_c310": "FixpipeParamsC310" in kernel_text,
                "kernel_has_dual_dst": bool(re.search(r"dualDstCtl|DUAL_DST|McgShfMode", kernel_text)),
                "kernel_has_dn2nz": bool(re.search(r"Dn2NzParams|DN2NZ|Dn2Nz|Nz2Dn|NZ2DN", kernel_text)),
                "kernel_has_sparse": bool(re.search(r"LoadDataWithSparse|MmadWithSparse|Sparse", kernel_text, re.IGNORECASE)),
                "kernel_has_int4_s4": bool(re.search(r"int4b_t|int4x2|DT_INT4|\bs4\b", combined_text, re.IGNORECASE)),
                "kernel_has_lowbit_950": bool(re.search(r"fp4|fp8|mx_fp|mxfp|hifloat8|fp8_e8m0|fp4x2", combined_text, re.IGNORECASE)),
                "kernel_has_subnormal_math": bool(
                    re.search(
                        r"\b(AscendC::)?(Ln|Sqrt|Rsqrt|Div|Reciprocal|Exp)\s*(<|\()|Subnormal",
                        kernel_text,
                        re.IGNORECASE,
                    )
                ),
            }
        )
    return inventory


def build_findings(summary: Dict[str, int], scanned_files: int, op_inventory: List[dict], a5_inventory: List[dict]) -> List[str]:
    findings: List[str] = []
    if scanned_files == 0:
        findings.append("目标目录内未发现可扫描文本文件；请确认 --target 指向算子仓库或算子目录。")
        return findings
    config_only_ops = [item["op"] for item in op_inventory if item["host_config_dir_310p"] and not item["host_add_config_310p"]]
    runtime_kb_ops = [item["op"] for item in op_inventory if item["has_runtime_kb"]]
    a5_arch_only_ops = [
        item["op"]
        for item in a5_inventory
        if (item["kernel_has_arch35_path"] or item["kernel_has_npu_arch_3510"]) and not item["host_add_config_950"]
    ]
    a5_host_without_kernel_ops = [
        item["op"]
        for item in a5_inventory
        if item["host_add_config_950"] and not (item["kernel_has_arch35_path"] or item["kernel_has_npu_arch_3510"])
    ]
    a5_simd_without_bar_ops = [
        item["op"]
        for item in a5_inventory
        if item["kernel_has_simd_vf"] and item["kernel_has_reg_api"] and not item["kernel_has_reg_mem_bar"]
    ]
    a5_simt_without_datacache_ops = [
        item["op"]
        for item in a5_inventory
        if item["kernel_has_simt_vf"] and not item["kernel_has_datacache"]
    ]
    a5_cube_c310_ops = [
        item["op"]
        for item in a5_inventory
        if item["kernel_has_fixpipe_c310"] or item["kernel_has_load_data_v2"] or item["kernel_has_dual_dst"]
    ]
    is_310p_context = bool(summary["add_config_ascend310p"] or summary["ascend310p_literal"] or summary["aicore_200"])
    if summary["add_config_ascend310p"] == 0 and summary["add_config_ascend950"] == 0:
        findings.append("未发现 Host 侧 AddConfig(\"ascend310p\") 或 AddConfig(\"ascend950\") 注册。")
    if config_only_ops:
        findings.append(
            "发现存在 ascend310p config 目录但未在 Host 源码显式 AddConfig 的算子；请追踪注册是否由公共/三方 OpDef 提供: "
            + ", ".join(config_only_ops[:5])
        )
    if runtime_kb_ops:
        findings.append(
            "发现 310P runtime_kb 调优知识库；迁移生成不能凭空合成该数据，需从同算子同 SoC 先例继承或重新调优: "
            + ", ".join(runtime_kb_ops[:5])
        )
    if summary["soc_allowlist"] and summary["ascend310p_literal"] == 0:
        findings.append("发现 SoC 白名单/构建清单，但未发现 ascend310p 字面量。")
    if summary["op_file_value"] and summary["add_config_ascend310p"]:
        findings.append("发现 opFile.value 与 310P 注册；请确认 310P 指向可编译 kernel，未误走 arch35/APT/910B-only 源。")
    if summary["target_config_flags"] and summary["add_config_ascend310p"]:
        findings.append("发现 target-specific Host flag；请确认这些 flag 是仓内惯例或目标 SoC 必需项，而不是机械复制。")
    if is_310p_context and summary["data_copy_pad"] and summary["aicore_200"] == 0:
        if summary["npu_arch"] or summary["aicore_220"]:
            findings.append("发现 DataCopyPad 与 __NPU_ARCH__/220 等混合架构分支；请确认 310P 是否落入兼容分支。")
        else:
            findings.append("发现 DataCopyPad，但未发现 __CCE_AICORE__ == 200 的 310P 分支。")
    if (
        summary["aicore_200"]
        and summary["data_copy_pad_custom"] == 0
        and summary["data_copy_custom"] == 0
        and summary["scalar_atomic"] == 0
    ):
        if summary["plain_data_copy"]:
            findings.append(
                "发现 310P 分支但未发现 DataCopyPadCustom/DataCopyPadExtCustom；请确认 310P 分支中的 DataCopy "
                "均为 32B 对齐或已有算子专用尾块方案。"
            )
        else:
            findings.append(
                "发现 310P 分支但未发现 DataCopyPad 兼容封装；请逐点确认是否仍有非对齐 DataCopyPad 风险。"
            )
    if summary["aicore_200"] and summary["scalar_atomic"] and summary["data_copy_pad_custom"] == 0:
        findings.append("发现 310P 标量原子写回；请确认它只用于标量/短尾累加，其他 DataCopy 仍满足 32B 对齐。")
    if is_310p_context and summary["data_copy_pad_custom"] and summary["data_copy_custom"] == 0:
        findings.append("发现 GM-to-UB 兼容搬运，但未发现 UB-to-GM tail-safe 写回；请确认输出尾块是否需要专用保护。")
    if summary["soc_exclude_route"]:
        findings.append("发现 SoC 排除或变更路由逻辑；请确认 ascend310p 不会被错误排除，且不会触发不兼容 arch 目录。")
    if summary["binary_mode_config"]:
        findings.append("发现 310P binary/simplified-key 配置；请确认 Host dtype/format、binary.json、simplified_key.ini 与 tiling key 一致。")
    if summary["ub_scalar"] and summary["hard_event"] == 0:
        findings.append("发现 LocalTensor GetValue/SetValue，但未发现明显 HardEvent 同步。")
    if summary["dtype_bf16"] and summary["add_config_ascend310p"]:
        findings.append("发现 BF16 相关模式；请确认 310P 未误暴露未实现的 BF16 能力。")
    if summary["add_config_ascend950"] == 0 and (summary["ascend950_literal"] or summary["arch35_literal"] or summary["npu_arch_3510"]):
        findings.append("发现 A5/Ascend950 或 arch35/3510 线索，但未发现 Host 侧 AddConfig(\"ascend950\") 注册。")
    if a5_arch_only_ops:
        findings.append(
            "发现 arch35/3510 kernel 或构建线索但 Host 未显式注册 ascend950；请确认注册是否由公共 OpDef 提供: "
            + ", ".join(a5_arch_only_ops[:5])
        )
    if a5_host_without_kernel_ops:
        findings.append(
            "发现 Host AddConfig(\"ascend950\") 但未发现 arch35 或 __NPU_ARCH__ == 3510 kernel 线索；请确认是否误走 A2/910B kernel: "
            + ", ".join(a5_host_without_kernel_ops[:5])
        )
    if summary["add_config_ascend950"] and summary["op_file_value"]:
        findings.append("发现 ascend950 与 opFile.value；请确认 opFile 指向 A5 可编译 kernel，未误指向 A2/910B/APT-only 源。")
    if summary["simd_vf"] or summary["reg_vector_api"]:
        findings.append("发现 SIMD Reg/VF 线索；迁移时请检查 VF 融合、32B 对齐 load/store、PostUpdate/HardwareLoop 和 UB 依赖同步。")
    if a5_simd_without_bar_ops:
        findings.append(
            "发现 SIMD VF + Reg API 但未发现 asc_mem_bar/LocalMemBar；若同一 VF 内存在 UB 写后读/读后写依赖需补同步: "
            + ", ".join(a5_simd_without_bar_ops[:5])
        )
    if summary["simt_vf"]:
        findings.append("发现 SIMT VF 线索；请确认线程数按 32 对齐、Data Cache >=32KB、warp 内分支和离散访存合并策略。")
    if a5_simt_without_datacache_ops:
        findings.append(
            "发现 SIMT VF 但未发现 DataCache/dynUBufSize 线索；请确认 UB 预算中预留 SIMT Data Cache: "
            + ", ".join(a5_simt_without_datacache_ops[:5])
        )
    if summary["fixpipe_c310"] or summary["load_data_v2"] or summary["dual_dst"]:
        findings.append("发现 Cube C310 接口；请检查 GM->L1->L0、L0C->UB、UB->L1、FixpipeParamsC310、CV 同步和 tiling 是否按 A5 重算。")
    if a5_cube_c310_ops:
        findings.append(
            "发现 A5 Cube/CV 特性使用点；请用 msprof Timeline/Memory/PipeUtilization 验证性能收益: "
            + ", ".join(a5_cube_c310_ops[:5])
        )
    if summary["dual_dst"]:
        findings.append("发现 DualDst；请确认按 M 拆分时 M 为 2 的倍数，按 N 拆分时 N 为 32 的倍数，并核对 AIV0/AIV1 UB offset。")
    if summary["dn2nz_nz2dn"]:
        findings.append("发现 DN2NZ/NZ2DN 线索；请确认替代 TransData 后的布局、stride 和尾块测试已覆盖。")
    if summary["dtype_int4_or_s4"] and summary["add_config_ascend950"]:
        findings.append("发现 int4/s4 与 ascend950；A5 Cube 不直接支持 int4b_t/s4 矩阵计算，需 Vector Cast 到 int8 或图层 Cast。")
    if summary["sparse_cube"] and summary["add_config_ascend950"]:
        findings.append("发现 Sparse Cube 接口与 ascend950；A5 迁移需改稠密 Mmad/LoadData 路径或明确不支持 4:2 sparse。")
    if summary["dtype_lowbit_950"] and summary["add_config_ascend950"]:
        findings.append("发现 A5 低比特线索；FP4/FP8/MXFP 需同步 Host dtype、ScaleA/ScaleB、LoadData2DMxParams、tiling 和精度阈值。")
    if summary["subnormal_math"] and summary["add_config_ascend950"]:
        findings.append("发现可能受 Subnormal 影响的数学函数；A5 硬件不支持 Subnormal 时软仿可能带来性能下降。")
    return findings


def print_text_report(result: dict, max_examples: int) -> None:
    print(f"目标目录: {result['target']}")
    print(f"扫描文件数: {result['scanned_files']}")
    print("文件角色:")
    for role, count in result["file_counts"].items():
        print(f"  {role}: {count}")

    print("\n模式统计:")
    for name, count in sorted(result["summary"].items()):
        print(f"  {name}: {count}")

    print("\n审查提示:")
    if result["findings"]:
        for finding in result["findings"]:
            print(f"  - {finding}")
    else:
        print("  - 未发现高层静态风险。")

    interesting = [
        "add_config_ascend310p",
        "add_config_ascend950",
        "op_aicore_config",
        "target_config_flags",
        "op_file_value",
        "soc_allowlist",
        "soc_test_config",
        "soc_exclude_route",
        "binary_mode_config",
        "simplified_key",
        "runtime_kb",
        "tiling_key",
        "ascend950_literal",
        "arch35_literal",
        "npu_arch_3510",
        "data_copy_pad",
        "data_copy_pad_custom",
        "data_copy_custom",
        "scalar_atomic",
        "plain_data_copy",
        "aicore_200",
        "aicore_220",
        "npu_arch",
        "ub_scalar",
        "simd_vf",
        "simt_vf",
        "asc_vf_call",
        "reg_vector_api",
        "reg_mem_bar",
        "simt_datacache",
        "simt_sync_or_warp",
        "simt_unroll",
        "load_data_v2",
        "fixpipe_c310",
        "dual_dst",
        "dn2nz_nz2dn",
        "dtype_lowbit_950",
        "dtype_int4_or_s4",
        "sparse_cube",
        "subnormal_math",
    ]
    print("\n示例:")
    for name in interesting:
        examples = result["matches"][name][:max_examples]
        if not examples:
            continue
        print(f"  {name}:")
        for item in examples:
            print(f"    {item['file']}:{item['line']}: {item['text']}")

    inventory = result.get("op_inventory", [])
    if inventory:
        print("\n310P 算子画像:")
        for item in inventory[:max_examples]:
            flags = []
            if item["host_add_config_310p"]:
                flags.append("Host AddConfig")
            if item["host_config_dir_310p"]:
                flags.append("config/ascend310p")
            if item["has_runtime_kb"]:
                flags.append("runtime_kb")
            if item["op_file_values"]:
                flags.append("opFile=" + ",".join(item["op_file_values"][:3]))
            if item["kernel_has_aicore_200"]:
                flags.append("__CCE_AICORE__==200")
            if item["kernel_has_npu_arch"]:
                flags.append("__NPU_ARCH__")
            if item["kernel_has_datacopy_pad"]:
                flags.append("DataCopyPad")
            print(f"  {item['op']}: {'; '.join(flags) if flags else '无额外标记'}")
        if len(inventory) > max_examples:
            print(f"  ... 共 {len(inventory)} 个 310P 相关算子，使用 --json 查看完整画像。")

    a5_inventory = result.get("a5_inventory", [])
    if a5_inventory:
        print("\nA5/Ascend950 算子画像:")
        for item in a5_inventory[:max_examples]:
            flags = []
            if item["host_add_config_950"]:
                flags.append("Host AddConfig")
            if item["host_config_dir_950"]:
                flags.append("config/ascend950")
            if item["build_has_ascend950"]:
                flags.append("build ascend950")
            if item["build_has_dav3510"]:
                flags.append("dav-3510")
            if item["op_file_values"]:
                flags.append("opFile=" + ",".join(item["op_file_values"][:3]))
            if item["kernel_has_arch35_path"]:
                flags.append("arch35")
            if item["kernel_has_npu_arch_3510"]:
                flags.append("__NPU_ARCH__==3510")
            if item["kernel_has_simd_vf"]:
                flags.append("SIMD VF")
            if item["kernel_has_simt_vf"]:
                flags.append("SIMT VF")
            if item["kernel_has_reg_api"]:
                flags.append("Reg API")
            if item["kernel_has_fixpipe_c310"]:
                flags.append("Fixpipe C310")
            if item["kernel_has_dual_dst"]:
                flags.append("DualDst")
            if item["kernel_has_load_data_v2"]:
                flags.append("LoadData V2/MX")
            if item["kernel_has_lowbit_950"]:
                flags.append("FP4/FP8/MX")
            print(f"  {item['op']}: {'; '.join(flags) if flags else '无额外标记'}")
        if len(a5_inventory) > max_examples:
            print(f"  ... 共 {len(a5_inventory)} 个 A5/Ascend950 相关算子，使用 --json 查看完整画像。")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=".", help="要扫描的算子仓库或算子目录")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON 结果")
    parser.add_argument("--max-examples", type=int, default=5, help="文本模式下每类模式最多展示的示例数")
    args = parser.parse_args()

    root = Path(args.target).expanduser().resolve()
    if not root.exists():
        raise SystemExit(f"目标不存在: {root}")
    if not root.is_dir():
        raise SystemExit(f"目标不是目录: {root}")

    result = scan(root)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_text_report(result, args.max_examples)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
