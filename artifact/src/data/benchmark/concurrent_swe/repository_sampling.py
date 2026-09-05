"""Deterministic, clone-free SWE-smith sample construction."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Mapping

import pyarrow as pa
import pyarrow.parquet as pq

from ...common import sha256_file, utc_now, write_json

SAMPLE_VERSION = "pact.swesmith-interaction-graph-sample/v1"
DEFAULT_SEED = 20260905
TARGET_INSTANCES = 3000
TARGET_REPOSITORIES = 64


def _hash(seed: int, value: str) -> int:
    return int(hashlib.sha256(f"{seed}:{value}".encode()).hexdigest(), 16)


def _stratum(rank: int, total: int) -> str:
    if total <= 1: return "medium"
    if rank * 3 < total: return "small"
    if rank * 3 >= total * 2: return "large"
    return "medium"


def _allocate(total: int, weights: Mapping[str, int], minimum: int = 0) -> dict[str, int]:
    if not weights or total < sum(minimum for _ in weights): raise ValueError("allocation is infeasible")
    result = {key: minimum for key in weights}
    remaining = total - sum(result.values())
    weight_sum = sum(max(0, value) for value in weights.values())
    if weight_sum == 0: raise ValueError("allocation weights are empty")
    raw = {key: remaining * max(0, value) / weight_sum for key, value in weights.items()}
    result.update({key: result[key] + int(value) for key, value in raw.items()})
    left = total - sum(result.values())
    for key in sorted(weights, key=lambda k: (-(raw[k] - int(raw[k])), k))[:left]: result[key] += 1
    return result


def select_rows(rows: Iterable[Mapping], *, seed: int = DEFAULT_SEED,
                target_instances: int = TARGET_INSTANCES, target_repositories: int = TARGET_REPOSITORIES) -> tuple[list[dict], list[dict], dict]:
    rows = [dict(row) for row in rows if row.get("eligible", True) and row.get("repository_id")]
    if len({row["repository_id"] for row in rows}) < target_repositories: raise ValueError("not enough eligible repositories")
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for row in rows: by_repo[row["repository_id"]].append(row)
    ranked = sorted(by_repo, key=lambda repo: (len(by_repo[repo]), repo))
    strata: dict[str, list[str]] = defaultdict(list)
    for rank, repo in enumerate(ranked): strata[_stratum(rank, len(ranked))].append(repo)
    repo_quota = _allocate(target_repositories, {key: len(value) for key, value in strata.items()})
    selected_repos = [repo for key in ("small", "medium", "large") for repo in sorted(strata[key], key=lambda r: (-_hash(seed, r), r))[:repo_quota.get(key, 0)]]
    selected_repos.sort(key=lambda r: (strata[_stratum(ranked.index(r), len(ranked))][0] if False else _stratum(ranked.index(r), len(ranked)), r))
    repo_counts = {repo: len(by_repo[repo]) for repo in selected_repos}
    instance_quota = _allocate(target_instances, repo_counts, minimum=1)
    selected_instances = []
    for repo in selected_repos:
        candidates = sorted(by_repo[repo], key=lambda row: (_hash(seed, str(row.get("instance_id", row.get("source_record_id", "")))), str(row.get("instance_id", ""))))
        selected_instances.extend(candidates[:instance_quota[repo]])
    selected_instances.sort(key=lambda row: (row["repository_id"], str(row.get("instance_id", row.get("source_record_id", "")))))
    repo_rows = [{"repository_id": repo, "instance_count_population": repo_counts[repo], "selected_instance_count": instance_quota[repo], "repository_size_stratum": _stratum(ranked.index(repo), len(ranked)), "selection_seed": seed, "selection_version": SAMPLE_VERSION} for repo in selected_repos]
    for row in selected_instances:
        row["selection_seed"] = seed; row["selection_version"] = SAMPLE_VERSION; row["repository_size_stratum"] = _stratum(ranked.index(row["repository_id"]), len(ranked))
    manifest = {"selection_version": SAMPLE_VERSION, "seed": seed, "method": "eligible rows; repository-size strata from deterministic population instance-count rank because Git size is pending; stable SHA-256 order within strata/repositories", "target_instances": target_instances, "target_repositories": target_repositories, "selected_instances": len(selected_instances), "selected_repositories": len(selected_repos), "population_instances": len(rows), "population_repositories": len(by_repo)}
    return repo_rows, selected_instances, manifest


def sample_file(source: Path, output_root: Path, *, seed: int = DEFAULT_SEED, target_instances: int = TARGET_INSTANCES, target_repositories: int = TARGET_REPOSITORIES) -> dict:
    table = pq.read_table(source)
    repo_rows, instance_rows, manifest = select_rows(table.to_pylist(), seed=seed, target_instances=target_instances, target_repositories=target_repositories)
    output_root.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(repo_rows), output_root / "selected_swesmith_repositories.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist(instance_rows), output_root / "selected_swesmith_instances.parquet", compression="zstd")
    manifest.update({"created_at": utc_now(), "source": {"path": source.as_posix(), "sha256": sha256_file(source), "rows": len(table)}, "outputs": {name: {"path": (output_root / name).as_posix(), "sha256": sha256_file(output_root / name)} for name in ("selected_swesmith_repositories.parquet", "selected_swesmith_instances.parquet")}})
    write_json(output_root / "selection_manifest.json", manifest)
    return manifest
