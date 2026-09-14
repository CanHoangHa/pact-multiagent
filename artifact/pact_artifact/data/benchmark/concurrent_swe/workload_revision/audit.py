"""Pinned source discovery, exhaustive local witness audit and mismatch gate."""
from __future__ import annotations
import itertools
import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
import pyarrow.parquet as pq
from . import SCHEMA
from .core import (NS, TIERS, assignment_key, digest, read_json, read_rows, sha256,
                   validate_episode, write_json, write_rows, reuse_audit)


class Context:
    def __init__(self, config_path):
        self.config_path = Path(config_path).resolve()
        self.config = read_json(self.config_path)
        self.root = Path(__file__).resolve().parents[5]
        self.source = self.root / self.config["source_design_root"] / self.config["source_design_id"]
        self.resolved = read_json(self.source / "design_config.resolved.json")
        self.inputs = {k: self.locate(v) for k, v in self.resolved["inputs"].items()}
        self.design_id = digest({"schema": SCHEMA, "config": self.config,
                                 "source_fingerprints": self.resolved["fingerprints_local"]})
        output = (self.root / self.config["output_root"] / self.design_id).resolve()
        expected_parent = (self.root / "interaction_graph_v1/workload_revision_v1").resolve()
        if output.parent != expected_parent or output == self.source.resolve():
            raise ValueError("outputs must occupy a new workload_revision_v1 design directory")
        self.out = output
        self.bases = {}
        self.nodes = {}
        self.repos = {}
        self.pool = []
        self.original = []
        self.runs = []
        self.slots = []

    def locate(self, value):
        path = Path(value)
        if path.is_file():
            return path.resolve()
        # Relocation uses the recorded artifact-root suffix, never HEAD.
        normalized = str(value).replace("\\", "/")
        if "/artifact/" in normalized:
            path = self.root / normalized.split("/artifact/", 1)[1]
            if path.is_file():
                return path.resolve()
        raise FileNotFoundError(value)

    def load_population(self):
        selected = read_rows(self.inputs["selected"], ["repository_id", "base_commit_full", "repository_size_stratum"])
        self.repos = {r["repository_id"]: r for r in selected}
        if len(selected) != 64 or len(self.repos) != 64:
            raise ValueError("Frozen-64 identity cardinality violation")
        self.bases = {k: r["base_commit_full"] for k, r in self.repos.items()}
        nodes = read_rows(self.inputs["h_nodes"], ["instance_id", "repository_id", "base_commit_full", "target_files"])
        self.nodes = {r["instance_id"]: r for r in nodes}
        if len(nodes) != len(self.nodes):
            raise ValueError("duplicate H node task ID")
        for r in nodes:
            if self.bases.get(r["repository_id"]) != r["base_commit_full"]:
                raise ValueError("H node base differs from freeze")
        for repo, record in self.repos.items():
            record["candidate_task_count"] = sum(n["repository_id"] == repo for n in nodes)

    def hydrate(self):
        self.load_population()
        summary = read_json(self.out / "reports/audit_summary.json")
        if summary["status"] != "PASS":
            raise ValueError("BLOCKED: current source audit mismatch gate")
        identities = read_json(self.out / "inputs/input_inventory.json")
        changed = [r["path"] for r in identities if sha256(r["path"]) != r["sha256"]]
        if changed:
            raise ValueError(f"BLOCKED: input changed after audit: {changed[:3]}")
        self.pool = read_rows(self.out / "data/all_validated_witnesses.parquet")
        self.original = read_rows(self.out / "data/current_episode_metrics.parquet")
        self.runs = read_rows(self.out / "data/current_scenarios.parquet")
        self.slots = list({r["workload_slot_id"]: r for r in self.runs}.values())


def discover(ctx):
    """Inventory all source witnesses under existing overlap phases, including checkpoints."""
    protected = set(ctx.inputs.values()) | set(ctx.source.rglob("*"))
    protected = {p for p in protected if p.is_file()}
    witness_paths = []
    for directory in sorted((ctx.root / "interaction_graph_v1").glob("overlap_*")):
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            protected.add(path.resolve())
            if path.suffix == ".parquet" and set(pq.read_schema(path).names) & {"task_ids", "task_ids_json", "episode_task_ids"}:
                witness_paths.append(path.resolve())
            elif path.suffix == ".json" and "checkpoints" in path.parts:
                witness_paths.append(path.resolve())
    protected.add(ctx.source.parent / "CURRENT")
    return sorted(protected), witness_paths


