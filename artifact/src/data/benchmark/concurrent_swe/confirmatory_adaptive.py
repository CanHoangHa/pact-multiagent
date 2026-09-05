"""Checkpointed, parallel, N=64-first confirmatory overlap search."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from . import feasibility_frontier as ff
from . import feasibility_confirmatory as fc


REGIONS = ((0.80, 0.85), (0.85, 0.90), (0.90, 0.95))
N64_TARGETS = tuple(k / 64 for k in (52, 53, 54, 55, 56, 57, 58, 59, 60))
N32_TARGETS = tuple(k / 32 for k in range(26, 31))
SCREEN = {"starts": 4, "swaps": 2, "frontier": 128}
STRONG = {"starts": 8, "swaps": 4, "frontier": 256}
SEED = 20260909
ESCALATION_LOWER_SUPPORT = 15

_WORKER_NODES: dict[str, list[dict[str, Any]]] = {}
_WORKER_EDGES: dict[str, list[dict[str, Any]]] = {}
_WORKER_CACHE: dict[str, tuple[list[str], dict[str, set[str]], dict[str, tuple[str, ...]], set[tuple[str, str]]]] = {}


def discrete_targets(n: int, lo: float = 0.80, hi: float = 0.95) -> tuple[float, ...]:
    return tuple(k / n for k in range(int(lo * n), int(hi * n) + 1) if lo <= k / n < hi)


def region(value: float) -> str | None:
    for lo, hi in REGIONS:
        if lo <= value < hi:
            return f"[{lo:.2f},{hi:.2f})"
    return None


def _slug(repo: str, n: int, target: float) -> str:
    return hashlib.sha256(f"{repo}|{n}|{target:.12f}".encode()).hexdigest()[:24]


def checkpoint_path(out: Path, repo: str, n: int, target: float, phase: str = "screen") -> Path:
    return out / "checkpoints" / f"{phase}-{_slug(repo, n, target)}.json"


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def _init_worker(node_path: str, edge_path: str) -> None:
    global _WORKER_NODES, _WORKER_EDGES
    nodes = pq.read_table(node_path, columns=["instance_id", "repository_id", "base_commit_full", "target_files"]).to_pylist()
    edges = pq.read_table(edge_path, columns=["task_i", "task_j"]).to_pylist()
    _WORKER_NODES = {}
    _WORKER_EDGES = {}
    node_repo = {r["instance_id"]: r["repository_id"] for r in nodes}
    for row in nodes:
        _WORKER_NODES.setdefault(row["repository_id"], []).append(row)
    for edge in edges:
        repo = node_repo.get(edge["task_i"])
        if repo is not None and node_repo.get(edge["task_j"]) == repo:
            _WORKER_EDGES.setdefault(repo, []).append(edge)
    ff._local_swap = fc._confirm_local_swap


def _worker_search(job: dict[str, Any]) -> dict[str, Any]:
    repo = job["repository_id"]
    n = job["N"]
    target = job["target_delta"]
    settings = job["settings"]
    if repo not in _WORKER_CACHE:
        nodes = _WORKER_NODES[repo]
        ids, adj, _ = ff._adjacency(nodes, _WORKER_EDGES.get(repo, []))
        targets = {x["instance_id"]: tuple(x["target_files"] or []) for x in nodes}
        edge_set = {(min(e["task_i"], e["task_j"]), max(e["task_i"], e["task_j"]))
                    for e in _WORKER_EDGES.get(repo, []) if e["task_i"] != e["task_j"]}
        _WORKER_CACHE[repo] = (ids, adj, targets, edge_set)
    ids, adj, targets, edge_set = _WORKER_CACHE[repo]
    ff.GREEDY_CANDIDATE_FRONTIER = settings["frontier"]
    fc.LOCAL_SWAPS = settings["swaps"]
    started = time.perf_counter()
    result = ff._search_frontier(ids, adj, targets, edge_set, n, "delta", "min",
                                 job["seed"], settings["starts"], target)
    best = result["best"]
    return {
        "repository_id": repo,
        "N": n,
        "target_delta": target,
        "achieved_delta": best["metrics"]["delta"],
        "target_error": abs(best["metrics"]["delta"] - target),
        "achieved_rho": best["metrics"]["rho"],
        "task_ids_json": json.dumps(best["task_ids"], separators=(",", ":")),
        "target_file_evidence_json": json.dumps(ff._episode_evidence(best["task_ids"], targets, edge_set), separators=(",", ":")),
        "starts": settings["starts"],
        "local_swap_passes": settings["swaps"],
        "greedy_candidate_frontier": settings["frontier"],
        "start_values_json": json.dumps(result["values"], separators=(",", ":")),
        "start_spread": result["spread"],
        "best_start_count": sum(v == min(result["values"]) for v in result["values"]),
        "local_swap_improvement": best["improvement"],
        "runtime_seconds": time.perf_counter() - started,
        "unstable": result["spread"] > ff.INSTABILITY_TOLERANCE,
        "status": "COMPLETE",
        "construction_seed": best["seed"],
    }


def _read_rows(path: Path, columns: list[str]) -> list[dict[str, Any]]:
    return pq.read_table(path, columns=columns).to_pylist()


def _write(rows: list[dict[str, Any]], path: Path) -> None:
    if not rows:
        return
    pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def _support(rows: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    out = []
    for lo, hi in REGIONS:
        rr = [r for r in rows if r["N"] == n and lo <= r["achieved_delta"] < hi]
        by_repo: dict[str, list[dict[str, Any]]] = {}
        for r in rr:
            by_repo.setdefault(r["repository_id"], []).append(r)
        out.append({
            "N": n, "region": f"[{lo:.2f},{hi:.2f})",
            "repository_support_count": len(by_repo),
            "multiple_witness_repository_count": sum(len(v) >= 2 for v in by_repo.values()),
            "small_support_count": sum(v[0]["repo_size_stratum"] == "SMALL" for v in by_repo.values()),
            "medium_support_count": sum(v[0]["repo_size_stratum"] == "MEDIUM" for v in by_repo.values()),
            "large_support_count": sum(v[0]["repo_size_stratum"] == "LARGE" for v in by_repo.values()),
            "witness_count": len(rr),
            "support_reaches_20": len(by_repo) >= 20,
        })
    return out


def _load_previous_support(base: Path) -> dict[str, dict[int, int]]:
    rows = _read_rows(base / "overlap_feasibility/delta_support_map.parquet",
                      ["N", "bin_lower", "bin_upper", "repository_support_count"])
    out: dict[str, dict[int, int]] = {}
    for lo, hi in REGIONS:
        name = f"[{lo:.2f},{hi:.2f})"
        out[name] = {r["N"]: r["repository_support_count"] for r in rows
                     if abs(r["bin_lower"] - lo) < 1e-8 and abs(r["bin_upper"] - hi) < 1e-8}
    return out


def _run_phase(out: Path, repo_rows: list[dict[str, Any]], n: int, targets: tuple[float, ...],
               settings: dict[str, int], workers: int, only_regions: set[str] | None = None,
               phase: str = "screen") -> list[dict[str, Any]]:
    jobs = []
    for repo in repo_rows:
        if repo["candidate_task_count"] < n:
            continue
        for target in targets:
            if only_regions and region(target) not in only_regions:
                continue
            path = checkpoint_path(out, repo["repository_id"], n, target, phase)
            if path.exists():
                try:
                    old = json.loads(path.read_text(encoding="utf-8"))
                    if old.get("status") in {"COMPLETE", "TIME_BUDGET_EXCEEDED"}:
                        continue
                except (OSError, json.JSONDecodeError):
                    pass
            jobs.append({"repository_id": repo["repository_id"], "N": n, "target_delta": target,
                         "settings": settings, "seed": ff._hash_seed(SEED, n, repo["repository_id"], target)})
    results = []
    graph_base = next((p for p in (out, *out.parents) if p.name == "interaction_graph_v1"), None)
    if graph_base is None:
        raise ValueError("cannot locate interaction_graph_v1 input root")
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker,
                             initargs=(str(graph_base / "benchmark_sampling/task_overlap_nodes.parquet"),
                                       str(graph_base / "benchmark_sampling/task_overlap_edges.parquet"))) as pool:
        futures = {pool.submit(_worker_search, job): job for job in jobs}
        for future in as_completed(futures):
            job = futures[future]
            try:
                row = future.result()
            except Exception as exc:  # worker failure is isolated to this cell
                row = {"repository_id": job["repository_id"], "N": n, "target_delta": job["target_delta"],
                       "status": "WORKER_FAILED", "error": repr(exc), "starts": settings["starts"],
                       "local_swap_passes": settings["swaps"], "greedy_candidate_frontier": settings["frontier"]}
            row["repo_size_stratum"] = next(x["repository_size_stratum"] for x in repo_rows if x["repository_id"] == job["repository_id"])
            row["phase"] = phase
            row["search_budget"] = json.dumps(settings, sort_keys=True)
            _atomic_json(checkpoint_path(out, job["repository_id"], n, job["target_delta"]), row)
            results.append(row)
    return results


def run(root: Path, workers: int = 4) -> dict[str, Any]:
    started = time.perf_counter()
    base = root / "interaction_graph_v1"
    source = base / "benchmark_sampling"
    out = base / "overlap_feasibility_confirmatory"
    (out / "checkpoints").mkdir(parents=True, exist_ok=True)
    repo_rows = _read_rows(source / "selected_repositories.parquet", ["repository_id", "repository_size_stratum"])
    node_counts: dict[str, int] = {}
    for row in _read_rows(source / "task_overlap_nodes.parquet", ["repository_id"]):
        node_counts[row["repository_id"]] = node_counts.get(row["repository_id"], 0) + 1
    repo_rows = [{**r, "candidate_task_count": node_counts.get(r["repository_id"], 0)} for r in repo_rows]
    if len(repo_rows) != 64:
        raise ValueError("selected repository count changed")

    # Phase 1: N=64 screen. Checkpoints are published by the parent as each
    # future completes, so interruption loses at most one in-flight cell.
    n64_rows = _run_phase(out, repo_rows, 64, N64_TARGETS, SCREEN, workers)
    all_n64 = []
    for p in (out / "checkpoints").glob("*.json"):
        try:
            row = json.loads(p.read_text(encoding="utf-8"))
            if row.get("N") == 64 and row.get("status") == "COMPLETE":
                all_n64.append(row)
        except (OSError, json.JSONDecodeError):
            continue
    support_screen = _support(all_n64, 64)
    escalated = []
    for s in support_screen:
        if s["repository_support_count"] >= ESCALATION_LOWER_SUPPORT and s["repository_support_count"] < 20:
            escalated.append(s["region"])
    strong_rows = _run_phase(out, repo_rows, 64, N64_TARGETS, STRONG, workers, set(escalated), "strong") if escalated else []
    # Strong rows supersede screening in each cell by normal checkpoint resume.
    all_n64_raw = []
    for p in (out / "checkpoints").glob("*.json"):
        try:
            row = json.loads(p.read_text(encoding="utf-8"))
            if row.get("N") == 64 and row.get("status") == "COMPLETE":
                all_n64_raw.append(row)
        except (OSError, json.JSONDecodeError):
            pass
    # Strong-search cells supersede screening cells for the same repo/N/target.
    chosen: dict[tuple[str, int, float], dict[str, Any]] = {}
    for row in all_n64_raw:
        key = (row["repository_id"], row["N"], row["target_delta"])
        if key not in chosen or row.get("phase") == "strong":
            chosen[key] = row
    all_n64 = list(chosen.values())
    support_n64 = _support(all_n64, 64)
    survivors = {s["region"] for s in support_n64 if s["repository_support_count"] >= 20}
    n32_rows = []
    if survivors:
        n32_rows = _run_phase(out, repo_rows, 32, N32_TARGETS, STRONG, workers, survivors)
    all_n32 = []
    for p in (out / "checkpoints").glob("*.json"):
        try:
            row = json.loads(p.read_text(encoding="utf-8"))
            if row.get("N") == 32 and row.get("status") == "COMPLETE":
                all_n32.append(row)
        except (OSError, json.JSONDecodeError):
            pass

    # Publish aggregate artifacts only after checkpoint collection.
    _write(all_n64, out / "n64_target_results.parquet")
    _write(_support(all_n64, 64), out / "n64_bin_support.parquet")
    stability = [{k: r.get(k) for k in ("repository_id", "repo_size_stratum", "N", "target_delta", "starts", "start_values_json", "start_spread", "local_swap_improvement", "runtime_seconds", "unstable", "status")} for r in all_n64]
    _write(stability, out / "n64_search_stability.parquet")
    if all_n32:
        _write(all_n32, out / "n32_surviving_bin_results.parquet")

    previous = _load_previous_support(base)
    comparisons = []
    for s in _support(all_n64, 64):
        prev = previous.get(s["region"], {}).get(64, 0)
        comparisons.append({**s, "previous_support": prev, "support_gain": s["repository_support_count"] - prev})
    common = []
    for s in support_n64:
        if s["region"] not in survivors:
            continue
        n32s = next((x for x in _support(all_n32, 32) if x["region"] == s["region"]), None)
        prevs = previous.get(s["region"], {})
        vals = [prevs.get(n, 0) for n in (4, 8, 16)] + [n32s["repository_support_count"] if n32s else 0, s["repository_support_count"]]
        common.append({"region": s["region"], "support_by_required_N": vals, "min_support": min(vals)})
    summary = {"status": "COMPLETE", "workers": workers, "selected_repositories": 64,
               "n64_feasible_repositories": sum(r["candidate_task_count"] >= 64 for r in repo_rows),
               "n64_completed_target_cells": len(all_n64), "n64_screen_rows": len(n64_rows),
               "n64_strong_rows": len(strong_rows), "n32_executed": bool(survivors),
               "surviving_bins": sorted(survivors), "screen_support": support_screen,
               "n64_support": support_n64, "critical_comparisons": comparisons,
               "common_support": common, "threshold_labels_created": False,
               "previous_audit_modified": False, "wall_seconds": time.perf_counter() - started}
    _atomic_json(out / "adaptive_confirmatory_summary.json", summary)
    manifest = {"schema": "pact.concurrent-swesmith-overlap-feasibility-adaptive/v1",
                "status": "COMPLETE", "workers": workers, "N64_targets": list(N64_TARGETS),
                "N32_targets": list(N32_TARGETS), "screen_budget": SCREEN, "strong_budget": STRONG,
                "checkpoint_granularity": "repository,N,target_delta", "threshold_labels_created": False,
                "previous_audit_modified": False, "outputs": [p.name for p in out.iterdir() if p.name not in {"checkpoints"}],
                "wall_seconds": time.perf_counter() - started}
    _atomic_json(out / "adaptive_confirmatory_manifest.json", manifest)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(run(Path(__file__).resolve().parents[4], max(1, args.workers)), indent=2))
