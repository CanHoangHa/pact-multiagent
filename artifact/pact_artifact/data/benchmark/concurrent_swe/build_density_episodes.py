"""Build deterministic repository-conditioned density episodes from a frozen pool."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import pyarrow.parquet as pq

from .workload_revision.core import digest, read_rows, sha256, write_json, write_rows


SCHEMA = "pact.swesmith-density-episode-workload/v1"
N_LEVELS = (4, 8, 16, 32)
QUANTILES = (("q10", 0.10), ("q25", 0.25), ("q50", 0.50), ("q75", 0.75), ("q90", 0.90))
DEFAULT_ATTEMPTS = 256


def _seed(namespace: str, seed: int, repository: str, n: int) -> int:
    value = f"{namespace}:{seed}:{repository}:{n}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(value).digest()[:8], "big") % (2**63 - 1)


def _quantile(values: Sequence[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower, upper = int(position), int(position + 0.999999999)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def _metrics(task_ids: Sequence[str], adjacency: Mapping[str, set[str]]) -> dict[str, Any]:
    ids = list(task_ids)
    induced = {task: adjacency[task] & set(ids) for task in ids}
    degrees = sorted(len(neighbors) for neighbors in induced.values())
    n = len(ids)
    m = sum(degree > 0 for degree in degrees)
    q = sum(degrees) // 2
    unseen = set(ids)
    components: list[int] = []
    while unseen:
        root = min(unseen)
        unseen.remove(root)
        stack = [root]
        size = 0
        while stack:
            task = stack.pop()
            size += 1
            neighbors = induced[task] & unseen
            unseen.difference_update(neighbors)
            stack.extend(sorted(neighbors))
        components.append(size)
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
        "degrees": degrees,
        "component_sizes": sorted(components, reverse=True),
        "connected_component_count": len(components),
        "lcc_fraction": max(components) / n,
        "isolated_tasks": n - m,
    }


def _overlap_pairs(task_ids: Sequence[str], adjacency: Mapping[str, set[str]]) -> list[list[str]]:
    selected = set(task_ids)
    return [
        [left, right]
        for left, right in itertools.combinations(sorted(task_ids), 2)
        if right in adjacency[left] and left in selected
    ]


def build_density_episodes(
    *,
    frozen_pool: Path,
    freeze_manifest: Path,
    h_nodes: Path,
    h_edges: Path,
    output_root: Path,
    construction_seed: int = 20260915,
    attempts: int = DEFAULT_ATTEMPTS,
    root: Path | None = None,
) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    frozen_pool = frozen_pool.resolve()
    freeze_manifest = freeze_manifest.resolve()
    h_nodes = h_nodes.resolve()
    h_edges = h_edges.resolve()
    output_root = output_root.resolve()
    for path in (frozen_pool, freeze_manifest, h_nodes, h_edges):
        if not path.is_file():
            raise FileNotFoundError(path)
    pool = read_rows(frozen_pool, ["task_id", "repository_id", "base_commit_full"])
    pool_ids = {row["task_id"] for row in pool}
    frozen = json.loads(freeze_manifest.read_text(encoding="utf-8"))
    if frozen.get("status") != "FROZEN_CANDIDATE":
        raise ValueError("density builder requires a FROZEN_CANDIDATE task pool")
    if frozen.get("unique_tasks") != len(pool_ids):
        raise ValueError("frozen pool count does not match its freeze manifest")
    if sha256(frozen_pool) != frozen["inputs"]["frozen_task_pool"]["sha256"]:
        raise ValueError("frozen task pool checksum mismatch")

    node_rows = read_rows(h_nodes, ["instance_id", "repository_id", "base_commit_full"])
    nodes = {row["instance_id"]: row for row in node_rows}
    if not pool_ids <= set(nodes):
        raise ValueError("frozen pool contains task absent from H nodes")
    for row in pool:
        node = nodes[row["task_id"]]
        if (row["repository_id"], row["base_commit_full"]) != (
            node["repository_id"],
            node["base_commit_full"],
        ):
            raise ValueError(f"pool/H identity mismatch for {row['task_id']}")

    adjacency: dict[str, set[str]] = defaultdict(set)
    edge_rows = read_rows(h_edges, ["repository_id", "task_i", "task_j"])
    for row in edge_rows:
        left, right = row["task_i"], row["task_j"]
        if left not in pool_ids or right not in pool_ids:
            continue
        if left == right or row["repository_id"] != nodes[left]["repository_id"]:
            raise ValueError("invalid H edge identity")
        adjacency[left].add(right)
        adjacency[right].add(left)
    for task_id in pool_ids:
        adjacency.setdefault(task_id, set())

    by_repo: dict[str, list[str]] = defaultdict(list)
    base_by_repo: dict[str, str] = {}
    for row in pool:
        by_repo[row["repository_id"]].append(row["task_id"])
        base = base_by_repo.setdefault(row["repository_id"], row["base_commit_full"])
        if base != row["base_commit_full"]:
            raise ValueError("repository has multiple base commits in frozen pool")
    for task_ids in by_repo.values():
        task_ids.sort()

    candidates: list[dict[str, Any]] = []
    support: list[dict[str, Any]] = []
    for repository in sorted(by_repo):
        repo_tasks = by_repo[repository]
        for n in N_LEVELS:
            key = {"repository_id": repository, "N": n, "requested_quantiles": [q for q, _ in QUANTILES]}
            if len(repo_tasks) < n:
                support.append({**key, "status": "UNSUPPORTED", "reason": "candidate_task_count_below_N", "candidate_task_count": len(repo_tasks)})
                continue
            rng = random.Random(_seed("density-episodes-v1", construction_seed, repository, n))
            sampled: dict[tuple[str, ...], dict[str, Any]] = {}
            for _ in range(attempts):
                ids = tuple(sorted(rng.sample(repo_tasks, n)))
                if ids not in sampled:
                    metric = _metrics(ids, adjacency)
                    sampled[ids] = {"task_ids": list(ids), **metric}
            if not sampled:
                support.append({**key, "status": "UNSUPPORTED", "reason": "no_subset_witness", "candidate_task_count": len(repo_tasks)})
                continue
            values = [row["actual_delta"] for row in sampled.values()]
            selected: set[tuple[str, ...]] = set()
            selected_quantiles: list[str] = []
            for quantile_name, fraction in QUANTILES:
                target = _quantile(values, fraction)
                ranked = sorted(
                    sampled.values(),
                    key=lambda row: (abs(row["actual_delta"] - target), tuple(row["task_ids"])),
                )
                chosen = next((row for row in ranked if tuple(row["task_ids"]) not in selected), None)
                if chosen is None:
                    continue
                selected.add(tuple(chosen["task_ids"]))
                selected_quantiles.append(quantile_name)
                episode = {
                    "schema": SCHEMA,
                    "episode_id": digest([repository, base_by_repo[repository], n, chosen["task_ids"]]),
                    "repository_id": repository,
                    "base_commit_full": base_by_repo[repository],
                    "task_ids": chosen["task_ids"],
                    "N": n,
                    "density_target_quantile": quantile_name,
                    "density_target_delta": target,
                    "construction_seed": construction_seed,
                    "construction_search_seed": _seed("density-episodes-v1", construction_seed, repository, n),
                    "construction_attempts": attempts,
                    "construction_method": "repository_N_conditioned_subset_quantile_nearest",
                    "evidence_class": "candidate",
                    "h_graph": "target-file overlap",
                    "h_edges": _overlap_pairs(chosen["task_ids"], adjacency),
                    **{name: chosen[name] for name in ("m", "q", "actual_delta", "rho", "average_degree", "degree_min", "degree_median", "degree_max", "max_degree_fraction", "degrees", "component_sizes", "connected_component_count", "lcc_fraction", "isolated_tasks")},
                }
                candidates.append(episode)
            support.append({
                **key,
                "status": "PASS" if len(selected) == len(QUANTILES) else "PARTIAL_SUPPORT",
                "reason": "actual_support_observed" if len(selected) == len(QUANTILES) else "finite_subset_support_below_requested_quantiles",
                "candidate_task_count": len(repo_tasks),
                "sampled_subsets": len(sampled),
                "selected_episodes": len(selected),
                "selected_quantiles": selected_quantiles,
                "observed_delta_min": min(values),
                "observed_delta_max": max(values),
            })

    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty output: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    episode_path = output_root / "episode_workload_candidate.parquet"
    support_path = output_root / "repository_N_density_support.parquet"
    unused_path = output_root / "unused_frozen_pool_tasks.jsonl"
    report_path = output_root / "density_episode_build_report.json"
    write_rows(episode_path, candidates)
    write_rows(support_path, support)
    used_tasks = {task for row in candidates for task in row["task_ids"]}
    write_rows(unused_path, [{"task_id": task} for task in sorted(pool_ids - used_tasks)])
    report = {
        "schema": SCHEMA,
        "status": "PASS",
        "evidence_class": "candidate",
        "pool_id": frozen.get("pool_id"),
        "unique_pool_tasks": len(pool_ids),
        "unique_episode_tasks": len(used_tasks),
        "unused_pool_tasks": len(pool_ids - used_tasks),
        "repositories": len(by_repo),
        "N_levels": list(N_LEVELS),
        "density_target_quantiles": [name for name, _ in QUANTILES],
        "legacy_tier_used_for_selection": False,
        "episodes": len(candidates),
        "episodes_by_N": dict(sorted(Counter(row["N"] for row in candidates).items())),
        "support_pass": sum(row["status"] == "PASS" for row in support),
        "support_partial": sum(row["status"] == "PARTIAL_SUPPORT" for row in support),
        "support_unsupported": sum(row["status"] == "UNSUPPORTED" for row in support),
        "construction_seed": construction_seed,
        "attempts_per_repository_N": attempts,
        "inputs": {
            "frozen_pool": {"path": frozen_pool.relative_to(root).as_posix(), "sha256": sha256(frozen_pool)},
            "freeze_manifest": {"path": freeze_manifest.relative_to(root).as_posix(), "sha256": sha256(freeze_manifest)},
            "h_nodes": {"path": h_nodes.relative_to(root).as_posix(), "sha256": sha256(h_nodes)},
            "h_edges": {"path": h_edges.relative_to(root).as_posix(), "sha256": sha256(h_edges)},
        },
        "outputs": {
            "episodes": {"path": episode_path.relative_to(root).as_posix(), "sha256": sha256(episode_path)},
            "support": {"path": support_path.relative_to(root).as_posix(), "sha256": sha256(support_path)},
            "unused_pool_tasks": {"path": unused_path.relative_to(root).as_posix(), "sha256": sha256(unused_path)},
        },
    }
    payload_bytes = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )
    report["report_payload_sha256"] = hashlib.sha256(payload_bytes).hexdigest()
    write_json(report_path, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen-pool", type=Path, required=True)
    parser.add_argument("--freeze-manifest", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--h-edges", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--construction-seed", type=int, default=20260915)
    parser.add_argument("--attempts", type=int, default=DEFAULT_ATTEMPTS)
    args = parser.parse_args(argv)
    print(json.dumps(build_density_episodes(**vars(args)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
