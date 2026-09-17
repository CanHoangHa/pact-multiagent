"""Independent, read-only closure checks for H, D_i, and A_i."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from typing import Any, Iterable

from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.placement import (
    CandidateGeneration,
    ReplicaTopology,
    generate_candidates,
)

from .build import build_overlap
from .build_demand_candidates import _required_tests, _workers
from .artifact_labels import ArtifactLabels, validate_labels
from .workload_revision.core import metrics


def reconstruct_h_edges(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return build_overlap(nodes)


def _demand(node: dict[str, Any]) -> TaskDemand:
    return TaskDemand(
        task_id=str(node["instance_id"]),
        granularity="file",
        repo_resources=sorted({str(value).replace("\\", "/") for value in node.get("target_files") or []}),
        required_tests=_required_tests(node),
    )


def reconstruct_demands(nodes: list[dict[str, Any]], task_ids: set[str]) -> dict[str, dict[str, Any]]:
    node_map = {str(row["instance_id"]): row for row in nodes}
    return {
        task_id: {
            "task_id": task_id,
            "repository_id": str(node_map[task_id]["repository_id"]),
            "base_commit_full": str(node_map[task_id]["base_commit_full"]),
            "granularity": "file",
            "repo_resources": list(_demand(node_map[task_id]).repo_resources),
            "required_tests": list(_demand(node_map[task_id]).required_tests),
            "target_file_count": len(_demand(node_map[task_id]).repo_resources),
            "required_test_count": len(_demand(node_map[task_id]).required_tests),
            "source_instance_id": task_id,
        }
        for task_id in sorted(task_ids)
    }


def _demand_hash(demand: TaskDemand) -> str:
    return hashlib.sha256(json.dumps(demand.to_json(), sort_keys=True).encode()).hexdigest()


def reconstruct_candidates(episodes: list[dict[str, Any]], demands: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for episode in episodes:
        n = int(episode["N"])
        workers = _workers(n, 1.0)
        topology = ReplicaTopology(2, workers)
        generation = CandidateGeneration("uniform_workspace_worker_product", 1, topology)
        for task_id in episode["task_ids"]:
            task = TaskDemand(
                task_id=task_id, granularity=demands[task_id]["granularity"],
                repo_resources=demands[task_id]["repo_resources"],
                required_tests=demands[task_id]["required_tests"],
            )
            placements = generate_candidates(task, generation)
            rows.append({
                "episode_id": episode["episode_id"], "task_id": task_id,
                "repository_id": episode["repository_id"], "base_commit_full": episode["base_commit_full"],
                "N": n, "capacity_level": "primary", "workspace_replicas": 2,
                "validation_worker_multiplier": 1.0, "validation_workers": workers,
                "candidate_count": len(placements), "candidate_generation": generation.to_json(),
                "placements": [placement.to_json() for placement in placements],
                "demand_sha256": _demand_hash(task),
            })
    return rows


def _result(status: str, failures: list[dict[str, str]], **extra: Any) -> dict[str, Any]:
    return {"status": status if not failures else "FAIL", "failures": failures[:50], "failure_count": len(failures), **extra}


def audit_h(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], episodes: list[dict[str, Any]]) -> dict[str, Any]:
    failures: list[dict[str, str]] = []
    ids = [str(row["instance_id"]) for row in nodes]
    if len(ids) != len(set(ids)):
        failures.append({"check": "H.nodes.unique", "message": "duplicate instance_id"})
    for row in nodes:
        files = sorted({str(x).replace("\\", "/") for x in row.get("target_files") or [] if str(x)})
        if int(row.get("target_file_count", len(files))) != len(files):
            failures.append({"check": "H.nodes.target_file_count", "message": str(row["instance_id"])})
    expected = reconstruct_h_edges(nodes)
    actual = {(str(row["repository_id"]), str(row["task_i"]), str(row["task_j"])): row for row in edges}
    if len(actual) != len(edges):
        failures.append({"check": "H.edges.unique", "message": "duplicate edge key"})
    for row in expected:
        key = (str(row["repository_id"]), str(row["task_i"]), str(row["task_j"]))
        got = actual.get(key)
        if got is None:
            failures.append({"check": "H.edges.coverage", "message": f"missing {key}"})
            continue
        for field in ("edge_id", "shared_target_files", "shared_file_count", "target_file_count_i", "target_file_count_j"):
            if got.get(field) != row[field]:
                failures.append({"check": f"H.edges.{field}", "message": str(key)})
        if not math.isclose(float(got.get("jaccard_overlap", -1)), float(row["jaccard_overlap"]), rel_tol=0, abs_tol=1e-12):
            failures.append({"check": "H.edges.jaccard_overlap", "message": str(key)})
    expected_keys = {(str(row["repository_id"]), str(row["task_i"]), str(row["task_j"])) for row in expected}
    failures.extend({"check": "H.edges.extra", "message": str(key)} for key in sorted(set(actual) - expected_keys))
    node_map = {str(row["instance_id"]): row for row in nodes}
    for episode in episodes:
        ids_in = list(map(str, episode["task_ids"]))
        try:
            computed = metrics(ids_in, {task: node_map[task]["target_files"] for task in ids_in})
        except (KeyError, ValueError) as error:
            failures.append({"check": "H.episode.reconstruction", "message": f"{episode.get('episode_id')}: {error}"})
            continue
        names = {"m": "m", "q": "q", "actual_delta": "delta", "rho": "rho", "average_degree": "average_degree", "degree_min": "degree_min", "degree_median": "degree_median", "degree_max": "degree_max", "max_degree_fraction": "max_degree_fraction", "degrees": "degrees", "component_sizes": "component_sizes", "connected_component_count": "connected_component_count", "lcc_fraction": "lcc_fraction", "isolated_tasks": "isolated_tasks"}
        for stored, derived in names.items():
            if stored in episode and episode[stored] != computed[derived] and not (isinstance(episode[stored], (int, float)) and math.isclose(float(episode[stored]), float(computed[derived]), rel_tol=0, abs_tol=1e-12)):
                failures.append({"check": f"H.episode.{stored}", "message": str(episode.get("episode_id"))})
        expected_episode_edges = {tuple(pair) for pair in _episode_edges(ids_in, node_map)}
        if {tuple(pair) for pair in episode.get("h_edges", [])} != expected_episode_edges:
            failures.append({"check": "H.episode.h_edges", "message": str(episode.get("episode_id"))})
    return _result("PASS", failures, nodes=len(nodes), edges=len(expected), episodes=len(episodes))


def _episode_edges(task_ids: list[str], nodes: dict[str, dict[str, Any]]) -> Iterable[list[str]]:
    files = {task: {str(x).replace("\\", "/") for x in nodes[task].get("target_files") or []} for task in task_ids}
    for index, left in enumerate(sorted(task_ids)):
        for right in sorted(task_ids)[index + 1:]:
            if files[left] & files[right]:
                yield [left, right]


def audit_demands(nodes: list[dict[str, Any]], demands: list[dict[str, Any]] | dict[str, dict[str, Any]], task_ids: set[str]) -> dict[str, Any]:
    expected = reconstruct_demands(nodes, task_ids)
    actual = {str(row["task_id"]): row for row in (demands.values() if isinstance(demands, dict) else demands)}
    failures = []
    if set(actual) != set(expected):
        failures.append({"check": "D_i.coverage", "message": f"missing={sorted(set(expected)-set(actual))[:3]} extra={sorted(set(actual)-set(expected))[:3]}"})
    for task_id, row in expected.items():
        got = actual.get(task_id)
        if got is None:
            continue
        for field in ("repository_id", "base_commit_full", "granularity", "repo_resources", "required_tests", "target_file_count", "required_test_count", "source_instance_id"):
            if got.get(field) != row[field]:
                failures.append({"check": f"D_i.{field}", "message": task_id})
    return _result("PASS", failures, tasks=len(expected))


def audit_candidates(episodes: list[dict[str, Any]], demands: list[dict[str, Any]] | dict[str, dict[str, Any]], candidates: list[dict[str, Any]]) -> dict[str, Any]:
    demand_map = {str(row["task_id"]): row for row in (demands.values() if isinstance(demands, dict) else demands)}
    failures = []
    seen = Counter((str(row["episode_id"]), str(row["capacity_level"]), str(row["task_id"])) for row in candidates)
    for key, count in seen.items():
        if count != 1:
            failures.append({"check": "A_i.unique", "message": f"{key}: {count}"})
    for row in candidates:
        task_id = str(row["task_id"])
        demand_row = demand_map.get(task_id)
        if demand_row is None:
            failures.append({"check": "A_i.demand", "message": task_id})
            continue
        try:
            topology = ReplicaTopology(int(row["workspace_replicas"]), int(row["validation_workers"]))
            generation = CandidateGeneration("uniform_workspace_worker_product", 1, topology)
            demand = TaskDemand(task_id=task_id, granularity=demand_row["granularity"], repo_resources=demand_row["repo_resources"], required_tests=demand_row["required_tests"])
            expected = [placement.to_json() for placement in generate_candidates(demand, generation)]
            if row.get("candidate_generation") != generation.to_json():
                failures.append({"check": "A_i.generation", "message": task_id})
            if int(row.get("candidate_count", -1)) != len(expected) or row.get("placements") != expected:
                failures.append({"check": "A_i.placements", "message": task_id})
            if row.get("demand_sha256") != _demand_hash(demand):
                failures.append({"check": "A_i.demand_sha256", "message": task_id})
        except (KeyError, TypeError, ValueError) as error:
            failures.append({"check": "A_i.validation", "message": f"{task_id}: {error}"})
    return _result("PASS", failures, rows=len(candidates))


def audit_inputs(nodes, edges, episodes, demands, candidates) -> dict[str, Any]:
    task_ids = {str(task) for episode in episodes for task in episode["task_ids"]}
    h = audit_h(nodes, edges, episodes)
    d = audit_demands(nodes, demands, task_ids)
    a = audit_candidates(episodes, demands, candidates)
    failures = h["failures"] + d["failures"] + a["failures"]
    status = "PASS" if not failures else "FAIL"
    labels = ArtifactLabels(
        artifact_role="closure_audit",
        evidence_class="audit_only",
        validation_status=status,
        freeze_status="NOT_APPLICABLE",
        execution_status="NOT_RUN",
        supersedes=None,
    )
    validate_labels(labels)
    return {
        "schema": "pact.swesmith-workload-input-closure-audit/v1",
        "status": status,
        **labels.to_json(),
        "H": h,
        "D_i": d,
        "A_i": a,
    }
