"""Deterministic, leakage-safe TravisTorrent build sampling."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ...common import sha256_file, utc_now, write_json


SAMPLE_SIZE = 50_000
SEED = "travistorrent-delay-v1"


def allocate_counts(population: dict[str, int], budget: int) -> dict[str, int]:
    if budget < 0 or budget > sum(population.values()):
        raise ValueError("sample budget must be between zero and the population size")
    if not population:
        return {}
    quotas = {key: budget * value / sum(population.values()) for key, value in population.items()}
    counts = {key: int(quota) for key, quota in quotas.items()}
    remainder = budget - sum(counts.values())
    order = sorted(population, key=lambda key: (-(quotas[key] - counts[key]), key))
    for key in order[:remainder]:
        counts[key] += 1
    return counts


def _hash_int(value: str, seed: str) -> int:
    return int(hashlib.sha256(f"{seed}\0{value}".encode("utf-8")).hexdigest(), 16)


def project_fold(project: str | None, seed: str = SEED) -> str:
    bucket = _hash_int(project or "<missing>", f"{seed}:project") % 100
    return "train" if bucket < 80 else "validation" if bucket < 90 else "test"


def _stratum(row: dict[str, Any]) -> str:
    return f"{row.get('project_size_stratum') or 'unknown'}|{row.get('era') or 'unknown'}"


def make_sample(builds_path: Path, output_path: Path, metadata_path: Path, *, size: int = SAMPLE_SIZE) -> dict[str, Any]:
    rows = pq.read_table(builds_path).to_pylist()
    if len({row.get("build_id") for row in rows}) != len(rows):
        raise ValueError("build table contains duplicate build_id values")
    if size > len(rows):
        raise ValueError(f"requested {size} builds but only {len(rows)} are available")
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_stratum[_stratum(row)].append(row)
    allocation = allocate_counts({key: len(value) for key, value in by_stratum.items()}, size)
    selected: list[dict[str, Any]] = []
    for key, candidates in sorted(by_stratum.items()):
        candidates.sort(key=lambda row: _hash_int(str(row["build_id"]), SEED))
        selected.extend(candidates[: allocation[key]])
    selected.sort(key=lambda row: str(row["build_id"]))
    sample_schema = pa.schema(list(pq.read_schema(builds_path)) + [
        ("sample_stratum", pa.string()), ("inclusion_probability", pa.float64()),
        ("sampling_weight", pa.float64()), ("project_fold", pa.string()),
        ("sample_seed", pa.string()),
    ])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    enriched = []
    for row in selected:
        key = _stratum(row)
        population = len(by_stratum[key])
        count = allocation[key]
        enriched.append({
            **row, "sample_stratum": key,
            "inclusion_probability": count / population if population else None,
            "sampling_weight": population / count if count else None,
            "project_fold": project_fold(row.get("project")), "sample_seed": SEED,
        })
    pq.write_table(pa.Table.from_pylist(enriched, schema=sample_schema), output_path, compression="zstd")
    metadata = {
        "schema": "pact.travistorrent.sample/v1", "generated_at": utc_now(),
        "source_builds": {"path": builds_path.as_posix(), "sha256": sha256_file(builds_path), "rows": len(rows)},
        "sample": {"path": output_path.as_posix(), "sha256": sha256_file(output_path), "rows": len(enriched), "seed": SEED},
        "allocation": allocation, "population_by_stratum": {key: len(value) for key, value in sorted(by_stratum.items())},
        "fold_rule": "project-level SHA256 bucket: train <80, validation <90, test otherwise",
        "weight_rule": "inverse inclusion probability within project_size_stratum x era",
    }
    write_json(metadata_path, metadata)
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the deterministic TravisTorrent delay sample")
    parser.add_argument("--builds", type=Path, default=Path("data/normalized/travis_builds.parquet"))
    parser.add_argument("--output", type=Path, default=Path("data/normalized/travis_delay_sample.parquet"))
    parser.add_argument("--metadata", type=Path, default=Path("data/metadata/travis_delay_sample.json"))
    parser.add_argument("--size", type=int, default=SAMPLE_SIZE)
    args = parser.parse_args()
    print(json.dumps(make_sample(args.builds, args.output, args.metadata, size=args.size), indent=2))


if __name__ == "__main__":
    main()
