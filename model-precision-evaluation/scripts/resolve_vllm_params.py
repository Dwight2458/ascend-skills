#!/usr/bin/env python3

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

COMM_DIR = Path("/tmp/model_install_precision_communicate")
DEFAULT_TIMEOUT_SECONDS = 7200

LOG_PATH_PATTERNS = [
    re.compile(r"(?:^|\s)>>?\s*['\"]?([^'\"\s]+(?:\.log|\.out))['\"]?"),
    re.compile(r"tee(?:\s+-a)?\s+['\"]?([^'\"\s]+(?:\.log|\.out))['\"]?"),
    re.compile(r"['\"]?((?:/|\.{1,2}/)[^'\"\s]+(?:\.log|\.out))['\"]?"),
]

START_SCRIPT_PATTERN = re.compile(r"(/tmp[^\s'\"]+\.sh)\b")
SHELL_ASSIGNMENT_PATTERN = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.+?)\s*$")
SHELL_VAR_REF_PATTERN = re.compile(r"^\$(?:{([A-Za-z_][A-Za-z0-9_]*)}|([A-Za-z_][A-Za-z0-9_]*))$")
SERVE_COMMAND_PATTERN_TEXT = (
    r"(?:vllm\s+serve|python(?:3(?:\.\d+)?)?\s+-m\s+sglang\.launch_server|sglang\s+(?:serve|launch-server))"
)
VLLM_SERVE_PATTERN = re.compile(r"(?:^|\s)(?:exec\s+)?vllm\s+serve\b")
SGLANG_SERVE_PATTERN = re.compile(
    r"(?:^|\s)(?:exec\s+)?(?:python(?:3(?:\.\d+)?)?\s+-m\s+sglang\.launch_server|sglang\s+(?:serve|launch-server))\b"
)
TP_FLAG_PATTERN = re.compile(r"--(?:tensor-parallel-size|tp-size|tp)(?:=|\s+)([^\s\\]+)")
DP_FLAG_PATTERN = re.compile(r"--(?:data-parallel-size|dp-size|dp)(?:=|\s+)([^\s\\]+)")
INLINE_VISIBLE_DEVICES_PATTERN = re.compile(
    rf"(?:^|\s)(ASCEND_RT_VISIBLE_DEVICES|CUDA_VISIBLE_DEVICES)=([^\s]+)\s+(?:exec\s+)?{SERVE_COMMAND_PATTERN_TEXT}\b"
)
VLLM_MODEL_PATH_PATTERN = re.compile(r"(?:^|\s)(?:exec\s+)?vllm\s+serve\s+([^\s\\]+)")
SGLANG_MODEL_PATH_PATTERN = re.compile(r"--(?:model-path|model)(?:=|\s+)([^\s\\]+)")
VISIBLE_DEVICE_VARS = ("ASCEND_RT_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES")
MODEL_PATH_PAYLOAD_KEYS = ("root", "model_path", "path")
MODEL_PATH_ASSIGNMENT_KEYS = ("MODEL_PATH", "MODEL_DIR", "MODEL")


