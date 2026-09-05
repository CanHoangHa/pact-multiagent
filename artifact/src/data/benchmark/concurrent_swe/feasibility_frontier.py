"""Structural overlap-feasibility frontier audit for the frozen evaluation set.

This audit consumes the full candidate-task universe and existing H nodes/edges
read-only.  It produces no benchmark sample, no threshold labels, and no
execution outcomes.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ...common import sha256_file, utc_now, write_json

N_LEVELS = (4, 8, 16, 32, 64)
AUDIT_SEED = 20260907
RANDOM_EPISODES = 500
TARGET_GRID = (0.0, 0.25, 0.5, 0.75, 1.0)
SEARCH_STARTS = 2
INTERMEDIATE_STARTS = 1
SEARCH_ATTEMPTS = 256
GREEDY_CANDIDATE_FRONTIER = 64
LOCAL_SWAP_PASSES = 0
INSTABILITY_TOLERANCE = 0.05
BIN_WIDTH = 0.05


def _q(values: list[float], p: float) -> float | None:
    if not values:
        return None
    a = sorted(values)
    return a[min(len(a) - 1, max(0, math.ceil(len(a) * p) - 1))]


def _hash_seed(*parts: object) -> int:
    raw = ":".join(map(str, parts)).encode()
    return int(hashlib.sha256(raw).hexdigest()[:16], 16) % (2**63 - 1)


def _read_batches(path: Path, columns: list[str]) -> list[dict[str, Any]]:
    return [dict(x) for batch in pq.ParquetFile(path).iter_batches(columns=columns, batch_size=8192) for x in batch.to_pylist()]


def _adjacency(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> tuple[list[str], dict[str, set[str]], dict[tuple[str, str], list[str]]]:
    ids = sorted(str(x["instance_id"]) for x in nodes)
    adj = {x: set() for x in ids}
    evidence: dict[tuple[str, str], list[str]] = {}
    for e in edges:
        a, b = sorted((str(e["task_i"]), str(e["task_j"])))
        if a not in adj or b not in adj:
            continue
        adj[a].add(b); adj[b].add(a)
        evidence[(a, b)] = []
    return ids, adj, evidence


def _metrics(task_ids: list[str], adj: dict[str, set[str]], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]]) -> dict[str, Any]:
    chosen = set(task_ids)
    induced_edges = [(a, b) for a in task_ids for b in adj[a] & chosen if a < b]
    induced_adj = {x: set() for x in task_ids}
    for a, b in induced_edges:
        induced_adj[a].add(b); induced_adj[b].add(a)
    degrees = [len(induced_adj[x]) for x in task_ids]
    seen: set[str] = set(); components: list[int] = []
    for start in task_ids:
        if start in seen:
            continue
        stack = [start]; seen.add(start); size = 0
        while stack:
            x = stack.pop(); size += 1
            for y in induced_adj[x]:
                if y not in seen:
                    seen.add(y); stack.append(y)
        components.append(size)
    files = [f for x in task_ids for f in targets[x]]
    file_counts = Counter(files)
    return {
        "delta": sum(d > 0 for d in degrees) / len(task_ids),
        "rho": 2 * len(induced_edges) / (len(task_ids) * (len(task_ids) - 1)) if len(task_ids) > 1 else 0.0,
        "lcc_fraction": max(components, default=0) / len(task_ids),
        "max_degree_fraction": max(degrees, default=0) / (len(task_ids) - 1) if len(task_ids) > 1 else 0.0,
        "distinct_target_file_count": len(set(files)),
        "top_file_share": max(file_counts.values(), default=0) / len(task_ids),
        "connected_component_count": len(components),
        "induced_edge_count": len(induced_edges),
    }


def _fast_objective(task_ids: list[str], adj: dict[str, set[str]], objective: str) -> float:
    chosen = set(task_ids)
    edge_count = sum(len(adj[x] & chosen) for x in task_ids) / 2
    if objective == "rho":
        return 2 * edge_count / (len(task_ids) * (len(task_ids) - 1)) if len(task_ids) > 1 else 0.0
    return sum(bool(adj[x] & chosen) for x in task_ids) / len(task_ids)


def _episode_evidence(task_ids: list[str], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]]) -> list[dict[str, Any]]:
    chosen = set(task_ids); evidence = []
    adjacency = defaultdict(set)
    for a, b in edge_set:
        if a in chosen and b in chosen:
            adjacency[a].add(b); adjacency[b].add(a)
    for a in task_ids:
        for b in sorted(adjacency[a] & chosen):
            if a < b:
                evidence.append({"task_i": a, "task_j": b, "shared_target_files": sorted(set(targets[a]) & set(targets[b]))})
    return evidence


def _objective_value(metrics: dict[str, Any], objective: str) -> float:
    return float(metrics[objective])


def _greedy(ids: list[str], adj: dict[str, set[str]], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]], n: int, objective: str, direction: str, seed: int) -> tuple[list[str], dict[str, Any]]:
    rng = random.Random(seed)
    degree_order = sorted(ids, key=lambda x: (-len(adj[x]), x))
    if direction == "min":
        starts = sorted(ids, key=lambda x: (len(adj[x]), x))[:8]
    else:
        starts = degree_order[:8]
    pool = list(ids); rng.shuffle(pool); starts.extend(pool[:4])
    start = starts[seed % len(starts)]
    chosen = [start]
    remaining = set(ids); remaining.remove(start)
    for _ in range(1, n):
        def key(x: str) -> tuple:
            neighbors = len(adj[x] & set(chosen))
            candidate = chosen + [x]
            value = _fast_objective(candidate, adj, objective)
            if direction == "min":
                return (value, neighbors, len(adj[x]), x)
            return (-value, -neighbors, -len(adj[x]), x)
        ordered = sorted(remaining, key=lambda x: (len(adj[x]), x) if direction == "min" else (-len(adj[x]), x))
        shuffled = list(remaining); rng.shuffle(shuffled)
        candidate_pool = set(ordered[:GREEDY_CANDIDATE_FRONTIER] + shuffled[:64])
        candidates = sorted(candidate_pool, key=key)
        chosen.append(candidates[0]); remaining.remove(candidates[0])
    return sorted(chosen), _metrics(sorted(chosen), adj, targets, edge_set)


def _target_greedy(ids: list[str], adj: dict[str, set[str]], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]], n: int, objective: str, target: float, seed: int) -> tuple[list[str], dict[str, Any]]:
    rng = random.Random(seed)
    candidates = list(ids); rng.shuffle(candidates)
    chosen = [min(candidates, key=lambda x: (abs(len(adj[x]) / max(1, len(ids) - 1) - target), x))]
    remaining = set(ids); remaining.remove(chosen[0])
    for _ in range(1, n):
        current = _fast_objective(chosen, adj, objective)
        shuffled = list(remaining); rng.shuffle(shuffled)
        candidates = sorted(shuffled[:GREEDY_CANDIDATE_FRONTIER], key=lambda x: (abs(_fast_objective(chosen + [x], adj, objective) - target), x))
        chosen.append(candidates[0]); remaining.remove(candidates[0])
    return sorted(chosen), _metrics(sorted(chosen), adj, targets, edge_set)


def _local_swap(task_ids: list[str], ids: list[str], adj: dict[str, set[str]], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]], objective: str, direction: str, target: float | None, seed: int) -> tuple[list[str], dict[str, Any], float]:
    rng = random.Random(seed); chosen = list(task_ids); current = _metrics(chosen, adj, targets, edge_set); initial = current[objective]
    candidates = list(ids); rng.shuffle(candidates)
    for _ in range(LOCAL_SWAP_PASSES):
        improved = False
        for pos in range(len(chosen)):
            pool = candidates[:96] + chosen
            for replacement in pool:
                if replacement in chosen:
                    continue
                trial = sorted(chosen[:pos] + [replacement] + chosen[pos + 1:])
                metrics = _metrics(trial, adj, targets, edge_set)
                if target is not None:
                    old_score = abs(current[objective] - target); new_score = abs(metrics[objective] - target)
                    better = new_score < old_score
                elif direction == "min":
                    better = metrics[objective] < current[objective]
                else:
                    better = metrics[objective] > current[objective]
                if better:
                    chosen, current, improved = trial, metrics, True
        if not improved:
            break
    return chosen, current, abs(float(current[objective]) - initial)


def _search_frontier(ids: list[str], adj: dict[str, set[str]], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]], n: int, objective: str, direction: str, seed: int, starts: int = SEARCH_STARTS, target: float | None = None) -> dict[str, Any]:
    results = []; started = time.perf_counter()
    for start in range(starts):
        local_seed = _hash_seed(seed, objective, direction, n, start, target)
        if target is None:
            episode, metrics = _greedy(ids, adj, targets, edge_set, n, objective, direction, local_seed)
        else:
            episode, metrics = _target_greedy(ids, adj, targets, edge_set, n, objective, target, local_seed)
        episode, metrics, improvement = _local_swap(episode, ids, adj, targets, edge_set, objective, direction, target, local_seed)
        results.append({"task_ids": episode, "metrics": metrics, "improvement": improvement, "seed": local_seed})
    if target is None:
        key = lambda r: (r["metrics"][objective], r["task_ids"]) if direction == "min" else (-r["metrics"][objective], r["task_ids"])
    else:
        key = lambda r: (abs(r["metrics"][objective] - target), r["task_ids"])
    ordered = sorted(results, key=key); best = ordered[0]; values = [float(r["metrics"][objective]) for r in results]
    second = ordered[1] if len(ordered) > 1 else best
    return {"best": best, "second": second, "values": values, "starts": starts, "spread": max(values) - min(values), "runtime_seconds": time.perf_counter() - started}


def _witness_row(repo: str, stratum: str, n: int, objective: str, kind: str, result: dict[str, Any], targets: dict[str, tuple[str, ...]], edge_set: set[tuple[str, str]], target_value: float | None = None) -> dict[str, Any]:
    best = result["best"]; metrics = best["metrics"]
    return {"repository_id": repo, "repo_size_stratum": stratum, "N": n, "metric": objective, "witness_kind": kind, "target_value": target_value, "achieved_value": metrics[objective], "absolute_error": abs(metrics[objective] - target_value) if target_value is not None else None, "task_ids_json": json.dumps(best["task_ids"], separators=(",", ":")), "target_file_evidence_json": json.dumps(_episode_evidence(best["task_ids"], targets, edge_set), separators=(",", ":")), "induced_edge_count": metrics["induced_edge_count"], "construction_seed": best["seed"], "construction_method": "multi_start_greedy_local_swap", "starts": result["starts"], "best_value": metrics[objective], "second_best_value": result["second"]["metrics"][objective], "start_spread": result["spread"], "improvement_after_initial_greedy": best["improvement"], "runtime_seconds": result["runtime_seconds"], "unstable": result["spread"] > INSTABILITY_TOLERANCE}


def _bin(value: float) -> int:
    return min(19, max(0, int(math.floor(value / BIN_WIDTH))))


def _support_map(witnesses: list[dict[str, Any]], metric: str) -> list[dict[str, Any]]:
    rows = []
    for n in N_LEVELS:
        for b in range(20):
            subset = [w for w in witnesses if w["N"] == n and w["metric"] == metric and _bin(float(w["achieved_value"])) == b]
            by_repo = defaultdict(list)
            for w in subset: by_repo[w["repository_id"]].append(w)
            repo_count = len(by_repo)
            multi = sum(len(v) >= 2 for v in by_repo.values())
            diversity = []
            for vals in by_repo.values():
                sets = [set(json.loads(v["task_ids_json"])) for v in vals]
                if len(sets) > 1:
                    diversity.extend([len(a & b) / len(a | b) for a, b in itertools.combinations(sets, 2)])
            rows.append({"N": n, "metric": metric, "bin_index": b, "bin_lower": b * BIN_WIDTH, "bin_upper": 1.0 if b == 19 else (b + 1) * BIN_WIDTH, "repository_support_count": repo_count, "multiple_witness_repository_count": multi, "small_support_count": sum(any(x["repo_size_stratum"] == "SMALL" for x in v) for v in by_repo.values()), "medium_support_count": sum(any(x["repo_size_stratum"] == "MEDIUM" for x in v) for v in by_repo.values()), "large_support_count": sum(any(x["repo_size_stratum"] == "LARGE" for x in v) for v in by_repo.values()), "witness_count": len(subset), "median_witness_jaccard": statistics.median(diversity) if diversity else None, "support_reaches_20": repo_count >= 20})
    return rows


def _common_support(rows: list[dict[str, Any]], metric: str) -> dict[str, Any]:
    selected = [r for r in rows if r["metric"] == metric]
    by_bin = defaultdict(list)
    for r in selected: by_bin[r["bin_index"]].append(r)
    result = []
    for b, vals in sorted(by_bin.items()):
        support = {str(r["N"]): r["repository_support_count"] for r in vals}
        if len(support) == len(N_LEVELS):
            result.append({"bin_index": b, "bin_lower": b * BIN_WIDTH, "bin_upper": 1.0 if b == 19 else (b + 1) * BIN_WIDTH, "support_by_N": support, "min_N_repository_support": min(support.values()), "support_at_least_20_all_N": min(support.values()) >= 20})
    strong = [r for r in result if r["support_at_least_20_all_N"]]
    separated = any(abs(a["bin_index"] - b["bin_index"]) >= 2 for a, b in itertools.combinations(strong, 2)) and any(abs(a["bin_index"] - b["bin_index"]) >= 2 for a, b in itertools.combinations(result, 2))
    return {"metric": metric, "regions_supported_across_all_N": result, "regions_with_min_support_at_least_20": strong, "at_least_three_separated_regions_with_substantial_support": len(strong) >= 3 and separated}


def run(root: Path) -> dict[str, Any]:
    started = time.perf_counter()
    base = root / "interaction_graph_v1/benchmark_sampling"
    out = root / "interaction_graph_v1/overlap_feasibility"; out.mkdir(parents=True, exist_ok=True)
    node_path = base / "task_overlap_nodes.parquet"; edge_path = base / "task_overlap_edges.parquet"; repo_path = base / "selected_repositories.parquet"
    selected = _read_batches(repo_path, ["repository_id", "base_commit_full", "repository_size_stratum"])
    if len(selected) != 64 or len({x["repository_id"] for x in selected}) != 64:
        raise ValueError("evaluation repository selection is invalid")
    selected_ids = {x["repository_id"] for x in selected}; strata = {x["repository_id"]: x["repository_size_stratum"] for x in selected}
    nodes = _read_batches(node_path, ["repository_id", "instance_id", "base_commit_short", "base_commit_full", "target_files"])
    edges = _read_batches(edge_path, ["repository_id", "task_i", "task_j"])
    by_nodes = defaultdict(list); by_edges = defaultdict(list)
    for x in nodes: by_nodes[x["repository_id"]].append(x)
    for x in edges: by_edges[x["repository_id"]].append(x)
    if set(by_nodes) != selected_ids or any(x.get("base_commit_full") is None for x in nodes):
        raise ValueError("evaluation node population does not match selected repositories")
    frontier=[]; intermediate=[]; diagnostics=[]; stability=[]; random_rows=[]
    for repo in sorted(selected_ids):
        rs=by_nodes[repo]; es=by_edges[repo]; ids, adj, evidence = _adjacency(rs, es); targets={x["instance_id"]:tuple(sorted(set(x.get("target_files") or []))) for x in rs}; edge_set=set(evidence)
        for n in N_LEVELS:
            if len(ids) < n: continue
            random_rng=random.Random(_hash_seed(AUDIT_SEED, "random", repo, n)); random_metrics=[]
            for _ in range(RANDOM_EPISODES):
                episode=random_rng.sample(ids,n); random_metrics.append(_metrics(episode,adj,targets,edge_set))
            for metric in ("delta","rho"):
                vals=[float(x[metric]) for x in random_metrics]; iqr=_q(vals,.75)-_q(vals,.25)
                random_rows.append({"repository_id":repo,"repo_size_stratum":strata[repo],"N":n,"metric":metric,"sample_count":RANDOM_EPISODES,"random_observed_min":min(vals),"p05":_q(vals,.05),"p10":_q(vals,.10),"p25":_q(vals,.25),"median":_q(vals,.50),"p75":_q(vals,.75),"p90":_q(vals,.90),"p95":_q(vals,.95),"random_observed_max":max(vals),"mean":statistics.mean(vals),"stddev":statistics.pstdev(vals),"distinct_observed_values":len(set(vals)),"iqr":iqr})
                lo=_search_frontier(ids,adj,targets,edge_set,n,metric,"min",AUDIT_SEED,SEARCH_STARTS); hi=_search_frontier(ids,adj,targets,edge_set,n,metric,"max",AUDIT_SEED,SEARCH_STARTS)
                frontier.extend([_witness_row(repo,strata[repo],n,metric,"estimated_constructable_min",lo,targets,edge_set),_witness_row(repo,strata[repo],n,metric,"estimated_constructable_max",hi,targets,edge_set)])
                stability.append({"repository_id":repo,"N":n,"metric":metric,"starts":SEARCH_STARTS,"best_value":lo["best"]["metrics"][metric],"min_start_value":min(lo["values"]),"max_start_value":max(lo["values"]),"min_spread":lo["spread"],"max_best_value":hi["best"]["metrics"][metric],"max_start_value_low":min(hi["values"]),"max_start_value_high":max(hi["values"]),"max_spread":hi["spread"],"instability_tolerance":INSTABILITY_TOLERANCE,"unstable":lo["spread"]>INSTABILITY_TOLERANCE or hi["spread"]>INSTABILITY_TOLERANCE})
                for target in TARGET_GRID:
                    mid=_search_frontier(ids,adj,targets,edge_set,n,metric,"min",_hash_seed(AUDIT_SEED,"intermediate",repo,n,metric,target),INTERMEDIATE_STARTS,target)
                    intermediate.append(_witness_row(repo,strata[repo],n,metric,"intermediate",mid,targets,edge_set,target))
            diagnostics.append({"repository_id":repo,"repo_size_stratum":strata[repo],"N":n,"candidate_task_count":len(ids),"random_sample_count":RANDOM_EPISODES})
    def write(rows, name):
        if not rows: return
        pq.write_table(pa.Table.from_pylist(rows),out/name,compression="zstd")
    write(random_rows,"repo_n_random_null.parquet"); write(frontier,"repo_n_extreme_frontier.parquet"); write(intermediate,"repo_n_intermediate_witnesses.parquet"); write(diagnostics,"repo_n_diagnostics.parquet"); write(stability,"search_stability.parquet")
    support_delta=_support_map(frontier+intermediate,"delta"); support_rho=_support_map(frontier+intermediate,"rho"); write(support_delta,"delta_support_map.parquet"); write(support_rho,"rho_support_map.parquet")
    common={"delta":_common_support(support_delta,"delta"),"rho":_common_support(support_rho,"rho")}; write_json(out/"common_absolute_support.json",common)
    saturation={}
    for metric in ("delta","rho"):
        rows=[]
        for n in N_LEVELS:
            r=[x for x in random_rows if x["N"]==n and x["metric"]==metric]; f=[x for x in frontier if x["N"]==n and x["metric"]==metric]
            by_repo=defaultdict(dict)
            for x in f: by_repo[x["repository_id"]][x["witness_kind"]]=x["achieved_value"]
            widths=[v["estimated_constructable_max"]-v["estimated_constructable_min"] for v in by_repo.values() if len(v)==2]
            mins=[v["estimated_constructable_min"] for v in by_repo.values() if len(v)==2]
            rows.append({"N":n,"metric":metric,"median_random_iqr":statistics.median([x["iqr"] for x in r]) if r else None,"median_estimated_constructable_range":statistics.median(widths) if widths else None,"fraction_min_equal_1":sum(x==1 for x in mins)/len(mins) if mins else None,"fraction_range_le_0_10":sum(x<=.10 for x in widths)/len(widths) if widths else None,"fraction_range_le_0_20":sum(x<=.20 for x in widths)/len(widths) if widths else None,"distinct_observed_values":len({x["achieved_value"] for x in f})})
        saturation[metric]=rows
    write_json(out/"saturation_analysis.json",saturation)
    size_effects={}
    for metric in ("delta","rho"):
        by=defaultdict(list)
        for x in frontier:
            if x["witness_kind"].endswith("min") or x["witness_kind"].endswith("max"): by[(metric,x["repo_size_stratum"],x["N"],x["witness_kind"])].append(x["achieved_value"])
        size_effects[metric]={f"{s}:N{n}:{k}":{"median":statistics.median(v),"min":min(v),"max":max(v),"count":len(v)} for (m,s,n,k),v in by.items()}
    write_json(out/"repository_size_effects.json",size_effects)
    manifest={"schema":"pact.concurrent-swesmith-overlap-feasibility/v1","created_at":utc_now(),"status":"STRUCTURAL_ONLY","audit_seed":AUDIT_SEED,"selected_repositories":64,"repositories_processed":len(by_nodes),"candidate_tasks":len(nodes),"N_levels":list(N_LEVELS),"random_episodes_per_repo_N":RANDOM_EPISODES,"random_null_universe":"full candidate-task universe per repository before final curation","target_grid":list(TARGET_GRID),"search_starts":SEARCH_STARTS,"intermediate_starts":INTERMEDIATE_STARTS,"local_swap_passes":LOCAL_SWAP_PASSES,"instability_tolerance":INSTABILITY_TOLERANCE,"support_rule":"actual witness achieved value in diagnostic bin; no min/max interpolation","threshold_labels_created":False,"evaluation_graph_inputs":{"nodes_sha256":sha256_file(node_path),"edges_sha256":sha256_file(edge_path),"repositories_sha256":sha256_file(repo_path)},"wall_seconds":time.perf_counter()-started,"outputs":{p.name:sha256_file(p) for p in out.iterdir() if p.suffix in (".parquet",".json") and p.name!="feasibility_manifest.json"}}
    write_json(out/"feasibility_manifest.json",manifest); return manifest


if __name__ == "__main__":
    print(json.dumps(run(Path(__file__).resolve().parents[4]), indent=2))
