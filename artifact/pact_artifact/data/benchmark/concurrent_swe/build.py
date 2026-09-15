"""Deterministic, metadata-only SWE-smith concurrent benchmark construction.

This module constructs the temporary task-overlap graphs used to audit
concurrent benchmark feasibility.  It deliberately does not hydrate Git
objects, execute tasks, or construct the Interaction Graph.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import statistics
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any, Iterable

import pyarrow as pa
import pyarrow.parquet as pq

from ...common import sha256_file, utc_now, write_json

DEFAULT_SEED = 20260905
TARGET_REPOSITORIES = 64
TARGET_TASKS = 3000
VALID_STATUSES = {"COMPLETE"}
N_LEVELS = (4, 8, 16, 32, 64)
TIERS = ("LOW", "MEDIUM", "HIGH")


def stable_hash(seed: int, value: str) -> str:
    return hashlib.sha256(f"{seed}:{value}".encode("utf-8")).hexdigest()


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, max(0, math.ceil(q * len(values)) - 1))]


def rank_tertiles(rows: Iterable[dict[str, Any]]) -> dict[str, str]:
    """Assign exact rank-based tertiles, with deterministic ID tie breaking."""
    rows = sorted(rows, key=lambda r: (int(r["source_file_count"]), str(r["repository_id"])))
    n = len(rows)
    result: dict[str, str] = {}
    for rank, row in enumerate(rows):
        if rank * 3 < n:
            s = "SMALL"
        elif rank * 3 >= n * 2:
            s = "LARGE"
        else:
            s = "MEDIUM"
        result[str(row["repository_id"])] = s
    return result


def largest_remainder(total: int, weights: dict[str, int]) -> dict[str, int]:
    denominator = sum(weights.values())
    raw = {k: total * v / denominator for k, v in weights.items()}
    out = {k: int(v) for k, v in raw.items()}
    remainder = total - sum(out.values())
    for k in sorted(weights, key=lambda x: (-(raw[x] - out[x]), x))[:remainder]:
        out[k] += 1
    return out


def select_repositories(size_rows: list[dict[str, Any]], *, seed: int = DEFAULT_SEED,
                        target: int = TARGET_REPOSITORIES) -> list[dict[str, Any]]:
    if len(size_rows) != 129:
        raise ValueError(f"expected 129 valid repositories, found {len(size_rows)}")
    if len({r["repository_id"] for r in size_rows}) != 129:
        raise ValueError("repository IDs are not unique")
    if any(r.get("resolution_status") != "COMPLETE" or not r.get("base_commit_full") for r in size_rows):
        raise ValueError("size evidence contains unresolved repositories")
    strata = rank_tertiles(size_rows)
    groups = {s: [r for r in size_rows if strata[r["repository_id"]] == s] for s in ("SMALL", "MEDIUM", "LARGE")}
    quotas = largest_remainder(target, {k: len(v) for k, v in groups.items()})
    chosen: list[dict[str, Any]] = []
    for s in ("SMALL", "MEDIUM", "LARGE"):
        for row in sorted(groups[s], key=lambda r: (stable_hash(seed, str(r["repository_id"])), str(r["repository_id"])))[:quotas[s]]:
            x = dict(row)
            x["repository_size_stratum"] = s
            x["selection_seed"] = seed
            x["selection_version"] = "concurrent-swesmith/v1"
            chosen.append(x)
    if len(chosen) != target or len({r["repository_id"] for r in chosen}) != target:
        raise AssertionError("repository selection gate failed")
    return sorted(chosen, key=lambda r: (r["repository_size_stratum"], r["repository_id"]))


def normalize_files(value: Any) -> list[str]:
    if value is None:
        return []
    return sorted({str(x) for x in value if x is not None and str(x)})


def build_overlap(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_repo_file: dict[tuple[str, str], list[str]] = defaultdict(list)
    targets: dict[str, list[str]] = {}
    node_repo = {str(r["instance_id"]): str(r["repository_id"]) for r in nodes}
    for row in nodes:
        iid = str(row["instance_id"])
        files = normalize_files(row.get("target_files"))
        targets[iid] = files
        for f in files:
            by_repo_file[(str(row["repository_id"]), f)].append(iid)
    shared: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (repo, _file), ids in by_repo_file.items():
        for a, b in itertools.combinations(sorted(set(ids)), 2):
            shared[(a, b)].add(_file)
    out = []
    for (a, b), files in sorted(shared.items()):
        repo = node_repo[a]
        af, bf = targets[a], targets[b]
        key = f"{repo}|{a}|{b}"
        out.append({
            "edge_id": hashlib.sha256(key.encode()).hexdigest(),
            "repository_id": repo,
            "task_i": a,
            "task_j": b,
            "shared_target_files": sorted(files),
            "shared_file_count": len(files),
            "target_file_count_i": len(af),
            "target_file_count_j": len(bf),
            "jaccard_overlap": len(files) / len(set(af) | set(bf)),
        })
    return out


def density(task_ids: list[str], edges: list[dict[str, Any]]) -> float:
    ids = set(task_ids)
    touched: set[str] = set()
    for e in edges:
        if e["task_i"] in ids and e["task_j"] in ids:
            touched.update((e["task_i"], e["task_j"]))
    return len(touched) / len(ids) if ids else 0.0


def _components(ids: list[str], edges: list[dict[str, Any]]) -> list[list[str]]:
    adj = {i: set() for i in ids}
    for e in edges:
        if e["task_i"] in adj and e["task_j"] in adj:
            adj[e["task_i"]].add(e["task_j"])
            adj[e["task_j"]].add(e["task_i"])
    seen: set[str] = set(); result = []
    for start in sorted(ids):
        if start in seen: continue
        q = [start]; seen.add(start); component = []
        while q:
            x = q.pop(); component.append(x)
            for y in sorted(adj[x]):
                if y not in seen: seen.add(y); q.append(y)
        result.append(sorted(component))
    return result


def constructability(repo_nodes: list[dict[str, Any]], repo_edges: list[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    ids = sorted(str(r["instance_id"]) for r in repo_nodes)
    degrees = Counter()
    for e in repo_edges:
        degrees[e["task_i"]] += 1; degrees[e["task_j"]] += 1
    # These are deliberately representative structural witnesses, not frozen
    # LOW/MEDIUM/HIGH classifications. Numeric tier thresholds are unspecified.
    rows = []
    for n in N_LEVELS:
        if len(ids) < n:
            for tier in TIERS:
                rows.append({"repository_id": repo_nodes[0]["repository_id"], "n_tasks": n, "overlap_tier": tier, "candidate_task_count": len(ids), "feasible": None, "representative_delta": None, "episode_task_ids": [], "search_seed": seed, "attempts": 0, "reason": "fewer candidate tasks than N; numeric thresholds unspecified"})
            continue
        low = sorted(ids, key=lambda x: (degrees[x], stable_hash(seed + n, x)))[:n]
        high = sorted(ids, key=lambda x: (-degrees[x], stable_hash(seed + n, x)))[:n]
        med = sorted(ids, key=lambda x: (abs(degrees[x] - statistics.median(degrees.values())), stable_hash(seed + n, x)))[:n]
        for tier, witness in (("LOW", low), ("MEDIUM", med), ("HIGH", high)):
            rows.append({"repository_id": repo_nodes[0]["repository_id"], "n_tasks": n, "overlap_tier": tier, "candidate_task_count": len(ids), "feasible": None, "representative_delta": density(witness, repo_edges), "episode_task_ids": witness, "search_seed": seed + n, "attempts": 1, "reason": "numeric LOW/MEDIUM/HIGH thresholds unspecified; structural witness only"})
    return rows


def summary(repo_nodes: list[dict[str, Any]], repo_edges: list[dict[str, Any]], stratum: str) -> dict[str, Any]:
    ids = [str(r["instance_id"]) for r in repo_nodes]
    deg = Counter()
    files = set()
    for r in repo_nodes: files.update(normalize_files(r.get("target_files")))
    for e in repo_edges: deg[e["task_i"]] += 1; deg[e["task_j"]] += 1
    comps = _components(ids, repo_edges)
    vals = [deg[i] for i in ids]
    return {"repository_id": repo_nodes[0]["repository_id"], "repository_size_stratum": stratum, "candidate_task_count": len(ids), "overlap_edge_count": len(repo_edges), "isolated_task_count": sum(v == 0 for v in vals), "connected_component_count": len(comps), "largest_component_size": max(map(len, comps), default=0), "degree_min": min(vals, default=0), "degree_median": statistics.median(vals) if vals else None, "degree_p90": quantile(vals, .90), "degree_max": max(vals, default=0), "multi_file_task_count": sum(len(normalize_files(r.get("target_files"))) >= 2 for r in repo_nodes), "distinct_target_file_count": len(files), "candidate_task_overlap_density": sum(v > 0 for v in vals) / len(vals) if vals else 0.0}


def write_table(rows: list[dict[str, Any]], path: Path) -> None:
    if not rows:
        raise ValueError(f"cannot write empty table {path}")
    pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def run(root: Path, *, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    source = root / "data/curated/swe_smith_python_instances.parquet"
    plan = root / "data/curated/swe_smith_python_clone_plan.parquet"
    size = root / "interaction_graph_v1/audits/swesmith_repository_size_scan_005/repository_size_evidence.parquet"
    out = root / "interaction_graph_v1/benchmark_sampling"
    manifests = root / "interaction_graph_v1/manifests"
    out.mkdir(parents=True, exist_ok=True); manifests.mkdir(parents=True, exist_ok=True)
    size_rows = [dict(x) for x in pq.read_table(size).to_pylist() if x.get("resolution_status") == "COMPLETE"]
    plan_ids = {str(x["repository_id"]) for x in pq.read_table(plan).to_pylist()}
    if len(plan_ids) != 131: raise ValueError(f"expected 131 curated repositories, found {len(plan_ids)}")
    selected = select_repositories(size_rows, seed=seed)
    selected_ids = {x["repository_id"] for x in selected}
    write_table(selected, manifests / "selected_swesmith_repositories_pre_task_sampling.parquet")
    write_table(selected, out / "selected_repositories.parquet")
    source_columns = ["source_dataset", "source_version", "source_record_id", "instance_id", "repo_source", "repository_id", "repository_owner", "repository_name", "base_commit_short", "image_name", "language", "target_files", "target_file_count", "fail_to_pass", "pass_to_pass", "test_files", "patch", "problem_statement", "eligible", "exclusion_reason", "repository_size_stratum", "label_version"]
    rows = []
    for batch in pq.ParquetFile(source).iter_batches(columns=source_columns, batch_size=4096):
        rows.extend(dict(x) for x in batch.to_pylist() if x.get("repository_id") in selected_ids and x.get("eligible", True))
    if len({x["instance_id"] for x in rows}) != len(rows): raise ValueError("duplicate instance IDs in candidate population")
    node_rows = []
    for x in rows:
        y = dict(x); y["base_commit_full"] = next(r["base_commit_full"] for r in selected if r["repository_id"] == x["repository_id"])
        y["repository_size_stratum"] = next(r["repository_size_stratum"] for r in selected if r["repository_id"] == x["repository_id"])
        node_rows.append(y)
    write_table(node_rows, out / "task_overlap_nodes.parquet")
    edges = build_overlap(node_rows)
    write_table(edges, out / "task_overlap_edges.parquet")
    by_repo_nodes = defaultdict(list); by_repo_edges = defaultdict(list)
    for x in node_rows: by_repo_nodes[x["repository_id"]].append(x)
    for x in edges: by_repo_edges[x["repository_id"]].append(x)
    summaries = []; construct = []
    for repo in sorted(by_repo_nodes):
        s = next(x["repository_size_stratum"] for x in selected if x["repository_id"] == repo)
        summaries.append(summary(by_repo_nodes[repo], by_repo_edges[repo], s))
        construct.extend(constructability(by_repo_nodes[repo], by_repo_edges[repo], seed))
    write_table(summaries, out / "task_overlap_repository_summary.parquet")
    write_table(construct, out / "episode_constructability.parquet")
    req = []
    for s in summaries:
        # Heuristic reserve requirement: enough candidates for the largest
        # protocol level, bounded by available tasks. This is not a proof.
        req.append({"repository_id": s["repository_id"], "estimated_minimum_functional_pool_size": min(s["candidate_task_count"], 64), "candidate_task_count": s["candidate_task_count"], "basis": "heuristic max-N capacity plus overlap witnesses; numeric tier cutoffs unspecified", "protocol_safe": False})
    write_table(req, out / "repository_task_pool_requirements.parquet")
    checksums = {p.name: sha256_file(p) for p in [out / "selected_repositories.parquet", out / "task_overlap_nodes.parquet", out / "task_overlap_edges.parquet", out / "task_overlap_repository_summary.parquet", out / "episode_constructability.parquet", out / "repository_task_pool_requirements.parquet"]}
    audit = {"status": "PROTOCOL_AMBIGUOUS", "created_at": utc_now(), "source": {"path": source.as_posix(), "sha256": sha256_file(source), "revision": "ea6d7173829c7ec8fa16c22055699ff2e9188091"}, "repository_size_evidence": {"path": size.as_posix(), "sha256": sha256_file(size)}, "valid_repository_population": len(size_rows), "selected_repositories": len(selected), "candidate_tasks": len(node_rows), "overlap_nodes": len(node_rows), "overlap_edges": len(edges), "excluded_repositories": [{"repository_id": "tobymao/sqlglot", "reason": "COMMIT_NOT_FOUND"}, {"repository_id": "vi3k6i5/flashtext", "reason": "COMMIT_NOT_FOUND"}], "stratification": "rank-based exact tertiles on source_file_count_at_base_commit; largest remainder allocation", "selection_seed": seed, "overlap_definition": "target_files intersection non-empty", "overlap_thresholds": {"status": "UNSPECIFIED", "source": "No numeric LOW/MEDIUM/HIGH cutoffs found in Proposal/PLAN.md or local benchmark configuration"}, "protocol_ambiguities": ["numeric overlap thresholds are unspecified", "repository-per-condition assignment rule is unspecified"], "final_task_pool_frozen": False, "output_checksums": checksums}
    write_json(out / "benchmark_sampling_design_audit.json", audit)
    return audit


if __name__ == "__main__":
    print(json.dumps(run(Path(__file__).resolve().parents[4]), indent=2))
