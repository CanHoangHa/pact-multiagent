"""Build immutable task demands and replica-indexed candidate placements."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Sequence

from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.placement import (
    CandidateGeneration,
    Placement,
    ReplicaTopology,
    generate_candidates,
)
from pact_artifact.coordination.workload.projection import validate_candidate_set

from .workload_revision.core import read_rows, sha256, write_json, write_rows


SCHEMA = "pact.swesmith-demand-candidates/v1"
WORKSPACE_REPLICAS = (1, 2, 4)
VALIDATION_MULTIPLIERS = (0.5, 1.0, 2.0)
SEED = 20260915


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _workers(n: int, multiplier: float) -> int:
    return max(1, int(math.floor(n * multiplier + 0.5)))


def _required_tests(row: dict[str, Any]) -> tuple[str, ...]:
    values = list(row.get("fail_to_pass") or []) + list(row.get("pass_to_pass") or [])
    return tuple(sorted({value for value in values if isinstance(value, str) and value}))


def build_demand_candidates(
    *, episodes: Path, h_nodes: Path, parameters: Path, output_root: Path, root: Path | None = None
) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    episodes, h_nodes, parameters, output_root = tuple(
        path.resolve() for path in (episodes, h_nodes, parameters, output_root)
    )
    for path in (episodes, h_nodes, parameters):
        if not path.exists():
            raise FileNotFoundError(path)
    episode_rows = read_rows(episodes, ["episode_id", "repository_id", "base_commit_full", "N", "task_ids"])
    node_rows = read_rows(h_nodes)
    nodes = {row["instance_id"]: row for row in node_rows}
    used = {task for row in episode_rows for task in row["task_ids"]}
    if not used.issubset(nodes):
        raise ValueError(f"missing H nodes for tasks: {sorted(used - set(nodes))[:5]}")
    output_root.mkdir(parents=True, exist_ok=True)
    paths = [output_root / name for name in (
        "task_demands.parquet", "candidate_placements.parquet", "demand_candidate_build_report.json"
    )]
    if any(path.exists() for path in paths):
        raise FileExistsError(f"refusing to overwrite {output_root}")

    demands: dict[str, TaskDemand] = {}
    demand_rows = []
    for task_id in sorted(used):
        row = nodes[task_id]
        demand = TaskDemand(
            task_id=task_id,
            granularity="file",
            repo_resources=[str(value).replace("\\", "/") for value in row["target_files"]],
            required_tests=_required_tests(row),
        )
        demands[task_id] = demand
        demand_rows.append({
            "task_id": task_id,
            "repository_id": row["repository_id"],
            "base_commit_full": row["base_commit_full"],
            "granularity": demand.granularity,
            "repo_resources": list(demand.repo_resources),
            "required_tests": list(demand.required_tests),
            "target_file_count": len(demand.repo_resources),
            "required_test_count": len(demand.required_tests),
            "source_instance_id": task_id,
        })
    write_rows(paths[0], demand_rows)

    candidate_rows = []
    topology_counts: dict[str, int] = {}
    validation_failures = []
    for episode in sorted(episode_rows, key=lambda row: row["episode_id"]):
        n = int(episode["N"])
        for workspace_replicas in WORKSPACE_REPLICAS:
            for multiplier in VALIDATION_MULTIPLIERS:
                workers = _workers(n, multiplier)
                topology = ReplicaTopology(workspace_replicas, workers)
                topology.validate_size()
                generation = CandidateGeneration(
                    generator="uniform_workspace_worker_product",
                    generator_version=1,
                    topology=topology,
                )
                label = (
                    "primary" if workspace_replicas == 2 and multiplier == 1.0
                    else f"sensitivity_w{workspace_replicas}_v{multiplier:g}x"
                )
                count = topology.placement_count
                topology_counts[label] = count
                for task_id in episode["task_ids"]:
                    demand = demands[task_id]
                    placements = generate_candidates(demand, generation)
                    try:
                        validate_candidate_set(demand, placements)
                    except Exception as exc:  # pragma: no cover - surfaced in report
                        validation_failures.append({"episode_id": episode["episode_id"], "task_id": task_id, "error": str(exc)})
                    candidate_rows.append({
                        "episode_id": episode["episode_id"],
                        "task_id": task_id,
                        "repository_id": episode["repository_id"],
                        "base_commit_full": episode["base_commit_full"],
                        "N": n,
                        "capacity_level": label,
                        "workspace_replicas": workspace_replicas,
                        "validation_worker_multiplier": multiplier,
                        "validation_workers": workers,
                        "candidate_count": len(placements),
                        "candidate_generation": generation.to_json(),
                        "placements": [placement.to_json() for placement in placements],
                        # Concrete resources are expanded and checked below, but the
                        # artifact stores A_i compactly as (workspace_id, worker_id).
                        # D_i is stored once in task_demands.parquet.
                        "demand_sha256": hashlib.sha256(json.dumps(demand.to_json(), sort_keys=True).encode()).hexdigest(),
                    })
    write_rows(paths[1], candidate_rows)
    report = {
        "schema": SCHEMA,
        "status": "PASS" if not validation_failures else "FAIL",
        "evidence_class": "candidate",
        "episodes": len(episode_rows),
        "used_tasks": len(used),
        "candidate_rows": len(candidate_rows),
        "workspace_replicas": list(WORKSPACE_REPLICAS),
        "validation_worker_multipliers": list(VALIDATION_MULTIPLIERS),
        "rounding_rule": "max(1, floor(N * multiplier + 0.5))",
        "demand_definition": "D_i=(target_files at file granularity, sorted unique FAIL_TO_PASS + PASS_TO_PASS tests)",
        "candidate_definition": "A_i=uniform_workspace_worker_product over lexicographic (workspace_id, worker_id)",
        "topology_candidate_counts": topology_counts,
        "validation_failures": validation_failures,
        "parameters_file_sha256": sha256(parameters),
        "inputs": {
            "episodes": {"path": _relative(episodes, root), "sha256": sha256(episodes)},
            "h_nodes": {"path": _relative(h_nodes, root), "sha256": sha256(h_nodes)},
            "parameters": {"path": _relative(parameters, root), "sha256": sha256(parameters)},
        },
        "outputs": {
            "demands": {"path": _relative(paths[0], root), "sha256": sha256(paths[0])},
            "candidates": {"path": _relative(paths[1], root), "sha256": sha256(paths[1])},
        },
    }
    report["report_payload_sha256"] = hashlib.sha256(
        (json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    ).hexdigest()
    write_json(paths[2], report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--parameters", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    print(json.dumps(build_demand_candidates(**vars(parser.parse_args(argv))), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
