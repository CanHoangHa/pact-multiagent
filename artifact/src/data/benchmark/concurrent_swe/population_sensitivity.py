"""Full 129-repository population sensitivity audit for delta regions."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from . import feasibility_frontier as ff
from . import feasibility_confirmatory as fc
from . import confirmatory_adaptive as adaptive


N_LEVELS = (4, 8, 16, 32, 64)
REGIONS = {
    "A_0.45_0.55": (0.45, 0.55, False),
    "B_0.75_0.80": (0.75, 0.80, False),
    "C_0.95_1.00": (0.95, 1.00, True),
}
SCREEN = {"starts": 4, "swaps": 2, "frontier": 128}
STRONG = {"starts": 8, "swaps": 4, "frontier": 256}
SEED = 20260911

_POP_NODES: dict[str, list[dict[str, Any]]] = {}
_POP_CACHE: dict[str, tuple[list[str], dict[str, set[str]], dict[str, tuple[str, ...]], set[tuple[str, str]], dict[str, Any]]] = {}
_POP_BASE: dict[str, tuple[str, str]] = {}


def lattice_targets(n: int, lo: float, hi: float, include_hi: bool = False) -> tuple[float, ...]:
    values = []
    for k in range(n + 1):
        value = k / n
        if lo <= value <= hi if include_hi else lo <= value < hi:
            values.append(value)
    return tuple(values)


def in_region(value: float, bounds: tuple[float, float, bool]) -> bool:
    lo, hi, inclusive = bounds
    return lo <= value <= hi if inclusive else lo <= value < hi


def _hash_seed(*parts: object) -> int:
    return int.from_bytes(hashlib.sha256("|".join(map(str, parts)).encode()).digest()[:8], "big")


def _checkpoint(out: Path, repo: str, n: int, region: str, target: float, phase: str = "screen") -> Path:
    key = hashlib.sha256(f"{phase}|{repo}|{n}|{region}|{target:.12f}".encode()).hexdigest()[:24]
    return out / "checkpoints" / f"{phase}-{key}.json"


def _atomic(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(row, indent=2), encoding="utf-8")
    tmp.replace(path)


def _init_population_worker(node_path: str, repo_ids: list[str], base_map: dict[str, tuple[str, str]]) -> None:
    global _POP_NODES, _POP_BASE
    _POP_BASE = base_map
    wanted = set(repo_ids)
    rows = pq.read_table(node_path, columns=["instance_id", "repository_id", "base_commit_short", "target_files"]).to_pylist()
    _POP_NODES = {}
    for row in rows:
        if row["repository_id"] in wanted:
            _POP_NODES.setdefault(row["repository_id"], []).append(row)
    ff._local_swap = fc._confirm_local_swap


def _worker(job: dict[str, Any]) -> dict[str, Any]:
    repo, n, reg, target, settings = job["repository_id"], job["N"], job["region"], job["target_delta"], job["settings"]
    if repo not in _POP_CACHE:
        nodes = _POP_NODES[repo]
        ids = sorted(x["instance_id"] for x in nodes)
        targets = {x["instance_id"]: tuple(x["target_files"] or []) for x in nodes}
        inv: dict[str, list[str]] = {}
        for task, files in targets.items():
            for file in set(files):
                inv.setdefault(file, []).append(task)
        adj = {task: set() for task in ids}
        for tasks in inv.values():
            for i, a in enumerate(tasks):
                for b in tasks[i + 1:]:
                    adj[a].add(b); adj[b].add(a)
        edge_set = {(min(a, b), max(a, b)) for a in ids for b in adj[a] if a < b}
        base_short = nodes[0]["base_commit_short"]
        base_full = _POP_BASE[repo][1]
        meta = {"candidate_task_count": len(ids), "edge_count": len(edge_set),
                "distinct_target_files": len(inv), "base_commit_short": base_short, "base_commit_full": base_full}
        _POP_CACHE[repo] = (ids, adj, targets, edge_set, meta)
    ids, adj, targets, edge_set, meta = _POP_CACHE[repo]
    ff.GREEDY_CANDIDATE_FRONTIER = settings["frontier"]
    fc.LOCAL_SWAPS = settings["swaps"]
    started = time.perf_counter()
    result = ff._search_frontier(ids, adj, targets, edge_set, n, "delta", "min",
                                 job["seed"], settings["starts"], target)
    best = result["best"]
    return {"repository_id": repo, "repo_size_stratum": job["repo_size_stratum"], "N": n,
            "region": reg, "target_delta": target, "achieved_delta": best["metrics"]["delta"],
            "target_error": abs(best["metrics"]["delta"] - target), "achieved_rho": best["metrics"]["rho"],
            "task_ids_json": json.dumps(best["task_ids"], separators=(",", ":")),
            "target_file_evidence_json": json.dumps(ff._episode_evidence(best["task_ids"], targets, edge_set), separators=(",", ":")),
            "starts": settings["starts"], "local_swap_passes": settings["swaps"],
            "greedy_candidate_frontier": settings["frontier"], "start_values_json": json.dumps(result["values"], separators=(",", ":")),
            "start_spread": result["spread"], "local_swap_improvement": best["improvement"],
            "runtime_seconds": time.perf_counter() - started, "unstable": result["spread"] > ff.INSTABILITY_TOLERANCE,
            "status": "COMPLETE", "construction_seed": best["seed"], **meta}


def _read(path: Path, cols: list[str]) -> list[dict[str, Any]]:
    return pq.read_table(path, columns=cols).to_pylist()


def _write(rows: list[dict[str, Any]], path: Path) -> None:
    if rows:
        pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def _run_jobs(out: Path, repos: list[dict[str, Any]], jobs: list[dict[str, Any]], workers: int, phase: str) -> list[dict[str, Any]]:
    pending = []
    for job in jobs:
        path = _checkpoint(out, job["repository_id"], job["N"], job["region"], job["target_delta"], phase)
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                if old.get("status") == "COMPLETE":
                    continue
            except (OSError, json.JSONDecodeError):
                pass
        pending.append(job)
    if not pending:
        return []
    base_map = {r["repository_id"]: (r["base_commit_short"], r["base_commit_full"]) for r in repos}
    repo_ids = [r["repository_id"] for r in repos]
    graph_base = next(p for p in (out, *out.parents) if p.name == "interaction_graph_v1")
    node_path = graph_base.parent / "data/curated/swe_smith_python_instances.parquet"
    results = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_population_worker,
                             initargs=(str(node_path), repo_ids, base_map)) as pool:
        future_map = {pool.submit(_worker, j): j for j in pending}
        for future in as_completed(future_map):
            job = future_map[future]
            try:
                row = future.result()
            except Exception as exc:
                row = {"repository_id": job["repository_id"], "repo_size_stratum": job["repo_size_stratum"],
                       "N": job["N"], "region": job["region"], "target_delta": job["target_delta"],
                       "status": "WORKER_FAILED", "error": repr(exc)}
            row["phase"] = phase
            _atomic(_checkpoint(out, job["repository_id"], job["N"], job["region"], job["target_delta"], phase), row)
            results.append(row)
    return results


def _collect(out: Path) -> list[dict[str, Any]]:
    chosen = {}
    for p in (out / "checkpoints").glob("*.json"):
        try:
            row = json.loads(p.read_text(encoding="utf-8"))
            if row.get("status") != "COMPLETE":
                continue
            key = (row["repository_id"], row["N"], row["region"], row["target_delta"])
            if key not in chosen or row.get("phase") == "strong":
                chosen[key] = row
        except (OSError, json.JSONDecodeError):
            pass
    return list(chosen.values())


def _support(rows: list[dict[str, Any]], repos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for reg, bounds in REGIONS.items():
        for n in N_LEVELS:
            feasible = [r for r in repos if r["candidate_task_count"] >= n]
            rr = [r for r in rows if r["region"] == reg and r["N"] == n and in_region(r["achieved_delta"], bounds)]
            by_repo = {r["repository_id"]: r for r in rr}
            all_w = [r for r in rows if r["region"] == reg and r["N"] == n]
            distinct = {}
            for r in all_w:
                distinct.setdefault(r["repository_id"], set()).add(r["task_ids_json"])
            out.append({"region": reg, "N": n, "feasible_repositories": len(feasible),
                        "support_count": len(by_repo), "support_rate": len(by_repo) / len(feasible) if feasible else 0,
                        "multiple_witness_support_count": sum(len(v) >= 2 for v in distinct.values()),
                        "small_support_count": sum(by_repo[k]["repo_size_stratum"] == "SMALL" for k in by_repo),
                        "medium_support_count": sum(by_repo[k]["repo_size_stratum"] == "MEDIUM" for k in by_repo),
                        "large_support_count": sum(by_repo[k]["repo_size_stratum"] == "LARGE" for k in by_repo)})
    return out


def _selected_rows(base: Path) -> list[dict[str, Any]]:
    rows = _read(base / "overlap_feasibility/repo_n_intermediate_witnesses.parquet",
                 ["repository_id", "N", "metric", "achieved_value", "task_ids_json"])
    rows += _read(base / "overlap_feasibility/repo_n_extreme_frontier.parquet",
                  ["repository_id", "N", "metric", "achieved_value", "task_ids_json"])
    half = base / "overlap_feasibility_confirmatory/delta_half_check/n64_half_region_targets.parquet"
    if half.exists():
        rows += [{"repository_id": r["repository_id"], "N": 64, "metric": "delta",
                  "achieved_value": r["achieved_delta"], "task_ids_json": r["task_ids_json"]}
                 for r in _read(half, ["repository_id", "N", "achieved_delta", "task_ids_json"])]
    return rows


def _resample(all_support: dict[tuple[str, str, int], bool], strata: dict[str, list[str]], reps: int = 10000) -> list[dict[str, Any]]:
    rng = random.Random(SEED)
    rows = []
    for i in range(reps):
        chosen = [*rng.sample(strata["SMALL"], 21), *rng.sample(strata["MEDIUM"], 21), *rng.sample(strata["LARGE"], 22)]
        row = {"sample_id": i, "small_count": 21, "medium_count": 21, "large_count": 22}
        for reg in REGIONS:
            for n in N_LEVELS:
                row[f"{reg}_N{n}_support"] = sum(all_support.get((repo, reg, n), False) for repo in chosen)
        row["three_region_design_supported"] = all(row[f"{reg}_N{n}_support"] >= 20 for reg in REGIONS for n in N_LEVELS)
        rows.append(row)
    return rows


def run(root: Path, workers: int = 4) -> dict[str, Any]:
    started = time.perf_counter()
    base = root / "interaction_graph_v1"
    out = base / "overlap_population_sensitivity"
    (out / "checkpoints").mkdir(parents=True, exist_ok=True)
    scan = _read(base / "audits/swesmith_repository_size_scan_005/repository_size_evidence.parquet",
                 ["repository_id", "base_commit_short", "base_commit_full", "source_file_count", "resolution_status"])
    usable = [r for r in scan if r["resolution_status"] == "COMPLETE"]
    unavailable = [r for r in scan if r["resolution_status"] != "COMPLETE"]
    selected = _read(base / "benchmark_sampling/selected_repositories.parquet",
                     ["repository_id", "base_commit_short", "base_commit_full", "source_file_count", "repository_size_stratum"])
    selected_ids = {r["repository_id"] for r in selected}
    usable_sorted = sorted(usable, key=lambda r: (r["source_file_count"], r["repository_id"]))
    strata = {}
    for i, r in enumerate(usable_sorted):
        strata[r["repository_id"]] = ("SMALL" if i < 43 else "MEDIUM" if i < 86 else "LARGE")
    usable = [{**r, "repository_size_stratum": strata[r["repository_id"]]} for r in usable]
    usable_map = {r["repository_id"]: r for r in usable}
    selected = [{**r, "candidate_task_count": 0} for r in selected]
    nodes_selected = _read(base / "benchmark_sampling/task_overlap_nodes.parquet", ["repository_id"])
    counts = {}
    for r in nodes_selected: counts[r["repository_id"]] = counts.get(r["repository_id"], 0) + 1
    selected = [{**r, "candidate_task_count": counts.get(r["repository_id"], 0)} for r in selected]
    selected_by = {r["repository_id"]: r for r in selected}
    additional = [{**r, "candidate_task_count": 0} for r in usable if r["repository_id"] not in selected_ids]
    if len(usable) != 129 or len(selected) != 64 or len(additional) != 65 or selected_ids & {r["repository_id"] for r in additional}:
        raise ValueError("population/evaluation partition mismatch")
    # Count additional task populations from normalized curated data.
    curated = _read(root / "data/curated/swe_smith_python_instances.parquet", ["repository_id"])
    add_counts = {}
    for r in curated:
        if r["repository_id"] in {x["repository_id"] for x in additional}:
            add_counts[r["repository_id"]] = add_counts.get(r["repository_id"], 0) + 1
    additional = [{**r, "candidate_task_count": add_counts.get(r["repository_id"], 0)} for r in additional]

    jobs = []
    for repo in additional:
        for n in N_LEVELS:
            if repo["candidate_task_count"] < n: continue
            for reg, (lo, hi, incl) in REGIONS.items():
                for target in lattice_targets(n, lo, hi, incl):
                    jobs.append({"repository_id": repo["repository_id"], "repo_size_stratum": repo["repository_size_stratum"],
                                 "N": n, "region": reg, "target_delta": target,
                                 "settings": SCREEN, "seed": _hash_seed(SEED, repo["repository_id"], n, reg, target)})
    _run_jobs(out, additional, jobs, workers, "screen")
    rows = _collect(out)
    support_additional = _support(rows, additional)
    # Escalate only cells in the 15-19 support band, and only negative repos.
    strong_jobs = []
    for s in support_additional:
        if 15 <= s["support_count"] < 20:
            reg = s["region"]; n = s["N"]; bounds = REGIONS[reg]
            supported = {r["repository_id"] for r in rows if r["region"] == reg and r["N"] == n and in_region(r["achieved_delta"], bounds)}
            for repo in additional:
                if repo["candidate_task_count"] < n or repo["repository_id"] in supported: continue
                for target in lattice_targets(n, bounds[0], bounds[1], bounds[2]):
                    strong_jobs.append({"repository_id": repo["repository_id"], "repo_size_stratum": repo["repository_size_stratum"],
                                        "N": n, "region": reg, "target_delta": target, "settings": STRONG,
                                        "seed": _hash_seed(SEED, "strong", repo["repository_id"], n, reg, target)})
    _run_jobs(out, additional, strong_jobs, workers, "strong")
    rows = _collect(out)

    selected_w = _selected_rows(base)
    all_rows = rows + [{"repository_id": r["repository_id"], "repo_size_stratum": selected_by[r["repository_id"]]["repository_size_stratum"],
                        "N": r["N"], "region": reg, "achieved_delta": r["achieved_value"], "task_ids_json": r["task_ids_json"]}
                       for r in selected_w if r["metric"] == "delta" for reg, bounds in REGIONS.items() if in_region(r["achieved_value"], bounds)]
    all_repos = usable
    # Support booleans, reusing actual selected witnesses and new actual witnesses.
    support_all = _support(all_rows, [{**r, "candidate_task_count": (selected_by.get(r["repository_id"], {}).get("candidate_task_count", 0) or add_counts.get(r["repository_id"], 0))} for r in all_repos])
    _write(rows, out / "population_region_witnesses.parquet")
    _write(support_all, out / "population_region_support.parquet")
    _write(additional, out / "remaining65_task_overlap_summary.parquet")
    repo_manifest = [{**r, "population_status": "HISTORICAL_SNAPSHOT_UNAVAILABLE"} for r in unavailable] + [{**r, "population_status": "USABLE"} for r in usable]
    _write(repo_manifest, out / "population_repository_manifest.parquet")

    # Frozen-vs-population comparison and resampling support matrix.
    selected_support = _support([r for r in all_rows if r["repository_id"] in selected_ids], selected)
    comparison = []
    for p in support_all:
        f = next(x for x in selected_support if x["region"] == p["region"] and x["N"] == p["N"])
        comparison.append({"region": p["region"], "N": p["N"], "frozen_feasible": f["feasible_repositories"],
                           "frozen_support": f["support_count"], "frozen_rate": f["support_rate"],
                           "population_feasible": p["feasible_repositories"], "population_support": p["support_count"],
                           "population_rate": p["support_rate"], "support_rate_difference": p["support_rate"] - f["support_rate"]})
    _write(comparison, out / "frozen64_vs_population129.parquet")
    support_bool = {(r["repository_id"], reg, n): any(x["repository_id"] == r["repository_id"] and x["N"] == n and x["region"] == reg and in_region(x["achieved_delta"], REGIONS[reg]) for x in all_rows) for r in all_repos for reg in REGIONS for n in N_LEVELS}
    strata_ids = {s: [r["repository_id"] for r in all_repos if r["repository_size_stratum"] == s] for s in ("SMALL", "MEDIUM", "LARGE")}
    samples = _resample(support_bool, strata_ids)
    _write(samples, out / "stratified_resampling_64.parquet")

    def dist(key: str) -> dict[str, Any]:
        vals = sorted(r[key] for r in samples)
        return {"mean": sum(vals)/len(vals), "median": vals[len(vals)//2], "p05": vals[int(.05*len(vals))], "p10": vals[int(.10*len(vals))],
                "p25": vals[int(.25*len(vals))], "p75": vals[int(.75*len(vals))], "p90": vals[int(.90*len(vals))], "p95": vals[int(.95*len(vals))],
                "min": vals[0], "max": vals[-1], "fraction_ge_20": sum(v >= 20 for v in vals)/len(vals)}
    resampling = {f"{reg}_N{n}": dist(f"{reg}_N{n}_support") for reg in REGIONS for n in N_LEVELS}
    three = sum(r["three_region_design_supported"] for r in samples) / len(samples)
    summary = {"status": "COMPLETE", "python_curated_repositories": 131, "unavailable_repositories": [r["repository_id"] for r in unavailable],
               "usable_repositories": 129, "frozen_evaluation_repositories": 64, "additional_repositories": 65, "workers": workers,
               "screen_budget": SCREEN, "strong_budget": STRONG, "additional_target_cells": len(jobs), "strong_cells": len(strong_jobs),
               "population_support": support_all, "frozen_vs_population": comparison, "resampling": resampling,
               "three_region_design_fraction": three, "threshold_labels_created": False, "evaluation_reselection": False,
               "wall_seconds": time.perf_counter() - started}
    (out / "selection_sensitivity_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    manifest = {"schema": "pact.concurrent-swesmith-overlap-population-sensitivity/v1", **summary,
                "resampling_count": 10000, "stratum_allocation": {"SMALL": 21, "MEDIUM": 21, "LARGE": 22},
                "outputs": [p.name for p in out.iterdir() if p.name != "checkpoints"]}
    (out / "population_sensitivity_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--workers", type=int, default=4); a = ap.parse_args()
    print(json.dumps(run(Path(__file__).resolve().parents[4], max(1, a.workers)), indent=2))