def fetch_models_payload(model_url: str) -> Dict[str, Any]:
    url = model_url.rstrip("/") + "/v1/models"
    req = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8")
    except HTTPError as exc:
        raise RuntimeError(f"GET {url} failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"GET {url} failed: {exc.reason}") from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"GET {url} returned invalid JSON") from exc

    if not isinstance(payload, dict):
        raise RuntimeError(f"GET {url} returned unexpected payload type")
    return payload


def extract_model_info(payload: Dict[str, Any]) -> Tuple[str, Optional[int], Optional[str]]:
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        raise RuntimeError("/v1/models did not return a non-empty data list")

    for item in data:
        if isinstance(item, dict) and item.get("id"):
            max_model_len = item.get("max_model_len")
            if isinstance(max_model_len, bool):
                max_model_len = None
            elif max_model_len is not None:
                try:
                    max_model_len = int(max_model_len)
                except (TypeError, ValueError):
                    max_model_len = None
            model_weight_path = None
            for key in MODEL_PATH_PAYLOAD_KEYS:
                candidate = item.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    model_weight_path = candidate.strip()
                    break
            return str(item["id"]), max_model_len, model_weight_path
    raise RuntimeError("/v1/models did not include a model id")


def load_generation_config(model_weight_path: Optional[str]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not model_weight_path:
        return None, None

    path = Path(model_weight_path) / "generation_config.json"
    if not path.is_file():
        return None, None

    try:
        return json.loads(path.read_text(encoding="utf-8")), str(path)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"failed to load {path}: {exc}") from exc


def resolve_sampling_parameter_candidate(
    user_value: Optional[Any],
    generation_config: Optional[Dict[str, Any]],
    key: str,
) -> Dict[str, Any]:
    if user_value is not None:
        return {"value": user_value, "source": "user"}
    if generation_config and key in generation_config:
        return {"value": generation_config[key], "source": "generation_config"}
    return {"value": None, "source": "omitted"}


def resolve_max_tokens(user_value: Optional[int], omit_by_policy: bool) -> Dict[str, Any]:
    if user_value is not None:
        return {"value": user_value, "source": "user"}
    if omit_by_policy:
        return {
            "value": None,
            "source": "omitted_by_policy",
            "lock_reason": "tool_supports_chat_completion_omission",
        }
    return {"value": None, "source": "omitted"}


def parse_key_value_file(path: Path) -> Dict[str, str]:
    data: Dict[str, str] = {}
    if not path.is_file():
        return data

    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def resolve_log_path_from_start_script(start_script: Path) -> Optional[Path]:
    if not start_script.is_file():
        return None

    content = start_script.read_text(encoding="utf-8", errors="ignore")
    for pattern in LOG_PATH_PATTERNS:
        match = pattern.search(content)
        if not match:
            continue
        candidate = Path(match.group(1).strip())
        if not candidate.is_absolute():
            candidate = (start_script.parent / candidate).resolve()
        return candidate
    return None


def resolve_start_script_from_communicate_file(communicate_file: Path) -> Optional[Path]:
    if not communicate_file.is_file():
        return None

    content = communicate_file.read_text(encoding="utf-8", errors="ignore")
    matches = START_SCRIPT_PATTERN.findall(content)
    if not matches:
        return None

    # Prefer the newest matching record if the file contains historical entries.
    return Path(matches[-1])


def collect_shell_assignments(content: str) -> Dict[str, str]:
    assignments: Dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = SHELL_ASSIGNMENT_PATTERN.match(line)
        if not match:
            continue
        name, value = match.groups()
        assignments[name] = value.strip()
    return assignments


def normalize_shell_token(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.split("#", 1)[0].strip()
    cleaned = cleaned.rstrip("\\").strip()
    cleaned = cleaned.replace('"', "").replace("'", "").strip()
    return cleaned or None


def resolve_shell_token(token: Optional[str], assignments: Dict[str, str], max_depth: int = 8) -> Optional[str]:
    resolved = normalize_shell_token(token)
    if resolved is None:
        return None

    for _ in range(max_depth):
        match = SHELL_VAR_REF_PATTERN.fullmatch(resolved)
        if not match:
            break
        name = match.group(1) or match.group(2)
        replacement = assignments.get(name)
        if replacement is None:
            break
        resolved = normalize_shell_token(replacement)
        if resolved is None:
            break
    return resolved


def parse_visible_devices_token(token: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    cleaned = normalize_shell_token(token)
    if not cleaned or any(marker in cleaned for marker in ("$", "`", "$(")) or re.search(r"\s", cleaned):
        return None, None

    devices = [item.strip() for item in cleaned.split(",") if item.strip()]
    if not devices:
        return None, None
    return ",".join(devices), len(devices)


def detect_serving_backend(content: str) -> Optional[str]:
    detected = set()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if VLLM_SERVE_PATTERN.search(line):
            detected.add("vllm")
        if SGLANG_SERVE_PATTERN.search(line):
            detected.add("sglang")
    return next(iter(detected)) if len(detected) == 1 else None


def resolve_integer_setting(
    content: str,
    assignments: Dict[str, str],
    flag_pattern: re.Pattern,
    assignment_keys: Tuple[str, ...],
) -> Optional[int]:
    for line in reversed(content.splitlines()):
        match = flag_pattern.search(line)
        if not match:
            continue
        candidate = resolve_shell_token(match.group(1), assignments)
        if candidate is None:
            continue
        try:
            return int(candidate)
        except ValueError:
            return None

    for key in assignment_keys:
        candidate = resolve_shell_token(assignments.get(key), assignments)
        if candidate is None:
            continue
        try:
            return int(candidate)
        except ValueError:
            return None
    return None


def detect_service_deployment(start_script: Optional[Path]) -> Dict[str, Any]:
    details: Dict[str, Any] = {
        "backend": None,
        "visible_devices": None,
        "device_count": None,
        "tp_size": None,
        "dp_size": None,
        "source": "unavailable",
    }

    if not start_script or not start_script.is_file():
        return details

    content = start_script.read_text(encoding="utf-8", errors="ignore")
    assignments = collect_shell_assignments(content)
    backend = detect_serving_backend(content)

    visible_devices: Optional[str] = None
    device_count: Optional[int] = None
    for var_name in VISIBLE_DEVICE_VARS:
        candidate = resolve_shell_token(assignments.get(var_name), assignments)
        visible_devices, device_count = parse_visible_devices_token(candidate)
        if visible_devices is not None:
            break

    if visible_devices is None:
        for raw_line in content.splitlines():
            match = INLINE_VISIBLE_DEVICES_PATTERN.search(raw_line)
            if not match:
                continue
            candidate = resolve_shell_token(match.group(2), assignments)
            visible_devices, device_count = parse_visible_devices_token(candidate)
            if visible_devices is not None:
                break

    tp_size = resolve_integer_setting(content, assignments, TP_FLAG_PATTERN, ("TP_SIZE",))
    dp_size = resolve_integer_setting(content, assignments, DP_FLAG_PATTERN, ("DP_SIZE",))

    if backend is not None or visible_devices is not None or tp_size is not None or dp_size is not None:
        details["source"] = "start_script"
    else:
        details["source"] = "start_script_unresolved"

    details["backend"] = backend
    details["visible_devices"] = visible_devices
    details["device_count"] = device_count
    details["tp_size"] = tp_size
    details["dp_size"] = dp_size
    return details


def detect_model_weight_path(start_script: Optional[Path], models_api_path: Optional[str]) -> Dict[str, Any]:
    details: Dict[str, Any] = {
        "value": None,
        "source": "unavailable",
    }

    content: Optional[str] = None
    assignments: Dict[str, str] = {}
    if start_script and start_script.is_file():
        content = start_script.read_text(encoding="utf-8", errors="ignore")
        assignments = collect_shell_assignments(content)
        for pattern in (VLLM_MODEL_PATH_PATTERN, SGLANG_MODEL_PATH_PATTERN):
            match = pattern.search(content)
            if match:
                candidate = resolve_shell_token(match.group(1), assignments)
                if candidate:
                    details["value"] = candidate
                    details["source"] = "start_script"
                    return details

    if isinstance(models_api_path, str) and models_api_path.strip():
        details["value"] = models_api_path.strip()
        details["source"] = "models_api"
        return details

    for key in MODEL_PATH_ASSIGNMENT_KEYS:
        candidate = resolve_shell_token(assignments.get(key), assignments)
        if candidate:
            details["value"] = candidate
            details["source"] = "start_script_assignment"
            return details

    return details


def resolve_communicate_file(model_id: str) -> Tuple[Optional[Path], str]:
    exact_path = COMM_DIR / f"{model_id}.txt"
    if exact_path.is_file():
        return exact_path, "exact"

    if not COMM_DIR.is_dir():
        return None, "comm_dir_not_found"

    target_name = f"{model_id}.txt".casefold()
    matches = [
        candidate
        for candidate in COMM_DIR.iterdir()
        if candidate.is_file() and candidate.name.casefold() == target_name
    ]

    if len(matches) == 1:
        return matches[0], "casefold"
    if len(matches) > 1:
        return None, "casefold_ambiguous"
    return None, "not_found"


def discover_service_control(model_id: str) -> Dict[str, Any]:
    communicate_file, communicate_file_match = resolve_communicate_file(model_id)
    details: Dict[str, Any] = {
        "communicate_file": str(communicate_file) if communicate_file else str(COMM_DIR / f"{model_id}.txt"),
        "communicate_file_match": communicate_file_match,
        "start_script": None,
        "server_log": None,
        "discovery_reason": "service_control_unavailable",
    }

    if communicate_file_match == "casefold_ambiguous":
        details["discovery_reason"] = "communicate_file_casefold_ambiguous"
        return details
    if communicate_file_match == "comm_dir_not_found":
        details["discovery_reason"] = "communicate_dir_not_found"
        return details
    if communicate_file_match == "not_found":
        details["discovery_reason"] = "communicate_file_not_found"
        return details

    start_script = resolve_start_script_from_communicate_file(communicate_file)
    if not start_script:
        details["discovery_reason"] = "start_script_not_found"
        return details

    details["start_script"] = str(start_script)

    log_path = resolve_log_path_from_start_script(start_script)
    if not log_path or not log_path.is_file():
        details["discovery_reason"] = "server_log_not_found"
        return details

    details["server_log"] = str(log_path)
    details["discovery_reason"] = "resolved"
    return details


def main() -> int:
    parser = argparse.ArgumentParser(description="Resolve OpenAI-compatible model-serving evaluation parameters.")
    parser.add_argument("--model-url", default="http://127.0.0.1:8000")
    parser.add_argument("--omit-max-tokens-by-policy", action="store_true")
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--top-p", type=float)
    parser.add_argument("--top-k", type=int)
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--timeout-seconds", type=int)
    args = parser.parse_args()

    try:
        payload = fetch_models_payload(args.model_url)
        model_id, models_max_model_len, models_api_model_weight_path = extract_model_info(payload)
        service_control = discover_service_control(model_id)
        start_script = Path(service_control["start_script"]) if service_control.get("start_script") else None
        model_weight_path_info = detect_model_weight_path(
            start_script,
            models_api_model_weight_path,
        )
        generation_config, generation_config_path = load_generation_config(
            model_weight_path_info.get("value")
        )
        service_deployment = detect_service_deployment(start_script)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.batch_size is not None:
        batch_size_info: Dict[str, Any] = {
            "value": args.batch_size,
            "source": "user",
        }
    else:
        batch_size_info = {"value": None, "source": "omitted"}

    timeout_value = args.timeout_seconds if args.timeout_seconds is not None else DEFAULT_TIMEOUT_SECONDS
    timeout_source = "user" if args.timeout_seconds is not None else "default"

    result = {
        "model_url": args.model_url,
        "model_id": model_id,
        "model_weight_path": model_weight_path_info.get("value"),
        "model_weight_path_source": model_weight_path_info.get("source"),
        "generation_config_path": generation_config_path,
        "max_model_len": models_max_model_len,
        "service_deployment": service_deployment,
        "service_control": service_control,
        "sampling_parameter_candidates": {
            "temperature": resolve_sampling_parameter_candidate(args.temperature, generation_config, "temperature"),
            "top_p": resolve_sampling_parameter_candidate(args.top_p, generation_config, "top_p"),
            "top_k": resolve_sampling_parameter_candidate(args.top_k, generation_config, "top_k"),
        },
        "parameters": {
            "max_tokens": resolve_max_tokens(args.max_tokens, args.omit_max_tokens_by_policy),
            "batch_size": batch_size_info,
            "timeout_seconds": {
                "value": timeout_value,
                "source": timeout_source,
            },
        },
    }

    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