def normalized_source(row, ctx, reference, inherited_base=None, requested_tier=False):
    row = dict(row)
    if requested_tier:
        row.pop("tier", None)  # raw search candidate tier is the requested target
    if "task_ids" not in row and "episode_task_ids" in row:
        row["task_ids"] = row["episode_task_ids"]
    if "base_commit_full" not in row:
        row["base_commit_full"] = inherited_base or ctx.bases.get(row.get("repository_id"))
        base_resolution = "pinned_freeze_join_and_all_task_memberships_checked"
    else:
        base_resolution = "explicit_source_full_commit"
    for source, destination in (("achieved_delta", "delta"), ("achieved_rho", "rho"), ("induced_edge_count", "q")):
        if source in row:
            row[destination] = row[source]
    if row.get("metric") in {"delta", "rho"} and "achieved_value" in row:
        row[row["metric"]] = row["achieved_value"]
    result = validate_episode(row, ctx.nodes, ctx.bases)
    result.update(stratum=ctx.repos[result["repository_id"]]["repository_size_stratum"],
                  source_refs=[reference], base_resolution=base_resolution,
                  source_weight=int(row.get("old_source_count", 0)) + int(row.get("new_source_count", 0)) or 1,
                  origin=str(row.get("witness_origin", row.get("phase", "legacy"))),
                  construction_seed=str(row.get("construction_seed", row.get("construction_seeds", "SOURCE_NOT_RECORDED"))))
    return result


