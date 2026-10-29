#!/usr/bin/env python3
"""Query curated dataset-to-tool recommendations."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Optional


DEFAULT_CSV = Path(__file__).resolve().parent / "data" / "dataset_tool_recommendations.csv"
REQUIRED_COLUMNS = {"dataset", "dataset_aliases", "recommended_tool"}


def normalize_dataset_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    return re.sub(r"[\s._\-/]+", "", normalized)


def split_aliases(value: str) -> List[str]:
    return [item.strip() for item in value.split("|") if item.strip()]


def load_rows(csv_path: Path) -> List[Dict[str, str]]:
    if not csv_path.exists():
        raise FileNotFoundError(f"recommendation CSV not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or [])
        missing = REQUIRED_COLUMNS - fieldnames
        if missing:
            raise ValueError(f"recommendation CSV missing columns: {', '.join(sorted(missing))}")
        return [{key: (value or "").strip() for key, value in row.items()} for row in reader]


def iter_match_values(row: Dict[str, str]) -> Iterable[tuple[str, str]]:
    dataset = row.get("dataset", "").strip()
    if dataset:
        yield "dataset", dataset
    for alias in split_aliases(row.get("dataset_aliases", "")):
        yield "dataset_aliases", alias


def find_match(rows: List[Dict[str, str]], query: str) -> tuple[Optional[Dict[str, str]], Optional[str], Optional[str], bool]:
    normalized_query = normalize_dataset_name(query)
    matches: List[tuple[Dict[str, str], str, str]] = []

    for row in rows:
        for field, value in iter_match_values(row):
            if normalize_dataset_name(value) == normalized_query:
                matches.append((row, field, value))
                break

    if not matches:
        return None, None, None, False
    if len(matches) > 1:
        return None, None, None, True

    row, field, value = matches[0]
    return row, field, value, False


def build_response(dataset: str, csv_path: Path) -> Dict[str, object]:
    rows = load_rows(csv_path)
    row, matched_field, matched_value, ambiguous = find_match(rows, dataset)

    if ambiguous:
        return {
            "matched": False,
            "ambiguous": True,
            "input": dataset,
            "selected_tool_source": None,
        }
    if row is None:
        return {
            "matched": False,
            "ambiguous": False,
            "input": dataset,
            "selected_tool_source": None,
        }

    return {
        "matched": True,
        "ambiguous": False,
        "input": dataset,
        "dataset": row["dataset"],
        "matched_field": matched_field,
        "matched_value": matched_value,
        "recommended_tool": row["recommended_tool"],
        "selected_tool_source": "curated_recommendation",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Query curated dataset-to-tool recommendations.")
    parser.add_argument("--dataset", required=True, help="Dataset name or alias to query.")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Recommendation CSV path.")
    args = parser.parse_args()

    try:
        response = build_response(args.dataset, args.csv)
    except Exception as exc:  # Keep CLI output machine-readable for agents.
        response = {"matched": False, "error": str(exc), "input": args.dataset, "selected_tool_source": None}
        print(json.dumps(response, ensure_ascii=False, sort_keys=True))
        return 2

    print(json.dumps(response, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
