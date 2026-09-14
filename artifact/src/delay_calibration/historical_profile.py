"""Build the TravisTorrent historical profile used to select pilot workloads.

The historical corpus defines representative duration/size/era targets.  It
does not identify concurrent queueing coefficients because occupancy and
available worker capacity are absent from TravisTorrent.
"""

from __future__ import annotations

import argparse
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import pyarrow.parquet as pq

from ..data.common import sha256_file, utc_now, write_json


QUANTILES = (0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99)


def weighted_quantile(
    values: Iterable[float], weights: Iterable[float], quantile: float
) -> float:
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be between zero and one")
    pairs = sorted(
        (float(value), float(weight))
        for value, weight in zip(values, weights)
        if math.isfinite(float(value)) and math.isfinite(float(weight)) and float(weight) > 0
    )
    if not pairs:
        raise ValueError("weighted quantile requires at least one positive-weight value")
    target = quantile * sum(weight for _, weight in pairs)
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= target:
            return value
    return pairs[-1][0]


def _quantile_summary(rows: list[dict[str, Any]]) -> dict[str, float]:
    values = [float(row["duration_seconds_max"]) for row in rows]
    weights = [float(row.get("sampling_weight") or 1.0) for row in rows]
    return {
        f"p{int(fraction * 100):02d}_seconds": weighted_quantile(values, weights, fraction)
        for fraction in QUANTILES
    }


def build_profile(
    sample_path: Path, *, language: str = "python", expected_rows: int | None = None
) -> dict[str, Any]:
    sample_path = Path(sample_path).expanduser().resolve()
    required = {
        "build_id", "project", "project_fold", "language", "eligible", "duration_seconds_max",
        "sampling_weight", "project_size_stratum", "era", "status", "job_count",
        "source_version", "sample_seed",
    }
    schema_names = set(pq.read_schema(sample_path).names)
    missing = sorted(required - schema_names)
    if missing:
        raise ValueError(f"TravisTorrent sample is missing required columns: {missing}")
    rows = pq.read_table(sample_path, columns=sorted(required)).to_pylist()
    if expected_rows is not None and len(rows) != expected_rows:
        raise ValueError(f"Expected {expected_rows} TravisTorrent sample rows, found {len(rows)}")
    build_ids = [str(row.get("build_id") or "") for row in rows]
    if "" in build_ids or len(set(build_ids)) != len(build_ids):
        raise ValueError("TravisTorrent sample requires unique non-empty build_id values")
    selected = [
        row for row in rows
        if row.get("eligible") is True
        and row.get("duration_seconds_max") is not None
        and float(row["duration_seconds_max"]) > 0
        and row.get("sampling_weight") is not None
        and math.isfinite(float(row["sampling_weight"]))
        and float(row["sampling_weight"]) > 0
        and bool(row.get("project"))
        and row.get("project_fold") in {"train", "validation", "test"}
        and (not language or str(row.get("language") or "").lower() == language.lower())
    ]
    if not selected:
        raise ValueError(f"No eligible positive-duration rows for language={language!r}")

    folds_by_project: dict[str, set[str]] = defaultdict(set)
    for row in selected:
        folds_by_project[str(row["project"])].add(str(row["project_fold"]))
    leaking = sorted(project for project, folds in folds_by_project.items() if len(folds) != 1)
    if leaking:
        raise ValueError(f"Project-level fold leakage detected for {len(leaking)} projects")
    source_versions = {str(row["source_version"]) for row in selected}
    sample_seeds = {str(row["sample_seed"]) for row in selected}
    if len(source_versions) != 1 or len(sample_seeds) != 1:
        raise ValueError("Historical profile requires one source version and one sample seed")

    strata: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in selected:
        strata[f"{row['project_size_stratum']}|{row['era']}"].append(row)
    fold_counts = Counter(str(row["project_fold"]) for row in selected)
    status_counts = Counter(str(row.get("status") or "unknown") for row in selected)
    job_counts = [int(row.get("job_count") or 0) for row in selected]
    duration = _quantile_summary(selected)
    return {
        "schema": "pact.travistorrent.historical-profile/v1",
        "generated_at": utc_now(),
        "role": "historical workload prior; not a direct concurrency calibration",
        "source": {
            "path": sample_path.as_posix(),
            "sha256": sha256_file(sample_path),
            "rows": len(rows),
            "source_versions": sorted(source_versions),
            "sample_seeds": sorted(sample_seeds),
        },
        "selection": {
            "language": language or "all",
            "eligible_positive_duration_rows": len(selected),
            "excluded_from_profile_rows": len(rows) - len(selected),
            "projects": len(folds_by_project),
            "project_fold_leakage": False,
        },
        "duration_metric": "duration_seconds_max",
        "weighted_duration_quantiles": duration,
        "runtime_bands": {
            "short": {"maximum_seconds": duration["p25_seconds"]},
            "medium": {
                "minimum_exclusive_seconds": duration["p25_seconds"],
                "maximum_seconds": duration["p75_seconds"],
            },
            "long": {"minimum_exclusive_seconds": duration["p75_seconds"]},
        },
        "fold_rows": dict(sorted(fold_counts.items())),
        "fold_projects": dict(sorted(Counter(next(iter(folds)) for folds in folds_by_project.values()).items())),
        "status_rows": dict(sorted(status_counts.items())),
        "job_count": {
            "minimum": min(job_counts),
            "maximum": max(job_counts),
            "median": sorted(job_counts)[len(job_counts) // 2],
        },
        "strata": {
            key: {"rows": len(group), "weighted_duration_quantiles": _quantile_summary(group)}
            for key, group in sorted(strata.items())
        },
        "workload_selection_contract": {
            "calibration_workloads": 6,
            "held_out_workloads": 2,
            "held_out_repository_disjoint": True,
            "required_runtime_classes": ["short", "medium", "long"],
            "required_size_strata": ["small", "medium", "large"],
            "primary_resource_class": "TEST_CI",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile the frozen TravisTorrent delay sample")
    parser.add_argument(
        "--sample", type=Path, default=Path("data/normalized/travis_delay_sample.parquet")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("data/delay_pilot/travis_historical_profile.json")
    )
    parser.add_argument("--language", default="python")
    parser.add_argument("--expected-sample-rows", type=int, default=50_000)
    args = parser.parse_args(argv)
    payload = build_profile(
        args.sample, language=args.language, expected_rows=args.expected_sample_rows
    )
    write_json(args.output, payload)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