def run_audit(ctx):
    ctx.load_population()
    protected, witness_paths = discover(ctx)
    inventory = [{"path": str(p), "sha256": sha256(p), "bytes": p.stat().st_size} for p in protected]
    hashes = {r["path"]: r["sha256"] for r in inventory}
    write_json(ctx.out / "inputs/input_inventory.json", inventory)
    write_json(ctx.out / "inputs/config.resolved.json", ctx.config)
    write_rows(ctx.out / "inputs/frozen_repositories.csv", list(ctx.repos.values()))
    mismatches, anomalies = [], []
    for name, path in ctx.inputs.items():
        expected = ctx.resolved["fingerprints_local"][name]
        if hashes[str(path)] != expected:
            mismatches.append({"kind": "INPUT_HASH", "input": name, "expected": expected, "actual": hashes[str(path)]})
    population_hash = __import__("hashlib").sha256(("\n".join(sorted(ctx.bases)) + "\n").encode()).hexdigest()
    if population_hash != ctx.resolved["frozen_population_identity"]:
        mismatches.append({"kind": "FREEZE_POPULATION_HASH", "actual": population_hash})
    pre = read_rows(ctx.inputs["pre_task_selected"], ["repository_id", "base_commit_full", "repository_size_stratum"])
    if {(r["repository_id"], r["base_commit_full"], r["repository_size_stratum"]) for r in pre} != {(r, b, ctx.repos[r]["repository_size_stratum"]) for r, b in ctx.bases.items()}:
        mismatches.append({"kind": "PRE_TASK_FREEZE_DIFFERS"})
    curated = read_rows(ctx.inputs["curated"], ["instance_id", "repository_id", "base_commit_short", "target_files", "eligible", "source_version"])
    eligible = {r["instance_id"]: r for r in curated if r["eligible"] and r["repository_id"] in ctx.bases}
    if set(eligible) != set(ctx.nodes):
        mismatches.append({"kind": "CURATED_MEMBERSHIP", "difference": len(set(eligible) ^ set(ctx.nodes))})
    for task, node in ctx.nodes.items():
        c = eligible.get(task)
        if c is None or not node["base_commit_full"].startswith(c["base_commit_short"]) or node["repository_id"] != c["repository_id"] or set(node["target_files"]) != set(c["target_files"]):
            mismatches.append({"kind": "TASK_METADATA", "task_id": task})
    size = {r["repository_id"]: r for r in read_rows(ctx.inputs["size_evidence"], ["repository_id", "base_commit_full", "resolution_status", "source_file_count"])}
    for repo, base in ctx.bases.items():
        if size[repo]["base_commit_full"] != base or size[repo]["resolution_status"] != "COMPLETE":
            mismatches.append({"kind": "BASE_EVIDENCE", "repository_id": repo})
        ctx.repos[repo]["source_file_count"] = size[repo]["source_file_count"]
    # Reconstruct all H edges from file postings, and compare the entire simple graph.
    postings, expected_edges = defaultdict(list), set()
    for task, node in ctx.nodes.items():
        for f in set(node["target_files"]):
            postings[(node["repository_id"], f)].append(task)
    for (repo, _), ids in postings.items():
        expected_edges.update((repo, a, b) for a, b in itertools.combinations(sorted(ids), 2))
    actual_edges, edge_duplicates = set(), 0
    for edge in read_rows(ctx.inputs["h_edges"], ["repository_id", "task_i", "task_j"]):
        a, b = sorted((edge["task_i"], edge["task_j"]))
        key = (edge["repository_id"], a, b)
        edge_duplicates += key in actual_edges
        actual_edges.add(key)
    edge_diff = len(expected_edges ^ actual_edges)
    if edge_diff or edge_duplicates:
        mismatches.append({"kind": "H_EDGES", "symmetric_difference": edge_diff, "duplicates": edge_duplicates})
    edge_count = len(actual_edges)
    del expected_edges, actual_edges
    canonical, raw_canonical = {}, read_rows(ctx.inputs["witnesses"])
    for i, row in enumerate(raw_canonical):
        if row["repository_id"] not in ctx.bases:
            continue
        try:
            result = normalized_source(row, ctx, f"{ctx.inputs['witnesses']}#row={i}")
            if result["episode_id"] in canonical:
                mismatches.append({"kind": "DUPLICATE_CANONICAL_WITNESS", "row": i})
            canonical[result["episode_id"]] = result
        except ValueError as exc:
            mismatches.append({"kind": "INVALID_CANONICAL_WITNESS", "row": i, "reason": str(exc)})
    expanded = {k: dict(v, source_refs=list(v["source_refs"])) for k, v in canonical.items()}
    source_ledger = []
    for path in witness_paths:
        if path == ctx.inputs["witnesses"]:
            source_ledger.append({"path": str(path), "role": "canonical_derived", "source_rows": len(raw_canonical), "frozen_rows": len(canonical), "new_episode_count": len(canonical), "invalid_rows": 0})
            continue
        if path.suffix == ".parquet":
            source_rows, base, requested = read_rows(path), None, False
        else:
            try:
                payload = read_json(path)
            except (ValueError, OSError) as exc:
                anomalies.append({"path": str(path), "reason": "malformed checkpoint: " + str(exc)})
                continue
            source_rows = payload.get("candidates", [payload])
            base, requested = payload.get("base_commit_full"), "candidates" in payload
        added = invalid = frozen = empty = duplicates = 0
        for index, row in enumerate(source_rows):
            if row.get("repository_id") not in ctx.bases:
                continue
            frozen += 1
            if not set(row) & {"task_ids", "task_ids_json", "episode_task_ids"}:
                empty += 1
                continue
            try:
                result = normalized_source(row, ctx, f"{path}#row={index}", base, requested)
                key = result["episode_id"]
                if key in expanded:
                    duplicates += 1
                    expanded[key]["source_refs"].extend(result["source_refs"])
                else:
                    added += 1
                    expanded[key] = result
            except (ValueError, TypeError, KeyError) as exc:
                invalid += 1
                anomalies.append({"path": str(path), "row": index, "reason": str(exc), "status": "QUARANTINED"})
        source_ledger.append({"path": str(path), "role": "raw_checkpoint" if path.suffix == ".json" else "historical_derived", "source_rows": len(source_rows), "frozen_rows": frozen, "new_episode_count": added, "duplicate_storage_rows": duplicates, "invalid_rows": invalid, "empty_rows": empty})
    original_ids = {}
    for row in read_rows(ctx.source / "episode_manifest.parquet"):
        try:
            result = validate_episode(row, ctx.nodes, ctx.bases)
            if result["episode_id"] not in canonical:
                raise ValueError("manifest episode missing canonical witness provenance")
            result = dict(canonical[result["episode_id"]], source_episode_id=row["episode_id"])
            ctx.original.append(result)
            original_ids[row["episode_id"]] = result
        except ValueError as exc:
            mismatches.append({"kind": "INVALID_CURRENT_MANIFEST", "episode": row["episode_id"], "reason": str(exc)})
    assignments = read_rows(ctx.source / "repo_assignments.parquet")
    if Counter(map(assignment_key, ctx.original)) != Counter(map(assignment_key, assignments)):
        mismatches.append({"kind": "ASSIGNMENT_MISMATCH"})
    for run in read_rows(ctx.source / "run_manifest.parquet"):
        episode = original_ids.get(run["episode_id"])
        if episode is None or assignment_key(run) != assignment_key(episode):
            mismatches.append({"kind": "SCENARIO_ASSIGNMENT", "scenario": run["scenario_id"]})
            continue
        ctx.runs.append({**run, "source_episode_id": run["episode_id"], "episode_id": episode["episode_id"]})
    slot_groups = defaultdict(list)
    for run in ctx.runs:
        slot_groups[run["workload_slot_id"]].append(run)
    for slot, rows in slot_groups.items():
        if len({(r["episode_id"], r["execution_seed"], r["seed_slot"]) for r in rows}) != 1 or sorted(r["ci_capacity_factor"] for r in rows) != sorted(ctx.resolved["ci_capacity_factors"]):
            mismatches.append({"kind": "SLOT_FACTOR_MISMATCH", "slot": slot})
    ctx.slots = [r[0] for r in slot_groups.values()]
    if len({r["scenario_id"] for r in ctx.runs}) != len(ctx.runs):
        mismatches.append({"kind": "DUPLICATE_SCENARIO"})
    for e in ctx.original:
        slots = [s for s in ctx.slots if s["episode_id"] == e["episode_id"]]
        if len(slots) != ctx.resolved["seed_slots"] or len({s["seed_slot"] for s in slots}) != ctx.resolved["seed_slots"]:
            mismatches.append({"kind": "SEED_SLOT_COUNT", "episode": e["episode_id"]})
    tasks = {t for e in ctx.original for t in e["task_ids"]}
    pool_tasks = {r["task_id"] for r in read_rows(ctx.source / "task_pool_candidate.parquet", ["task_id"])}
    if tasks != pool_tasks:
        mismatches.append({"kind": "TASK_POOL_MEMBERSHIP"})
    support = support_rows(list(canonical.values()), ctx)
    source_support = {(r["N"], r["tier"], r["repository_id"]): r["witness_count"] for r in read_rows(ctx.source / "repo_cell_support.parquet")}
    recomputed = Counter((e["N"], e["tier"], e["repository_id"]) for e in canonical.values())
    if any(recomputed[k] != v for k, v in source_support.items()):
        mismatches.append({"kind": "REPO_CELL_SUPPORT"})
    reported = {(32, "LOW"): 19, (64, "LOW"): 11, (64, "MEDIUM"): 18}
    for row in support:
        if (row["N"], row["tier"]) in reported and row["repositories"] != reported[(row["N"], row["tier"])]:
            mismatches.append({"kind": "REPORTED_SUPPORT", **row})
    if (len(ctx.original), len(ctx.slots), len(ctx.runs), len(tasks)) != (288, 1728, 5184, 3090):
        mismatches.append({"kind": "REPORTED_COUNTS", "actual": [len(ctx.original), len(ctx.slots), len(ctx.runs), len(tasks)]})
    provenance = read_json(ctx.source / "provenance_manifest.json")
    for name, expected in provenance["output_hashes"].items():
        path = ctx.source / name
        if not path.is_file() or sha256(path) != expected:
            anomalies.append({"path": str(path), "reason": "historical output fingerprint mismatch or missing; recomputed source checks take precedence", "status": "HISTORICAL_PROVENANCE_MISMATCH"})
    ctx.pool = sorted(expanded.values(), key=lambda r: r["episode_id"])
    write_rows(ctx.out / "data/current_episode_metrics.parquet", ctx.original)
    write_rows(ctx.out / "data/current_scenarios.parquet", ctx.runs)
    write_rows(ctx.out / "data/canonical_witness_metrics.parquet", list(canonical.values()))
    write_rows(ctx.out / "data/all_validated_witnesses.parquet", ctx.pool)
    write_rows(ctx.out / "data/support_absolute_current.csv", support)
    write_rows(ctx.out / "data/support_absolute_all_existing.csv", support_rows(ctx.pool, ctx))
    repo_cells = []
    for repo, n, tier in itertools.product(sorted(ctx.repos), NS, TIERS):
        key = (n, tier, repo)
        expanded_count = sum(e["repository_id"] == repo and e["N"] == n and e["tier"] == tier for e in ctx.pool)
        repo_cells.append({"repository_id": repo, "base_commit_full": ctx.bases[repo], "N": n, "tier": tier,
                           "stratum": ctx.repos[repo]["repository_size_stratum"],
                           "canonical_unique_episodes": recomputed[key], "all_existing_unique_episodes": expanded_count,
                           "empty_group": expanded_count == 0,
                           "task_count": ctx.repos[repo]["candidate_task_count"],
                           "task_capacity_status": "ENOUGH_TASKS" if ctx.repos[repo]["candidate_task_count"] >= n else "FEWER_THAN_N",
                           "empty_group_is_not_infeasibility": True})
    write_rows(ctx.out / "data/repo_N_tier_groups.csv", repo_cells)
    write_rows(ctx.out / "data/empty_repo_N_tier_groups.csv", [r for r in repo_cells if r["empty_group"]])
    write_rows(ctx.out / "data/source_witness_ledger.csv", source_ledger)
    write_json(ctx.out / "reports/witness_anomalies.json", anomalies)
    reuse, task_rows, pairs = reuse_audit(ctx.original, ctx.slots)
    write_json(ctx.out / "reports/current_reuse.json", reuse)
    write_rows(ctx.out / "data/current_task_reuse.csv", task_rows)
    write_rows(ctx.out / "data/current_pairwise_jaccard.parquet", pairs)
    summary = {"schema": SCHEMA, "design_id": ctx.design_id, "source_design_id": ctx.config["source_design_id"], "status": "PASS" if not mismatches else "BLOCKED",
               "frozen_repositories": 64, "population_hash": population_hash, "freeze_file_hash": hashes[str(ctx.inputs["selected"])], "H_nodes": len(ctx.nodes), "H_edges": edge_count, "H_edge_symmetric_difference": edge_diff,
               "canonical_frozen_witness_rows": len(canonical), "canonical_unique_episodes": len(canonical), "canonical_weighted_source_witness_count": sum(e["source_weight"] for e in canonical.values()),
               "all_existing_unique_episodes": len(expanded), "all_existing_storage_rows_frozen": sum(r["frozen_rows"] for r in source_ledger), "storage_rows_are_not_independent_witness_attempts": True,
               "additional_existing_unique_episodes": len(expanded) - len(canonical), "assignments": len(assignments), "unique_episodes": len(ctx.original), "workload_slots": len(ctx.slots), "scenario_rows": len(ctx.runs), "unique_tasks": len(tasks),
               "support_absolute_current": support, "mismatch_count": len(mismatches), "historical_anomaly_count": len(anomalies), "invalid_canonical_witnesses": sum(r["kind"] == "INVALID_CANONICAL_WITNESS" for r in mismatches),
               "execution_A_status": "NOT_SPECIFIED_IN_MANIFEST", "execution_N_definition": "number of tasks in episode", "harness_status": sorted({r["harness_status"] for r in ctx.runs}), "outcomes": {k: "NOT_RUN" for k in ["textual_conflict", "build_failure", "test_failure", "semantic_conflict"]},
               "missing_historical_source_package": "src/data/benchmark/concurrent_swe/benchmark_design contains no .py files", "source_artifacts_modified": False}
    write_json(ctx.out / "reports/mismatch_report.json", {"blocking": mismatches, "historical_quarantined": anomalies, "optimization_gate": summary["status"], "policy": "No optimization of invalid current episodes; archived invalid witnesses quarantined individually; no source repair."})
    write_json(ctx.out / "reports/audit_summary.json", summary)
    return summary


def support_rows(episodes, ctx, label="tier"):
    result = []
    for n, tier in itertools.product(NS, TIERS):
        ee = [e for e in episodes if e["N"] == n and e[label] == tier]
        repos = {e["repository_id"] for e in ee}
        selected = [e for e in ctx.original if e["N"] == n and e["tier"] == tier]
        result.append({"N": n, "tier": tier, "repositories": len(repos), "target": 20, "shortfall": max(0, 20 - len(repos)), "unique_episodes": len(ee), "weighted_source_count": sum(e.get("source_weight", 1) for e in ee), "selected_repositories_current_absolute": len({e["repository_id"] for e in selected}),
                       "current_absolute_assignments": len(selected),
                       "current_absolute_workload_slots": sum(r["N"] == n and r["tier"] == tier for r in ctx.slots),
                       "current_absolute_scenario_rows": sum(r["N"] == n and r["tier"] == tier for r in ctx.runs),
                       **{f"repos_{s}": sum(ctx.repos[r]["repository_size_stratum"] == s for r in repos) for s in ("SMALL", "MEDIUM", "LARGE")}, "repository_ids": sorted(repos)})
    return result
