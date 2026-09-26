"""Fail-closed ETA and disk gate for one release shard before dispatch."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


def _positive_number(value: object, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field} must be a positive finite number") from error
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{field} must be a positive finite number")
    return number


def expected_release_cells(
    release_set: Mapping[str, Any], run_id: str
) -> tuple[int, int]:
    releases = release_set.get("releases")
    if not isinstance(releases, Sequence) or isinstance(releases, (str, bytes)):
        raise ValueError("release set lacks releases")
    normalized = [item for item in releases if isinstance(item, Mapping)]
    if len(normalized) != len(releases):
        raise ValueError("release set contains an invalid release record")
    matches = [item for item in normalized if item.get("run_id") == run_id]
    if len(matches) != 1:
        raise ValueError("run_id must identify exactly one release shard")
    try:
        shard_cells = int(matches[0]["cell_count"])
        total_cells = sum(int(item["cell_count"]) for item in normalized)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("release set contains an invalid cell_count") from error
    if shard_cells <= 0 or total_cells <= 0:
        raise ValueError("release cell counts must be positive")
    return shard_cells, total_cells


def evaluate_readiness(
    *,
    run_id: str,
    expected_cells: int,
    release_total_cells: int,
    sample_cells: int,
    sample_seconds: float,
    sample_bytes: int,
    free_bytes: int,
    reserve_bytes: int,
    max_hours: float,
    disk_safety_factor: float = 1.25,
    minimum_sample_cells: int = 1_000,
) -> dict[str, Any]:
    for value, field in (
        (expected_cells, "expected_cells"),
        (release_total_cells, "release_total_cells"),
        (sample_cells, "sample_cells"),
        (sample_seconds, "sample_seconds"),
        (sample_bytes, "sample_bytes"),
        (free_bytes, "free_bytes"),
        (max_hours, "max_hours"),
        (disk_safety_factor, "disk_safety_factor"),
        (minimum_sample_cells, "minimum_sample_cells"),
    ):
        _positive_number(value, field)
    if reserve_bytes < 0:
        raise ValueError("reserve_bytes must be non-negative")
    if sample_cells > expected_cells:
        raise ValueError("sample_cells cannot exceed expected_cells")

    cells_per_second = sample_cells / sample_seconds
    eta_hours = expected_cells / cells_per_second / 3600.0
    bytes_per_cell = sample_bytes / sample_cells
    projected_output_bytes = math.ceil(
        bytes_per_cell * expected_cells * disk_safety_factor
    )
    required_free_bytes = projected_output_bytes + reserve_bytes
    errors: list[str] = []
    if sample_cells < minimum_sample_cells:
        errors.append("sample_too_small")
    if eta_hours > max_hours:
        errors.append("projected_eta_exceeds_limit")
    if required_free_bytes > free_bytes:
        errors.append("projected_output_exceeds_free_disk_after_reserve")

    return {
        "schema": "pact.dispatch-readiness/v1",
        "run_id": run_id,
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "release_total_cells": release_total_cells,
        "expected_cells": expected_cells,
        "sample": {
            "cells": sample_cells,
            "seconds": sample_seconds,
            "bytes": sample_bytes,
        },
        "projection": {
            "cells_per_second": cells_per_second,
            "eta_hours": eta_hours,
            "bytes_per_cell": bytes_per_cell,
            "disk_safety_factor": disk_safety_factor,
            "output_bytes": projected_output_bytes,
            "reserve_bytes": reserve_bytes,
            "required_free_bytes": required_free_bytes,
            "observed_free_bytes": free_bytes,
            "max_hours": max_hours,
            "minimum_sample_cells": minimum_sample_cells,
        },
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-set", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sample-cells", type=int, required=True)
    parser.add_argument("--sample-seconds", type=float, required=True)
    parser.add_argument("--sample-bytes", type=int, required=True)
    parser.add_argument("--free-bytes", type=int, required=True)
    parser.add_argument("--reserve-bytes", type=int, default=20 * 1024**3)
    parser.add_argument("--max-hours", type=float, required=True)
    parser.add_argument("--disk-safety-factor", type=float, default=1.25)
    parser.add_argument("--minimum-sample-cells", type=int, default=1_000)
    parser.add_argument("--output")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        release_set_path = Path(args.release_set)
        release_set = json.loads(release_set_path.read_text(encoding="utf-8"))
        if not isinstance(release_set, Mapping):
            raise ValueError("release set must contain an object")
        expected_cells, release_total_cells = expected_release_cells(
            release_set, args.run_id
        )
        report = evaluate_readiness(
            run_id=args.run_id,
            expected_cells=expected_cells,
            release_total_cells=release_total_cells,
            sample_cells=args.sample_cells,
            sample_seconds=args.sample_seconds,
            sample_bytes=args.sample_bytes,
            free_bytes=args.free_bytes,
            reserve_bytes=args.reserve_bytes,
            max_hours=args.max_hours,
            disk_safety_factor=args.disk_safety_factor,
            minimum_sample_cells=args.minimum_sample_cells,
        )
        report["release_set_sha256"] = hashlib.sha256(
            release_set_path.read_bytes()
        ).hexdigest()
    except (OSError, json.JSONDecodeError, ValueError) as error:
        report = {
            "schema": "pact.dispatch-readiness/v1",
            "run_id": getattr(args, "run_id", ""),
            "status": "FAIL",
            "errors": [str(error)],
        }
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        output = Path(args.output)
        if output.exists():
            print(f"readiness output already exists: {output}")
            return 2
        output.write_text(encoded, encoding="utf-8", newline="\n")
    print(encoded, end="")
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
