"""Bounded structural calibration pilot for N-dependent overlap thresholds.

This module deliberately stops before execution when no validated SWE-smith
no-coordination harness is present.  It constructs calibration-only overlap
graphs in memory and writes deterministic episode witnesses and structural
delta support, never using the frozen evaluation graph artifacts.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ...common import sha256_file, utc_now, write_json
from .build import N_LEVELS, build_overlap, density, rank_tertiles, stable_hash

CALIBRATION_SEED = 20260906
EVALUATION_SEED = 20260905
PILOT_REPOSITORIES_PER_STRATUM = 4
MIN_TASKS_FOR_CANDIDATE = 4
MIN_TASKS_FOR_PILOT = 64
SEARCH_ATTEMPTS = 256
RANDOM_EPISODES_PER_REPO_N = 64


def _q(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, max(0, math.ceil(len(values) * p) - 1))]


def _read_rows(path: Path, columns: list[str] | None = None) -> list[dict[str, Any]]:
    return [dict(x) for batch in pq.ParquetFile(path).iter_batches(columns=columns, batch_size=4096) for x in batch.to_pylist()]


def _episode_targets(n: int) -> list[int]:
    return sorted({round(n * q) for q in (0.0, 0.25, 0.5, 0.75, 1.0)})


def _adjacency(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> tuple[list[str], dict[str, set[str]], dict[tuple[str, str], list[str]]]:
    ids = sorted(str(x["instance_id"]) for x in nodes)
    adj = {x: set() for x in ids}
    evidence: dict[tuple[str, str], list[str]] = {}
    for e in edges:
        a, b = sorted((str(e["task_i"]), str(e["task_j"])))
        if a not in adj or b not in adj:
            continue
        adj[a].add(b); adj[b].add(a)
        evidence[(a, b)] = list(e.get("shared_target_files") or [])
    return ids, adj, evidence


def _make_episode(ids: list[str], adj: dict[str, set[str]], evidence: dict[tuple[str, str], list[str]], target_k: int, n: int, seed: int) -> dict[str, Any]:
    if len(ids) < n:
        raise ValueError("not enough tasks")
    rng = random.Random(seed)
    best: tuple[float, list[str]] | None = None
    target = target_k / n
    for _ in range(SEARCH_ATTEMPTS):
        candidate = rng.sample(ids, n)
        chosen = set(candidate)
        achieved = sum(bool(adj[x] & chosen) for x in candidate)
        score = abs(achieved - target_k)
        tie = sorted(candidate)
        if best is None or (score, tie) < (best[0], best[1]):
            best = (score, tie)
            if score == 0:
                break
    assert best is not None
    task_ids = best[1]
    chosen = set(task_ids)
    overlapping = sorted(x for x in task_ids if adj[x] & chosen)
    pairs = []
    for a in task_ids:
        for b in sorted(adj[a] & chosen):
            if a < b:
                pairs.append({"task_i": a, "task_j": b, "shared_target_files": evidence.get((a, b), [])})
    achieved_k = len(overlapping)
    return {"task_ids": task_ids, "delta": achieved_k / n, "target_delta": target, "target_k": target_k, "achieved_k": achieved_k, "overlap_pairs": pairs, "construction_seed": seed, "construction_method": "bounded_seeded_random_search", "search_attempts": SEARCH_ATTEMPTS}


def _structural_distribution(repo_nodes: dict[str, list[dict[str, Any]]], repo_edges: dict[str, list[dict[str, Any]]], pilot_ids: set[str], seed: int) -> dict[str, Any]:
    result = {}
    for n in N_LEVELS:
        values: list[float] = []
        repos = 0
        for repo in sorted(pilot_ids):
            ids, adj, _ = _adjacency(repo_nodes[repo], repo_edges[repo])
            if len(ids) < n:
                continue
            repos += 1
            rng = random.Random(int(hashlib.sha256(f"{seed}:distribution:{repo}:{n}".encode()).hexdigest()[:16], 16) % (2**63 - 1))
            for _ in range(RANDOM_EPISODES_PER_REPO_N):
                episode = rng.sample(ids, n); chosen = set(episode)
                values.append(sum(bool(adj[x] & chosen) for x in episode) / n)
        result[str(n)] = {"repositories": repos, "episodes": len(values), "min": min(values) if values else None, "p10": _q(values, .10), "p25": _q(values, .25), "median": _q(values, .50), "p75": _q(values, .75), "p90": _q(values, .90), "max": max(values) if values else None, "distinct_observed_delta_levels": len(set(values))}
    return result


def run(root: Path, *, calibration_seed: int = CALIBRATION_SEED) -> dict[str, Any]:
    source = root / "data/curated/swe_smith_python_instances.parquet"
    selected_path = root / "interaction_graph_v1/manifests/selected_swesmith_repositories_pre_task_sampling.parquet"
    size_path = root / "interaction_graph_v1/audits/swesmith_repository_size_scan_005/repository_size_evidence.parquet"
    out = root / "interaction_graph_v1/overlap_calibration"
    out.mkdir(parents=True, exist_ok=True)

    selected = _read_rows(selected_path)
    evaluation_ids = {str(x["repository_id"]) for x in selected}
    if len(evaluation_ids) != 64:
        raise ValueError(f"expected 64 evaluation repositories, found {len(evaluation_ids)}")
    sizes = [x for x in _read_rows(size_path) if x.get("resolution_status") == "COMPLETE" and x.get("base_commit_full")]
    if len(sizes) != 129:
        raise ValueError(f"expected 129 usable repositories, found {len(sizes)}")
    strata = rank_tertiles(sizes)
    task_rows = [x for x in _read_rows(source) if x.get("eligible", True) and x.get("repository_id") in strata]
    by_repo_tasks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for x in task_rows:
        by_repo_tasks[str(x["repository_id"])].append(x)
    candidates = sorted(set(strata) - evaluation_ids)
    if len(candidates) != 65 or evaluation_ids & set(candidates):
        raise ValueError("evaluation/calibration repository split is not disjoint")
    split_rows = []
    for x in sizes:
        repo = str(x["repository_id"]); count = len(by_repo_tasks.get(repo, [])); role = "EVALUATION" if repo in evaluation_ids else "CALIBRATION_CANDIDATE"
        split_rows.append({**x, "repository_size_stratum": strata[repo], "task_count": count, "split": role, "eligible_for_calibration": role == "CALIBRATION_CANDIDATE" and count >= MIN_TASKS_FOR_CANDIDATE, "eligible_for_pilot": role == "CALIBRATION_CANDIDATE" and count >= MIN_TASKS_FOR_PILOT, "calibration_seed": calibration_seed})
    pq.write_table(pa.Table.from_pylist(split_rows), out / "calibration_repository_split.parquet", compression="zstd")

    pilot = []
    for stratum in ("SMALL", "MEDIUM", "LARGE"):
        pool = [r for r in split_rows if r["split"] == "CALIBRATION_CANDIDATE" and r["repository_size_stratum"] == stratum and r["eligible_for_pilot"]]
        if len(pool) < PILOT_REPOSITORIES_PER_STRATUM:
            raise ValueError(f"stratum {stratum} has only {len(pool)} pilot-eligible repositories")
        pilot.extend(sorted(pool, key=lambda r: (stable_hash(calibration_seed, r["repository_id"]), r["repository_id"]))[:PILOT_REPOSITORIES_PER_STRATUM])
    pilot_ids = {r["repository_id"] for r in pilot}

    repo_nodes: dict[str, list[dict[str, Any]]] = {}
    repo_edges: dict[str, list[dict[str, Any]]] = {}
    plan_rows = []
    for repo_row in sorted(pilot, key=lambda r: r["repository_id"]):
        repo = repo_row["repository_id"]
        nodes = []
        for x in by_repo_tasks[repo]:
            y = dict(x); y["base_commit_full"] = repo_row["base_commit_full"]; y["repository_size_stratum"] = repo_row["repository_size_stratum"]; nodes.append(y)
        edges = build_overlap(nodes)
        repo_nodes[repo] = nodes; repo_edges[repo] = edges
        ids, adj, evidence = _adjacency(nodes, edges)
        for n in N_LEVELS:
            if len(ids) < n: continue
            for ordinal, target_k in enumerate(_episode_targets(n)):
                episode_seed = int(hashlib.sha256(f"{calibration_seed}:episode:{repo}:{n}:{ordinal}".encode()).hexdigest()[:16], 16) % (2**63 - 1)
                episode = _make_episode(ids, adj, evidence, target_k, n, episode_seed)
                plan_rows.append({"repository_id": repo, "repo_size_stratum": repo_row["repository_size_stratum"], "N": n, "episode_id": f"{repo.replace('/', '__')}__N{n}__w{ordinal}", **episode})
    pq.write_table(pa.Table.from_pylist(plan_rows), out / "calibration_episode_plan.parquet", compression="zstd")

    delta_distribution = _structural_distribution(repo_nodes, repo_edges, pilot_ids, calibration_seed)
    write_json(out / "delta_distribution_by_N.json", delta_distribution)
    manifest = {"schema": "pact.concurrent-swesmith-overlap-calibration/v1", "status": "CALIBRATION_EXECUTION_HARNESS_MISSING", "created_at": utc_now(), "source": {"path": source.as_posix(), "sha256": sha256_file(source), "revision": "ea6d7173829c7ec8fa16c22055699ff2e9188091"}, "evaluation_repository_manifest": {"path": selected_path.as_posix(), "sha256": sha256_file(selected_path), "count": len(evaluation_ids)}, "repository_size_evidence": {"path": size_path.as_posix(), "sha256": sha256_file(size_path)}, "evaluation_repositories": 64, "calibration_candidates": len(candidates), "pilot_repositories": len(pilot_ids), "pilot_by_stratum": {s: sum(r["repository_size_stratum"] == s for r in pilot) for s in ("SMALL", "MEDIUM", "LARGE")}, "calibration_seed": calibration_seed, "evaluation_seed": EVALUATION_SEED, "min_tasks_for_candidate": MIN_TASKS_FOR_CANDIDATE, "min_tasks_for_pilot": MIN_TASKS_FOR_PILOT, "episode_plan_rows": len(plan_rows), "baseline_harness_available": False, "baseline_harness_mechanism": "none found; existing replay implementation is Merge-Bench-specific and no SWE-smith agent/gold-patch execution harness is present", "observable_outcomes": {"textual_merge_conflict": "NOT_CURRENTLY_AVAILABLE", "patch_apply_conflict": "NOT_CURRENTLY_AVAILABLE", "build_failure": "NOT_CURRENTLY_AVAILABLE", "test_failure": "NOT_CURRENTLY_AVAILABLE", "rework_retry": "NOT_CURRENTLY_AVAILABLE", "completion_delay": "NOT_CURRENTLY_AVAILABLE", "episode_completion_success": "NOT_CURRENTLY_AVAILABLE"}, "thresholds_frozen": False, "threshold_analysis": "structural curves only; no risk thresholds or changepoints generated without outcomes", "outputs": {"calibration_repository_split.parquet": sha256_file(out / "calibration_repository_split.parquet"), "calibration_episode_plan.parquet": sha256_file(out / "calibration_episode_plan.parquet"), "delta_distribution_by_N.json": sha256_file(out / "delta_distribution_by_N.json")}}
    write_json(out / "threshold_candidate_analysis.json", {"status": "EXECUTION_BLOCKED", "thresholds_frozen": False, "candidate_method_A": "NOT_APPLIED: risk levels are not pre-registered and no outcomes exist", "candidate_method_B": "NOT_APPLIED: no empirical outcome changepoints exist", "candidate_method_C": "DESCRIPTIVE_ONLY: structural delta distributions written separately", "N_dependent_thresholds": "UNKNOWN", "limitations": ["no validated SWE-smith no-coordination execution/replay harness", "pilot is structural only", "repository-size effect cannot be separated from outcome risk"]})
    write_json(out / "calibration_manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    print(json.dumps(run(Path(__file__).resolve().parents[4]), indent=2))
