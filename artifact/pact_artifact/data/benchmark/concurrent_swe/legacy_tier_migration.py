"""Recompute legacy overlap episodes without using absolute tier for selection.

The historical LOW/MEDIUM/HIGH value is retained only as provenance.  H metrics are
reconstructed from task IDs and target files so stale persisted metrics cannot leak
into the density protocol.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import pyarrow.parquet as pq

from .workload_revision.core import digest, read_rows, write_json, write_rows

SCHEMA = "pact.swesmith-legacy-tier-migration/v1"
METRIC_FIELDS = (
    "m",
    "q",
    "delta",
    "rho",
    "average_degree",
    "degree_min",
    "degree_median",
    "degree_max",
    "max_degree_fraction",
    "connected_component_count",
    "lcc_fraction",
    "isolated_tasks",
    "distinct_target_file_count",
)


def _legacy_tier(m: int, n: int) -> str:
    """Name the historical tier only for a migration comparison field."""

    return "LOW" if 3 * m < n else ("MEDIUM" if 3 * m < 2 * n else "HIGH")


def _quantile(values: Sequence[int], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower, upper = math.floor(position), math.ceil(position)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def _compute_h_metrics(task_ids: Sequence[str], targets: Mapping[str, Iterable[str]]) -> dict[str, object]:
    if not task_ids or len(task_ids) != len(set(task_ids)):
        raise ValueError("empty episode or duplicate task")
    files = {task: set(targets[task]) for task in task_ids}
    if any(not values for values in files.values()):
        raise ValueError("target_files must be non-empty for every task")

    adjacency = {task: set() for task in task_ids}
    for left, right in itertools.combinations(task_ids, 2):
        if files[left] & files[right]:
            adjacency[left].add(right)
            adjacency[right].add(left)

    degrees_by_task = {task: len(neighbors) for task, neighbors in adjacency.items()}
    degrees = list(degrees_by_task.values())
    unseen = set(task_ids)
    components: list[int] = []
    while unseen:
        root = min(unseen)
        unseen.remove(root)
        stack = [root]
        size = 0
        while stack:
            task = stack.pop()
            size += 1
            neighbors = adjacency[task] & unseen
            unseen.difference_update(neighbors)
            stack.extend(sorted(neighbors))
        components.append(size)

    n = len(task_ids)
    m = sum(degree > 0 for degree in degrees)
    q = sum(degrees) // 2
    return {
        "N": n,
        "m": m,
        "q": q,
        "actual_delta": m / n,
        "rho": 2 * q / (n * (n - 1)) if n > 1 else 0.0,
        "average_degree": 2 * q / n,
        "degree_min": min(degrees),
        "degree_median": _quantile(degrees, 0.5),
        "degree_max": max(degrees),
        "max_degree_fraction": max(degrees) / (n - 1) if n > 1 else 0.0,
        "degrees": sorted(degrees),
        "component_sizes": sorted(components, reverse=True),
        "connected_component_count": len(components),
        "lcc_fraction": max(components) / n,
        "isolated_tasks": n - m,
        "distinct_target_file_count": len(set().union(*files.values())),
    }


def _task_ids(row: Mapping[str, object]) -> list[str]:
    value = row.get("task_ids")
    if value is None:
        encoded = row.get("task_ids_json")
        if not isinstance(encoded, str):
            raise ValueError("malformed task IDs")
        value = json.loads(encoded)
    if not isinstance(value, (list, tuple)) or not all(isinstance(task, str) and task for task in value):
        raise ValueError("task IDs must be a nonempty list of strings")
    return list(value)


def migrate_episode(
    row: Mapping[str, object],
    nodes: Mapping[str, Mapping[str, object]],
    bases: Mapping[str, str],
) -> dict[str, object]:
    """Recompute one episode and quarantine its legacy tier annotation."""

    repository = row.get("repository_id")
    base = row.get("base_commit_full", row.get("base_commit"))
    if not isinstance(repository, str) or not isinstance(base, str):
        raise ValueError("missing repository or full base commit")
    if repository not in bases or bases[repository] != base:
        raise ValueError("repo/base outside pinned Frozen-64")

    task_ids = _task_ids(row)
    if len(task_ids) != row.get("N"):
        raise ValueError("N differs from task count")
    if len(task_ids) != len(set(task_ids)):
        raise ValueError("duplicate task ID")
    for task_id in task_ids:
        node = nodes.get(task_id)
        if node is None:
            raise ValueError(f"task {task_id} is absent from H nodes")
        if (node.get("repository_id"), node.get("base_commit_full")) != (repository, base):
            raise ValueError(f"task {task_id} violates pinned repo/base identity")

    computed = _compute_h_metrics(task_ids, {task: nodes[task]["target_files"] for task in task_ids})
    mismatches: list[str] = []
    for field in METRIC_FIELDS:
        old_field = "delta" if field == "delta" else field
        if old_field not in row or row[old_field] is None:
            continue
        if abs(float(row[old_field]) - float(computed["actual_delta" if field == "delta" else field])) > 1e-10:
            mismatches.append(field)

    legacy_tier = row.get("tier", row.get("absolute_tier"))
    expected_legacy_tier = _legacy_tier(int(computed["m"]), int(computed["N"]))
    migrated = dict(row)
    migrated.pop("tier", None)
    migrated.pop("absolute_tier", None)
    migrated.pop("task_ids_json", None)
    for field in METRIC_FIELDS:
        if field in migrated:
            migrated[f"legacy_{field}"] = migrated.pop(field)
    migrated["legacy_tier"] = legacy_tier
    migrated["legacy_tier_status"] = (
        "QUARANTINED_LEGACY" if legacy_tier is not None else "ABSENT_LEGACY_TIER"
    )
    migrated["legacy_tier_expected"] = expected_legacy_tier
    migrated["legacy_tier_consistent"] = legacy_tier in (None, expected_legacy_tier)
    migrated.update(computed)
    migrated["density_band"] = None
    migrated["production_eligible"] = False
    migrated["recompute_status"] = "PASS" if not mismatches else "STALE_METRIC_RECOMPUTED"
    migrated["metric_mismatches"] = mismatches
    migrated["metric_mismatch_count"] = len(mismatches)
    migrated["recomputed_episode_id"] = digest(
        [repository, base, sorted(task_ids)]
    )
    return migrated


def validate_candidate_pool(
    episodes: Sequence[Mapping[str, object]], task_pool: Sequence[str], budget: int
) -> dict[str, object]:
    """Require exact task-pool/episode-union equality and enforce the hard budget."""

    pool = list(task_pool)
    if len(pool) != len(set(pool)):
        raise ValueError("candidate task pool contains duplicate task IDs")
    union: set[str] = set()
    for episode in episodes:
        ids = _task_ids(episode)
        if len(ids) != len(set(ids)):
            raise ValueError("episode contains duplicate task IDs")
        union.update(ids)
    if len(union) > budget:
        raise ValueError(f"task budget exceeded: {len(union)} > {budget}")
    if union != set(pool):
        raise ValueError(
            f"candidate task pool differs from episode union: "
            f"missing={len(union - set(pool))}, extra={len(set(pool) - union)}"
        )
    return {
        "unique_tasks": len(union),
        "task_pool_rows": len(pool),
        "episode_union_rows": len(union),
        "membership_exact": True,
        "budget": budget,
        "budget_status": "BUDGET_MET" if len(union) <= budget else "BUDGET_EXCEEDED",
    }


def _sha256(path: Path) -> str:
    return hashlib.file_digest(path.open("rb"), "sha256").hexdigest()


def run_migration(
    *,
    episode_path: str | Path,
    task_pool_path: str | Path,
    h_nodes_path: str | Path,
    selected_repositories_path: str | Path,
    output_root: str | Path,
    budget: int = 3000,
) -> dict[str, object]:
    """Write a derived migration artifact without modifying any source artifact."""

    episode_path = Path(episode_path).resolve()
    task_pool_path = Path(task_pool_path).resolve()
    h_nodes_path = Path(h_nodes_path).resolve()
    selected_repositories_path = Path(selected_repositories_path).resolve()
    output_root = Path(output_root).resolve()
    inputs = {
        "episodes": episode_path,
        "task_pool": task_pool_path,
        "h_nodes": h_nodes_path,
        "selected_repositories": selected_repositories_path,
    }
    if any(not path.is_file() for path in inputs.values()):
        missing = [name for name, path in inputs.items() if not path.is_file()]
        raise FileNotFoundError(f"missing migration inputs: {missing}")

    repositories = read_rows(selected_repositories_path, ["repository_id", "base_commit_full"])
    bases = {row["repository_id"]: row["base_commit_full"] for row in repositories}
    if len(repositories) != 64 or len(bases) != 64:
        raise ValueError("Frozen-64 repository identity cardinality violation")

    node_rows = read_rows(h_nodes_path, ["instance_id", "repository_id", "base_commit_full", "target_files"])
    nodes = {row["instance_id"]: row for row in node_rows}
    if len(nodes) != len(node_rows):
        raise ValueError("duplicate H node task ID")
    for node in node_rows:
        if bases.get(node["repository_id"]) != node["base_commit_full"]:
            raise ValueError("H node base differs from Frozen-64")

    episodes = read_rows(episode_path)
    pool_rows = read_rows(task_pool_path, ["task_id", "repository_id", "base_commit_full"])
    pool_result = validate_candidate_pool(episodes, [row["task_id"] for row in pool_rows], budget)
    migrated = [migrate_episode(row, nodes, bases) for row in episodes]

    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty output: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    write_rows(output_root / "data/legacy_migrated_episode_metrics.parquet", migrated)
    write_rows(output_root / "data/candidate_task_pool.parquet", pool_rows)

    mismatch_counts = Counter(
        status for status in (row["recompute_status"] for row in migrated)
    )
    tier_counts = Counter(
        row["legacy_tier"] for row in migrated if row["legacy_tier"] is not None
    )
    inventory = [
        {
            "name": name,
            "path": str(path),
            "sha256": _sha256(path),
            "bytes": path.stat().st_size,
        }
        for name, path in inputs.items()
    ]
    write_json(output_root / "inputs/input_inventory.json", inventory)
    report = {
        "schema": SCHEMA,
        "status": "PASS",
        "source_artifacts_modified": False,
        "episodes": len(migrated),
        "unique_repositories": len({row["repository_id"] for row in migrated}),
        "legacy_tier_counts": dict(sorted(tier_counts.items())),
        "recompute_status_counts": dict(sorted(mismatch_counts.items())),
        "legacy_tier_is_selection_key": False,
        "density_band_assigned": False,
        "production_eligible_rows": 0,
        "candidate_pool": pool_result,
        "inputs": inventory,
        "source_note": "legacy absolute tiers are quarantined; H metrics recomputed from task IDs and target_files",
    }
    write_json(output_root / "reports/legacy_tier_migration.json", report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--task-pool", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--selected-repositories", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--budget", type=int, default=3000)
    args = parser.parse_args(argv)
    print(json.dumps(run_migration(
        episode_path=args.episodes,
        task_pool_path=args.task_pool,
        h_nodes_path=args.h_nodes,
        selected_repositories_path=args.selected_repositories,
        output_root=args.output_root,
        budget=args.budget,
    ), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
