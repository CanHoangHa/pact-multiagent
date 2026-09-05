"""Focused confirmatory search for weak absolute delta regions.

This module writes a new audit directory and never rewrites the primary
feasibility audit or any benchmark-selection artifact.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import random

from . import feasibility_frontier as ff


N_LEVELS = (32, 64)
TARGETS = (0.80, 0.825, 0.85, 0.875, 0.90, 0.925, 0.95)
STARTS = 8
LOCAL_SWAPS = 4
FRONTIER = 256
SEED = 20260908
REGIONS = ((0.80, 0.85), (0.85, 0.90), (0.90, 0.95))


def _region(v: float) -> str | None:
    for lo, hi in REGIONS:
        if lo <= v < hi:
            return f"[{lo:.2f},{hi:.2f})"
    return None


def _write(rows: list[dict[str, Any]], path: Path) -> None:
    if not rows:
        raise ValueError(f"no rows for {path}")
    pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def _search_row(repo: str, stratum: str, n: int, target: float,
                result: dict[str, Any], targets: dict[str, tuple[str, ...]],
                edge_set: set[tuple[str, str]]) -> dict[str, Any]:
    best = result["best"]
    values = [float(x) for x in result["values"]]
    return {
        "repository_id": repo,
        "repo_size_stratum": stratum,
        "N": n,
        "target_delta": target,
        "achieved_delta": best["metrics"]["delta"],
        "target_error": abs(best["metrics"]["delta"] - target),
        "achieved_rho": best["metrics"]["rho"],
        "task_ids_json": json.dumps(best["task_ids"], separators=(",", ":")),
        "target_file_evidence_json": json.dumps(
            ff._episode_evidence(best["task_ids"], targets, edge_set),
            separators=(",", ":")),
        "induced_edge_count": best["metrics"]["induced_edge_count"],
        "starts": STARTS,
        "start_values_json": json.dumps(values, separators=(",", ":")),
        "best_start_count": sum(v == min(values) for v in values),
        "start_spread": max(values) - min(values),
        "improvement_after_initial_greedy": best["improvement"],
        "runtime_seconds": result["runtime_seconds"],
        "unstable": result["spread"] > ff.INSTABILITY_TOLERANCE,
        "construction_seed": best["seed"],
        "construction_method": "confirmatory_multi_start_targeted_local_swap",
    }


def _support(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for n in N_LEVELS:
        for lo, hi in REGIONS:
            rr = [r for r in rows if r["N"] == n and lo <= r["achieved_delta"] < hi]
            by_repo: dict[str, list[dict[str, Any]]] = {}
            for r in rr:
                by_repo.setdefault(r["repository_id"], []).append(r)
            jacc = []
            for vals in by_repo.values():
                sets = [set(json.loads(v["task_ids_json"])) for v in vals]
                for i in range(len(sets)):
                    for j in range(i + 1, len(sets)):
                        jacc.append(len(sets[i] & sets[j]) / len(sets[i] | sets[j]))
            out.append({
                "N": n, "metric": "delta", "region": f"[{lo:.2f},{hi:.2f})",
                "repository_support_count": len(by_repo),
                "multiple_witness_repository_count": sum(len(v) >= 2 for v in by_repo.values()),
                "three_witness_repository_count": sum(len(v) >= 3 for v in by_repo.values()),
                "small_support_count": len({k for k, v in by_repo.items() if v[0]["repo_size_stratum"] == "SMALL"}),
                "medium_support_count": len({k for k, v in by_repo.items() if v[0]["repo_size_stratum"] == "MEDIUM"}),
                "large_support_count": len({k for k, v in by_repo.items() if v[0]["repo_size_stratum"] == "LARGE"}),
                "witness_count": len(rr),
                "median_witness_jaccard": ff._q(jacc, 0.5) if jacc else None,
                "support_reaches_20": len(by_repo) >= 20,
            })
    return out


def _confirm_local_swap(task_ids: list[str], ids: list[str], adj: dict[str, set[str]],
                        targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]],
                        objective: str, direction: str, target: float | None,
                        seed: int) -> tuple[list[str], dict[str, Any], float]:
    """Local improvement with exact objective scoring and deferred diagnostics."""
    rng = random.Random(seed)
    chosen = list(task_ids)
    current_value = ff._fast_objective(chosen, adj, objective)
    initial = current_value
    candidates = list(ids)
    rng.shuffle(candidates)
    for _ in range(LOCAL_SWAPS):
        improved = False
        for pos in range(len(chosen)):
            pool = candidates[:96]
            for replacement in pool:
                if replacement in chosen:
                    continue
                trial = sorted(chosen[:pos] + [replacement] + chosen[pos + 1:])
                value = ff._fast_objective(trial, adj, objective)
                old_score = abs(current_value - target) if target is not None else current_value
                new_score = abs(value - target) if target is not None else value
                better = new_score < old_score if target is not None or direction == "min" else new_score > old_score
                if better:
                    chosen, current_value, improved = trial, value, True
        if not improved:
            break
    return chosen, ff._metrics(chosen, adj, targets, edge_set), abs(current_value - initial)


def run(root: Path) -> dict[str, Any]:
    started = time.perf_counter()
    # Search settings are scoped to this process only.
    ff.SEARCH_STARTS = STARTS
    ff.INTERMEDIATE_STARTS = STARTS
    ff.GREEDY_CANDIDATE_FRONTIER = FRONTIER
    ff.LOCAL_SWAP_PASSES = LOCAL_SWAPS
    ff._local_swap = _confirm_local_swap

    base = root / "interaction_graph_v1"
    source = base / "benchmark_sampling"
    out = base / "overlap_feasibility_confirmatory"
    out.mkdir(parents=True, exist_ok=True)
    repo_rows = ff._read_batches(source / "selected_repositories.parquet",
                                  ["repository_id", "repository_size_stratum", "base_commit_full"])
    nodes = ff._read_batches(source / "task_overlap_nodes.parquet",
                             ["instance_id", "repository_id", "base_commit_full", "target_files"])
    edges = ff._read_batches(source / "task_overlap_edges.parquet",
                             ["task_i", "task_j"])
    selected = {r["repository_id"] for r in repo_rows}
    if len(selected) != 64 or any(not r["base_commit_full"] for r in repo_rows):
        raise ValueError("selected repository manifest changed or is invalid")
    by_repo: dict[str, list[dict[str, Any]]] = {r: [] for r in selected}
    for row in nodes:
        if row["repository_id"] not in selected:
            raise ValueError("node outside selected repository set")
        by_repo[row["repository_id"]].append(row)
    edge_ids = {(min(e["task_i"], e["task_j"]), max(e["task_i"], e["task_j"]))
                for e in edges if e["task_i"] != e["task_j"]}

    witness_rows: list[dict[str, Any]] = []
    frontier_rows: list[dict[str, Any]] = []
    stability_rows: list[dict[str, Any]] = []
    target_rows: list[dict[str, Any]] = []
    for rr in repo_rows:
        repo = rr["repository_id"]
        repo_nodes = by_repo[repo]
        ids, adj, _ = ff._adjacency(repo_nodes, [e for e in edges if e["task_i"] in {x["instance_id"] for x in repo_nodes}])
        targets = {x["instance_id"]: tuple(x["target_files"] or []) for x in repo_nodes}
        for n in N_LEVELS:
            if len(ids) < n:
                continue
            for target in TARGETS:
                result = ff._search_frontier(ids, adj, targets, edge_ids, n, "delta",
                                             "min", ff._hash_seed(SEED, repo, n, target), STARTS, target)
                row = _search_row(repo, rr["repository_size_stratum"], n, target, result, targets, edge_ids)
                witness_rows.append(row)
                target_rows.append({"repository_id": repo, "repo_size_stratum": rr["repository_size_stratum"],
                                    "N": n, "target_delta": target, "achieved_delta": row["achieved_delta"],
                                    "target_error": row["target_error"], "region": _region(row["achieved_delta"])})
                stability_rows.append({"repository_id": repo, "repo_size_stratum": rr["repository_size_stratum"],
                                       "N": n, "target_delta": target, "starts": STARTS,
                                       "start_values_json": row["start_values_json"],
                                       "best_value": row["achieved_delta"], "best_target_error": row["target_error"],
                                       "start_spread": row["start_spread"], "local_swap_improvement": row["improvement_after_initial_greedy"],
                                       "runtime_seconds": row["runtime_seconds"], "unstable": row["unstable"],
                                       "status": "CONFIRMATORY_SEARCH_UNSTABLE" if row["unstable"] else "STABLE"})
            # Stronger min/max check for comparison.
            for direction, kind in (("min", "estimated_constructable_min"), ("max", "estimated_constructable_max")):
                result = ff._search_frontier(ids, adj, targets, edge_ids, n, "delta", direction,
                                             ff._hash_seed(SEED, "frontier", repo, n, direction), STARTS)
                best = result["best"]
                frontier_rows.append({"repository_id": repo, "repo_size_stratum": rr["repository_size_stratum"],
                                      "N": n, "metric": "delta", "witness_kind": kind,
                                      "achieved_delta": best["metrics"]["delta"], "achieved_rho": best["metrics"]["rho"],
                                      "task_ids_json": json.dumps(best["task_ids"], separators=(",", ":")),
                                      "start_values_json": json.dumps(result["values"], separators=(",", ":")),
                                      "starts": STARTS, "start_spread": result["spread"],
                                      "local_swap_improvement": best["improvement"], "runtime_seconds": result["runtime_seconds"],
                                      "unstable": result["spread"] > ff.INSTABILITY_TOLERANCE})

    _write(target_rows, out / "critical_delta_targets.parquet")
    _write(witness_rows, out / "critical_delta_witnesses.parquet")
    _write(_support(witness_rows), out / "critical_delta_support.parquet")
    _write(stability_rows, out / "critical_search_stability.parquet")
    _write(frontier_rows, out / "critical_frontier_comparison.parquet")

    # Secondary rho check uses the same confirmed delta witnesses, without
    # treating rho as the protocol metric or spending an equal search budget.
    rho_rows = []
    for r in witness_rows:
        rho_rows.append({"repository_id": r["repository_id"], "repo_size_stratum": r["repo_size_stratum"],
                         "N": r["N"], "target_delta": r["target_delta"], "achieved_delta": r["achieved_delta"],
                         "achieved_rho": r["achieved_rho"], "delta_region": _region(r["achieved_delta"]),
                         "task_ids_json": r["task_ids_json"]})
    _write(rho_rows, out / "rho_secondary_support.parquet")

    previous = base / "overlap_feasibility"
    prev_rows = ff._read_batches(previous / "repo_n_intermediate_witnesses.parquet",
                                  ["repository_id", "N", "metric", "achieved_value"])
    prev_front = ff._read_batches(previous / "repo_n_extreme_frontier.parquet",
                                  ["repository_id", "N", "metric", "achieved_value"])
    previous_support = {}
    for lo, hi in REGIONS:
        name = f"[{lo:.2f},{hi:.2f})"
        for n in N_LEVELS:
            vals = [r for r in prev_rows + prev_front if r["metric"] == "delta" and r["N"] == n and lo <= r["achieved_value"] < hi]
            previous_support[(name, n)] = len({r["repository_id"] for r in vals})
    comparison = []
    for r in _support(witness_rows):
        key = (r["region"], r["N"])
        comparison.append({**r, "previous_support": previous_support.get(key, 0),
                           "support_gain": r["repository_support_count"] - previous_support.get(key, 0)})
    summary = {"regions": comparison,
               "search_settings": {"N_levels": list(N_LEVELS), "targets": list(TARGETS), "starts": STARTS,
                                    "local_swap_passes": LOCAL_SWAPS, "greedy_candidate_frontier": FRONTIER,
                                    "instability_tolerance": ff.INSTABILITY_TOLERANCE},
               "selected_repositories": 64, "candidate_tasks": len(nodes),
               "threshold_labels_created": False, "previous_audit_modified": False,
               "wall_seconds": time.perf_counter() - started}
    (out / "confirmatory_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    manifest = {"schema": "pact.concurrent-swesmith-overlap-feasibility-confirmatory/v1",
                "status": "STRUCTURAL_ONLY", "N_levels": list(N_LEVELS), "targets": list(TARGETS),
                "search_starts": STARTS, "local_swap_passes": LOCAL_SWAPS,
                "greedy_candidate_frontier": FRONTIER, "threshold_labels_created": False,
                "previous_audit_modified": False,
                "outputs": {p.name: ff.sha256_file(p) for p in out.iterdir() if p.suffix in (".parquet", ".json") and p.name != "confirmatory_manifest.json"},
                "wall_seconds": time.perf_counter() - started}
    (out / "confirmatory_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run(Path(__file__).resolve().parents[4]), indent=2))
