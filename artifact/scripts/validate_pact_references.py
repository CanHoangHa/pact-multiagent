"""Verify that repeated PACT reference rows agree across production releases."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

KEY_FIELDS = ("manifest_checksum", "gamma", "seed_slot", "repetition_index")
VALUE_FIELDS = (
    "repository",
    "revision",
    "parameters_checksum",
    "task_count",
    "interaction_density",
    "validation_capacity",
    "modeled_social_cost",
    "congestion_cost",
    "conflict_cost",
    "realized_exposure",
    "normalized_realized_exposure",
    "peak_worker_occupancy",
    "mean_worker_occupancy",
    "peak_resource_occupancy",
    "decisions",
    "activation_count",
    "termination",
    "status",
    "cost_reference_discrepancy",
)


def _load(paths: list[str]) -> dict[tuple[str, ...], tuple[str, ...]]:
    rows: dict[tuple[str, ...], tuple[str, ...]] = {}
    for path in paths:
        with Path(path).open("r", encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("method") != "pact":
                    continue
                missing = [field for field in (*KEY_FIELDS, *VALUE_FIELDS) if field not in row]
                if missing:
                    raise ValueError(f"PACT row is missing fields {missing}")
                key = tuple(row[field] for field in KEY_FIELDS)
                if key in rows:
                    raise ValueError(f"duplicate PACT reference cell: {key}")
                rows[key] = tuple(row[field] for field in VALUE_FIELDS)
    if not rows:
        raise ValueError("PACT reference input contains no PACT rows")
    return rows


def compare(
    primary_paths: list[str], core_paths: list[str], log_linear_paths: list[str]
) -> dict[str, object]:
    primary = _load(primary_paths)
    core = _load(core_paths)
    log_linear = _load(log_linear_paths)
    if set(core) != set(primary):
        raise ValueError(
            "core-ablation PACT coverage differs from primary: "
            f"missing={len(set(primary) - set(core))}, extra={len(set(core) - set(primary))}"
        )
    if not set(log_linear) <= set(primary):
        raise ValueError(
            "log-linear PACT coverage contains cells outside primary: "
            f"extra={len(set(log_linear) - set(primary))}"
        )
    for name, rows in (("core-ablation", core), ("log-linear", log_linear)):
        mismatches = [key for key in rows if rows[key] != primary[key]]
        if mismatches:
            raise ValueError(
                f"{name} PACT metrics differ from primary in {len(mismatches)} cells; "
                f"sample={mismatches[:3]}"
            )
    return {
        "schema_version": "1.0.0",
        "status": "PASS",
        "primary_cells": len(primary),
        "core_ablation_overlap": len(core),
        "log_linear_overlap": len(log_linear),
        "key_fields": list(KEY_FIELDS),
        "compared_fields": list(VALUE_FIELDS),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary-input", action="append", required=True)
    parser.add_argument("--core-input", action="append", required=True)
    parser.add_argument("--log-linear-input", action="append", required=True)
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    try:
        report = compare(
            args.primary_input, args.core_input, args.log_linear_input
        )
    except (OSError, ValueError) as error:
        print(f"PACT reference validation refused: {error}", file=sys.stderr)
        return 2
    payload = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
