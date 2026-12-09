#!/usr/bin/env python3
"""Prepare an isolated aisbench_auto_tools_prefix working copy."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path


REQUIRED_FILES = {
    "aisbench_test.py",
    "config.py",
    "default_api.py",
    "generate_dataset.py",
    "save_file.py",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-dir", required=True, type=Path)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--model-path", required=True)
    parser.add_argument("--host-ip", required=True)
    parser.add_argument("--host-port", required=True, type=int)
    parser.add_argument("--work-path", required=True, type=Path,
                        help="Location reported by pip show ais-bench-benchmark")
    parser.add_argument("--pod-info", action="append", default=[],
                        help="Metrics endpoint as host:port; repeat for each endpoint")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    tool_dir = args.tool_dir.expanduser().resolve()
    run_dir = args.run_dir.expanduser().resolve()
    if not tool_dir.is_dir():
        raise SystemExit(f"Tool directory does not exist: {tool_dir}")
    if run_dir == tool_dir or (run_dir.exists() and (
        not run_dir.is_dir() or any(run_dir.iterdir())
    )):
        raise SystemExit(f"Choose a new or empty run directory: {run_dir}")

    sources = sorted(tool_dir.glob("*.py"))
    corpus = tool_dir / "GSM8K.jsonl"
    missing = REQUIRED_FILES - {source.name for source in sources if source.is_file()}
    # Older versions can generate data without the bundled corpus.
    generator = tool_dir / "generate_dataset.py"
    if generator.is_file() and corpus.name in generator.read_text(encoding="utf-8"):
        if not corpus.is_file():
            missing.add(corpus.name)
    if missing:
        raise SystemExit(f"Missing required tool files: {', '.join(sorted(missing))}")
    if corpus.is_file():
        sources.append(corpus)

    datasets = run_dir / "datasets"
    outputs = run_dir / "outputs"
    values = {
        "DATASET_PATH": str(datasets),
        "WORK_PATH": str(args.work_path.expanduser().resolve()),
        "MODEL_NAME": args.model_name,
        "MODEL_PATH": args.model_path,
        "HOST_IP": args.host_ip,
        "HOST_PORT": str(args.host_port),
        "OUTPUT_DIR": str(outputs),
        "POD_INFO": args.pod_info,
        "API_KEY": "",
    }
    config_text = (tool_dir / "config.py").read_text(encoding="utf-8")
    for name, value in values.items():
        pattern = rf"(?m)^{re.escape(name)}[ \t]*=.*$"
        config_text, count = re.subn(
            pattern, lambda _: f"{name} = {value!r}", config_text
        )
        if count != 1:
            raise SystemExit(f"Expected one {name} assignment in config.py, found {count}")
    compile(config_text, str(run_dir / "config.py"), "exec")

    run_dir.mkdir(parents=True, exist_ok=True)
    for source in sources:
        if source.name != "config.py":
            shutil.copy2(source, run_dir / source.name)
    datasets.mkdir()
    outputs.mkdir()
    (run_dir / "config.py").write_text(config_text, encoding="utf-8", newline="\n")
    del values["API_KEY"]
    snapshot = {
        "tool_dir": str(tool_dir),
        "run_dir": str(run_dir),
        "copied_files": [source.name for source in sources if source.name != "config.py"],
        **values,
    }
    (run_dir / "run_config.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Prepared {run_dir}")


if __name__ == "__main__":
    main()
