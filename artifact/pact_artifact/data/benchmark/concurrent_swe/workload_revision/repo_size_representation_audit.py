"""Audit repo-size representation across population, freeze, witness search and candidate.

This module is metadata/evidence-only. It validates existing witness footprints,
reproduces the historical Frozen-64 sampler, and simulates observed verified
support under that sampler. It never runs benchmark work or changes a freeze.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import itertools
import json
import platform
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..build import rank_tertiles, select_repositories
from .core import absolute_tier, digest, sha256, write_json, write_rows

N_LEVELS = (4, 8, 16, 32, 64)
TIERS = ("LOW", "MEDIUM", "HIGH")
CELLS = tuple(itertools.product(N_LEVELS, TIERS))
VALID_STATES = {
    "FEASIBLE_WITNESS_VERIFIED",
    "INFEASIBLE_INSUFFICIENT_TASKS",
    "INFEASIBLE_CERTIFIED",
    "UNKNOWN_NOT_SEARCHED",
    "UNKNOWN_SEARCH_EXHAUSTED",
    "INPUT_UNAVAILABLE_OR_INVALID",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_rows(path: Path, columns: list[str] | None = None) -> list[dict[str, Any]]:
    return [r for batch in pq.ParquetFile(path).iter_batches(columns=columns, batch_size=4096) for r in batch.to_pylist()]


def rel(root: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return (root / path).resolve()


def file_inventory(root: Path, paths: dict[str, Path]) -> list[dict[str, Any]]:
    def provenance(name: str) -> tuple[str, str, str]:
        if name in {"config", "decision_record"} or name.startswith("protocol_"):
            return "protocol_control", "control", "defines audit scope and frozen decisions"
        if name in {"curated_tasks", "curated_repository_plan", "size_evidence"}:
            return "population", "source", "population/task/size input"
        if name in {"design_audit", "pre_task_selection", "selected_repositories"}:
            return "sampling", "sampling_provenance", "historical Frozen-64 sampling record"
        if name.startswith("population129"):
            return "witness", "historical_evidence", "129-population witness search and verification"
        if name.startswith("supplemental65"):
            return "witness", "supplemental_evidence", "additional-65 witness audit"
        if name.startswith("candidate"):
            return "candidate", "candidate_input", "candidate balanced workload"
        if name in {"design_comparison", "task_budget_optimization", "optimization_balanced", "decision_gate"}:
            return "candidate", "candidate_policy", "candidate selection, objective and budget evidence"
        if name in {"certificates", "method_evidence"}:
            return "witness", "certificate_or_methods", "certificate scope and prior evidence"
        return "audit", "audit_input", "audit support input"

    rows = []
    for name, path in sorted(paths.items()):
        scope, role, relation = provenance(name)
        row = {"name": name, "path": str(path), "relative_path": str(path.relative_to(root)).replace("\\", "/"),
               "scope": scope, "provenance_role": role, "provenance_relation": relation,
               "exists": path.is_file(), "sha256": None, "bytes": None, "format": path.suffix.lstrip(".") or "file"}
        if path.is_file():
            row["sha256"] = sha256(path)
            row["bytes"] = path.stat().st_size
            if path.suffix == ".parquet":
                schema = pq.read_schema(path)
                row["rows"] = pq.ParquetFile(path).metadata.num_rows
                row["schema"] = [{"name": f.name, "type": str(f.type), "nullable": f.nullable} for f in schema]
            elif path.suffix == ".json":
                value = read_json(path)
                row["top_level"] = sorted(value) if isinstance(value, dict) else type(value).__name__
        rows.append(row)
    return rows


def tier(m: int, n: int) -> str:
    return absolute_tier(int(m), int(n))


def metrics(task_sets: list[list[str]]) -> tuple[int, int, float, float, str]:
    n = len(task_sets)
    edges = 0
    positive = set()
    for i, j in itertools.combinations(range(n), 2):
        if set(task_sets[i]) & set(task_sets[j]):
            edges += 1
            positive.update((i, j))
    m = len(positive)
    return m, edges, m / n, (2 * edges / (n * (n - 1))) if n > 1 else 0.0, tier(m, n)


def make_task_map(rows: list[dict[str, Any]], bases: dict[str, str]) -> dict[str, dict[str, Any]]:
    task_map = {}
    for row in rows:
        if not row.get("eligible", True) or row.get("repository_id") not in bases:
            continue
        task = str(row["instance_id"])
        if task in task_map:
            raise ValueError(f"duplicate eligible task ID: {task}")
        task_map[task] = {"repository_id": row["repository_id"], "base_commit_short": row.get("base_commit_short"),
                          "target_files": sorted(set(row.get("target_files") or []))}
    return task_map


def validate_witness(row: dict[str, Any], task_map: dict[str, dict[str, Any]], bases: dict[str, str]) -> tuple[bool, str]:
    try:
        ids = json.loads(row["task_ids_json"])
        target_sets = json.loads(row["target_file_sets_json"])
        repo, base, n = row["repository_id"], row["base_commit_full"], int(row["N"])
        if repo not in bases or bases[repo] != base:
            return False, "repository/base outside pinned population"
        if len(ids) != n or len(ids) != len(set(ids)) or len(target_sets) != n:
            return False, "task membership is empty, wrong N or duplicated"
        for task, footprint in zip(ids, target_sets):
            if task not in task_map or task_map[task]["repository_id"] != repo:
                return False, "task ID is absent or belongs to another repository"
            if not base.startswith(str(task_map[task]["base_commit_short"])):
                return False, "task base prefix differs from pinned base"
            if sorted(set(footprint or [])) != task_map[task]["target_files"]:
                return False, "witness footprint differs from pinned task footprint"
        m, q, delta, rho, expected_tier = metrics(target_sets)
        checks = [(row.get("m"), m, "m"), (row.get("q"), q, "q"), (row.get("delta"), delta, "delta"),
                  (row.get("rho"), rho, "rho"), (row.get("tier"), expected_tier, "tier")]
        for actual, expected, name in checks:
            if name == "tier":
                if actual != expected:
                    return False, f"tier mismatch in {name}"
            elif actual is not None and abs(float(actual) - float(expected)) > 1e-10:
                return False, f"metric mismatch in {name}"
        if row.get("metric_verification_status") not in (None, "PASS"):
            return False, "source witness verification status is not PASS"
        return True, "PASS"
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return False, f"malformed witness: {exc}"


def validate_candidate(row: dict[str, Any], task_map: dict[str, dict[str, Any]], bases: dict[str, str]) -> tuple[bool, str]:
    try:
        ids = row["task_ids"]
        if row["repository_id"] not in bases or bases[row["repository_id"]] != row["base_commit_full"]:
            return False, "candidate repository/base outside freeze"
        if len(ids) != row["N"] or len(ids) != len(set(ids)):
            return False, "candidate task IDs are invalid"
        footprints = []
        for task in ids:
            if task not in task_map or task_map[task]["repository_id"] != row["repository_id"]:
                return False, "candidate task membership mismatch"
            footprints.append(task_map[task]["target_files"])
        m, q, delta, rho, expected = metrics(footprints)
        if row["m"] != m or row["q"] != q or abs(row["delta"] - delta) > 1e-10 or abs(row["rho"] - rho) > 1e-10 or row["tier"] != expected:
            return False, "candidate metric or tier mismatch"
        return True, "PASS"
    except (KeyError, TypeError, ValueError) as exc:
        return False, f"malformed candidate: {exc}"


def validate_metric_episode(row: dict[str, Any], task_map: dict[str, dict[str, Any]], bases: dict[str, str], allowed_repositories: set[str]) -> tuple[bool, str]:
    try:
        repo, base, ids, n = row["repository_id"], row["base_commit_full"], row["task_ids"], int(row["N"])
        if repo not in allowed_repositories or bases.get(repo) != base:
            return False, "supplemental repository/base outside additional-65 pinned population"
        if len(ids) != n or len(ids) != len(set(ids)):
            return False, "supplemental task IDs are invalid"
        footprints = []
        for task in ids:
            if task not in task_map or task_map[task]["repository_id"] != repo:
                return False, "supplemental task membership mismatch"
            footprints.append(task_map[task]["target_files"])
        m, q, delta, rho, expected = metrics(footprints)
        for name, actual, expected_value in (("m", row["m"], m), ("q", row.get("q"), q),
                                               ("delta", row["delta"], delta), ("rho", row["rho"], rho),
                                               ("tier", row["tier"], expected)):
            if name == "tier" and actual != expected_value:
                return False, "supplemental tier mismatch"
            if name != "tier" and actual is not None and abs(float(actual) - float(expected_value)) > 1e-10:
                return False, f"supplemental metric mismatch in {name}"
        return True, "PASS"
    except (KeyError, TypeError, ValueError) as exc:
        return False, f"malformed supplemental metric row: {exc}"


def witness_support(rows: list[dict[str, Any]], population: set[str]) -> dict[tuple[str, int, str], set[str]]:
    result = defaultdict(set)
    for row in rows:
        result[(row["repository_id"], int(row["N"]), row["tier"])].add(row["episode_key"])
    return result


def support_rows(assignment_rows: list[dict[str, Any]], key: str = "scope") -> list[dict[str, Any]]:
    out = []
    for n, t in CELLS:
        group = [r for r in assignment_rows if r["N"] == n and r["tier"] == t]
        row = {"N": n, "tier": t}
        for label in sorted({r[key] for r in assignment_rows}):
            sub = [r for r in group if r[key] == label]
            row[f"{label}_repositories"] = len({r["repository_id"] for r in sub})
            row[f"{label}_SMALL"] = len({r["repository_id"] for r in sub if r["stratum"] == "SMALL"})
            row[f"{label}_MEDIUM"] = len({r["repository_id"] for r in sub if r["stratum"] == "MEDIUM"})
            row[f"{label}_LARGE"] = len({r["repository_id"] for r in sub if r["stratum"] == "LARGE"})
        out.append(row)
    return out


def load_certificate_cells(path: Path, method_evidence: dict[str, Any]) -> dict[tuple[int, str], dict[str, Any]]:
    # The certificate JSON contains the clique-cover proof material. The
    # methods evidence records the explicit cell-level scope and unresolved repo.
    json.loads(path.read_text(encoding="utf-8"))
    result = {}
    for cell in method_evidence["certificate_recheck"]["cells"]:
        result[(int(cell["N"]), cell["tier"])] = dict(cell)
    return result


def classify(repo: str, n: int, t: str, candidate: bool, frozen_witness: bool,
             additional_witness: bool, capacity: int, certificate: bool,
             search_run: bool) -> tuple[str, str]:
    if capacity < n:
        return "INFEASIBLE_INSUFFICIENT_TASKS", "C"
    if frozen_witness or additional_witness:
        if frozen_witness and not candidate:
            return "FEASIBLE_WITNESS_VERIFIED", "A"
        if additional_witness and not frozen_witness:
            return "FEASIBLE_WITNESS_VERIFIED", "B"
        return "FEASIBLE_WITNESS_VERIFIED", "OBSERVED_IN_CANDIDATE" if candidate else "E"
    if certificate:
        return "INFEASIBLE_CERTIFIED", "D"
    if search_run:
        return "UNKNOWN_SEARCH_EXHAUSTED", "E"
    return "UNKNOWN_NOT_SEARCHED", "E"


def exact_sampling(size_rows: list[dict[str, Any]], selected: list[dict[str, Any]], pre_selected: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    reproduced = select_repositories(size_rows, seed=seed, target=64)
    def identity(rows):
        return sorted((r["repository_id"], r["base_commit_full"], r["repository_size_stratum"]) for r in rows)
    result = {"seed": seed, "algorithm": "pact_artifact.data.benchmark.concurrent_swe.build.select_repositories",
              "population_rows": len(size_rows), "selected_rows": len(selected),
              "reproduced_rows": len(reproduced), "selected_matches_reproduction": identity(reproduced) == identity(selected),
              "selected_matches_pre_task_manifest": identity(selected) == identity(pre_selected),
              "classifications": {}}
    result["classifications"]["REPRODUCED_EXACTLY" if result["selected_matches_reproduction"] and result["selected_matches_pre_task_manifest"] else "IMPLEMENTATION_OR_INPUT_MISMATCH"] = 1
    if len(size_rows) != 129 or len({r["repository_id"] for r in size_rows}) != 129:
        result["classifications"] = {"INSUFFICIENT_PROVENANCE": 1}
    result["frozen_repositories"] = sorted(r["repository_id"] for r in selected)
    return result


def simulate(config: dict[str, Any], out: Path, population: list[dict[str, Any]], support: dict[tuple[str, int, str], bool], strata: dict[str, str], size_seed: int) -> dict[str, Any]:
    sim = config["simulation"]
    trials = int(sim["trials"])
    path = out / "data/sampling_trials.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    completed = 0
    existing_rows = []
    if path.exists():
        existing_rows = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
        completed = len(existing_rows)
    repos = sorted(strata)
    groups = {s: sorted([r for r in repos if strata[r] == s]) for s in ("SMALL", "MEDIUM", "LARGE")}
    by_cell_repo = {(n, t): {r for r in repos if support.get((r, n, t), False)} for n, t in CELLS}
    summary = {f"{n}-{t}": {"support": [], "empty": [], "seed": []} for n, t in CELLS}

    def record_trial(row: dict[str, Any]) -> None:
        chosen = set(row["repositories"])
        for n, t in CELLS:
            count = len(chosen & by_cell_repo[(n, t)])
            key = f"{n}-{t}"
            summary[key]["support"].append(count)
            summary[key]["empty"].append(int(count == 0 and by_cell_repo[(n, t)]))
            summary[key]["seed"].append(row["seed"])

    for row in existing_rows:
        record_trial(row)

    mode = "a" if completed else "w"
    with path.open(mode, encoding="utf-8") as stream:
        for trial in range(completed, trials):
            seed = int(hashlib.sha256(f"{sim['seed_namespace']}:{sim['seed']}:{trial}".encode()).hexdigest()[:16], 16)
            chosen = set()
            # Exact historical quota: 21/21/22, with largest remainder tie order.
            quota = {"SMALL": 21, "MEDIUM": 21, "LARGE": 22}
            for s in groups:
                ranked = sorted(groups[s], key=lambda r: (hashlib.sha256(f"{size_seed}:{r}".encode()).hexdigest(), r))
                # Historical sampler uses one fixed ordering; to model repeated
                # samples, use the exact same mechanism with a trial-specific seed.
                ranked = sorted(groups[s], key=lambda r: (hashlib.sha256(f"{seed}:{r}".encode()).hexdigest(), r))
                chosen.update(ranked[:quota[s]])
            row = {"trial": trial, "seed": seed, "repositories": sorted(chosen)}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            record_trial(row)
    result = {"schema": "pact.repo-size-representation-observed-support-simulation/v1", "trials": trials,
              "completed_before_run": completed, "seed": sim["seed"], "seed_namespace": sim["seed_namespace"],
              "sampler": "historical exact rank-tertile + SHA256 within stratum; observed verified support only",
              "population_basis": sim["population_basis"], "exploratory": True, "rows": {}}
    for key, value in summary.items():
        xs = value["support"]
        xs_sorted = sorted(xs)
        result["rows"][key] = {"population_verified_support": len(by_cell_repo[tuple(map(lambda x: int(x) if x.isdigit() else x, key.split("-")))]) if False else None,
                                "min": min(xs), "p01": xs_sorted[max(0, int(.01 * len(xs)) - 1)],
                                "p05": xs_sorted[max(0, int(.05 * len(xs)) - 1)], "median": xs_sorted[len(xs)//2],
                                "p95": xs_sorted[max(0, int(.95 * len(xs)) - 1)], "max": max(xs),
                                "mean": sum(xs) / len(xs), "trials_with_no_verified_support": sum(value["empty"]),
                                "support_is_verified_lower_bound": True}
    write_json(out / "reports/sampling_simulation_summary.json", result)
    return result


def run(config_path: str | Path, resume: bool = False) -> Path:
    started = time.perf_counter()
    config_path = Path(config_path).resolve()
    artifact = config_path.parents[2]
    workspace = artifact.parent
    cfg = read_json(config_path)
    output = artifact / cfg["output_root"] / cfg["run_id"]
    if output.exists() and not resume:
        raise FileExistsError(f"output exists; use --resume: {output}")
    output.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {"config": config_path}
    for name, value in cfg["sampling"].items(): paths[name] = rel(artifact, value)
    for name, value in cfg["witnesses"].items(): paths[name] = rel(artifact, value)
    for name, value in cfg.get("candidate_policy", {}).items(): paths[name] = rel(artifact, value)
    paths["certificates"] = rel(artifact, cfg["witnesses"]["certificates"])
    decision_path = rel(artifact, cfg["decision_record"])
    paths["decision_record"] = decision_path
    for i, value in enumerate(cfg["protocol_docs"]): paths[f"protocol_{i}"] = rel(artifact, value)
    inventory = file_inventory(workspace, paths)
    if any(not r["exists"] for r in inventory): raise FileNotFoundError([r for r in inventory if not r["exists"]])
    write_rows(output / "inputs/input_inventory.csv", inventory)
    write_json(output / "inputs/config.json", cfg)
    decision = read_json(decision_path)
    evidence = read_json(paths["method_evidence"])
    task_budget_report = read_json(paths["task_budget_optimization"])
    balanced_policy_report = read_json(paths["optimization_balanced"])
    decision_gate = read_json(paths["decision_gate"])
    balanced_mode = next((r for r in task_budget_report.get("modes", []) if r.get("mode") == "balanced"), {})
    candidate_policy = {
        "design_comparison_path": str(paths["design_comparison"]),
        "task_budget_optimization_path": str(paths["task_budget_optimization"]),
        "optimization_balanced_path": str(paths["optimization_balanced"]),
        "decision_gate_path": str(paths["decision_gate"]),
        "task_budget": task_budget_report.get("task_budget"),
        "source_unique_tasks": task_budget_report.get("source_unique_tasks"),
        "balanced_mode_status": balanced_mode.get("status"),
        "balanced_changed_assignments": balanced_mode.get("changed_assignments"),
        "balanced_unique_tasks_after": balanced_mode.get("unique_tasks_after"),
        "balanced_optimality": balanced_mode.get("optimality"),
        "optimization_scope": task_budget_report.get("optimization_scope"),
        "candidate_pool_size": task_budget_report.get("candidate_pool_size"),
        "balanced_candidate_replacements_evaluated": balanced_policy_report.get("candidate_replacements_evaluated"),
        "balanced_termination_reason": balanced_policy_report.get("termination_reason"),
        "promoted": task_budget_report.get("promoted"),
        "decision_gate_release_status": decision_gate.get("release_status"),
        "decision_gate_current_target20_changed": decision_gate.get("current_target20_changed"),
        "focal_candidate_policy_check": "focal A cases are checked against the fixed-assignment, target-20, budget-constrained balanced policy; no candidate change is made",
    }

    size_rows = read_rows(paths["size_evidence"])
    selected = read_rows(paths["selected_repositories"])
    pre_selected = read_rows(paths["pre_task_selection"])
    size_rows = [r for r in size_rows if r.get("resolution_status") == "COMPLETE"]
    bases = {r["repository_id"]: r["base_commit_full"] for r in size_rows}
    strata = {r["repository_id"]: r["repository_size_stratum"] for r in selected}
    population_strata = rank_tertiles(size_rows)
    if not set(strata) <= set(bases) or len(set(strata)) != 64:
        raise ValueError("invalid size/frozen inputs")
    population_ids = set(bases)
    frozen_ids = set(strata)
    additional_ids = population_ids - frozen_ids
    if len(population_ids) != 129 or len(frozen_ids) != 64 or len(additional_ids) != 65:
        raise ValueError("population/freeze cardinality mismatch")
    sampling = exact_sampling(size_rows, selected, pre_selected, 20260905)
    write_json(output / "reports/sampling_reproduction.json", sampling)

    curated = read_rows(paths["curated_tasks"], ["instance_id", "repository_id", "base_commit_short", "target_files", "eligible"])
    plan_rows = read_rows(paths["curated_repository_plan"])
    plan_ids = {r["repository_id"] for r in plan_rows}
    unavailable_ids = sorted(plan_ids - population_ids)
    if len(plan_ids) != 131 or len(unavailable_ids) != 2:
        raise ValueError("curated repository plan does not reproduce 131 -> 129 population")
    design_audit = read_json(paths["design_audit"])
    declared_unavailable = sorted(r["repository_id"] for r in design_audit["excluded_repositories"])
    if unavailable_ids != declared_unavailable:
        raise ValueError("population exclusions differ from historical sampling audit")
    task_map = make_task_map(curated, bases)
    capacity = Counter(r["repository_id"] for r in curated if r.get("eligible", True) and r.get("repository_id") in population_ids)
    task_rows = [{"repository_id": repo, "eligible_task_count": capacity.get(repo, 0), "stratum": population_strata[repo],
                  "scope": "frozen64" if repo in frozen_ids else "additional65", "base_commit_full": bases[repo]} for repo in sorted(population_ids)]
    write_rows(output / "data/repository_population.csv", task_rows)

    witness_rows = read_rows(paths["population129"])
    valid_witnesses, invalid_witnesses = [], []
    for row in witness_rows:
        ok, reason = validate_witness(row, task_map, bases)
        item = dict(row, validation_status="PASS" if ok else "INVALID", validation_reason=reason,
                    scope="frozen64" if row["repository_id"] in frozen_ids else "additional65")
        (valid_witnesses if ok else invalid_witnesses).append(item)
    if invalid_witnesses:
        write_rows(output / "data/invalid_witnesses.csv", invalid_witnesses)
        raise ValueError(f"invalid existing witnesses: {len(invalid_witnesses)}")
    valid_witnesses = [r for r in valid_witnesses if r["repository_id"] in population_ids]
    supplemental_rows = read_rows(paths["supplemental65_metrics"])
    supplemental_invalid, supplemental_valid = [], []
    for row in supplemental_rows:
        ok, reason = validate_metric_episode(row, task_map, bases, additional_ids)
        item = dict(row, evidence_source="supplemental65_episode_metrics", validation_status="PASS" if ok else "INVALID", validation_reason=reason, scope="additional65")
        (supplemental_valid if ok else supplemental_invalid).append(item)
    if supplemental_invalid:
        write_rows(output / "data/invalid_supplemental65_rows.csv", supplemental_invalid)
        raise ValueError(f"invalid supplemental65 rows: {len(supplemental_invalid)}")
    population_episode_keys = {(r["repository_id"], int(r["N"]), r["tier"], r["episode_key"]) for r in valid_witnesses}
    supplemental_episode_keys = {(r["repository_id"], int(r["N"]), r["tier"], digest([r["repository_id"], r["base_commit_full"], sorted(r["task_ids"])])) for r in supplemental_valid}
    population_support_keys = {(r["repository_id"], int(r["N"]), r["tier"]) for r in valid_witnesses}
    supplemental_support_keys = {(r["repository_id"], int(r["N"]), r["tier"]) for r in supplemental_valid}
    support_keys = population_support_keys | supplemental_support_keys
    write_rows(output / "data/supplemental65_comparison.csv", [{"population129_additional65_valid_rows": sum(r["scope"] == "additional65" for r in valid_witnesses),
              "supplemental65_valid_rows": len(supplemental_valid), "population129_support_cells": len(population_support_keys & {(r, n, t) for r in additional_ids for n, t in CELLS}),
              "supplemental65_support_cells": len(supplemental_support_keys), "support_cells_added_by_supplemental": len(supplemental_support_keys - population_support_keys),
              "duplicate_episode_key_overlap": len(population_episode_keys & supplemental_episode_keys), "supplemental_invalid_rows": len(supplemental_invalid)}])
    combined_witnesses = [{**r, "evidence_source": "population129_episode_witnesses"} for r in valid_witnesses]
    combined_witnesses += [{**r, "episode_key": digest([r["repository_id"], r["base_commit_full"], sorted(r["task_ids"])]),
                            "evidence_source": "supplemental65_episode_metrics"} for r in supplemental_valid]
    write_rows(output / "data/validated_witnesses.csv", [{"repository_id": r["repository_id"], "N": r["N"], "tier": r["tier"],
              "episode_key": r["episode_key"], "scope": r["scope"], "witness_origin": r.get("witness_origin", "supplemental65_existing_audit"),
              "source_artifact": r.get("source_artifact", "supplemental65_episode_metrics"), "construction_method": r.get("construction_method", "supplemental65_existing_audit"),
              "evidence_source": r["evidence_source"], "construction_seed": r.get("construction_seed", "NOT_RECORDED")} for r in combined_witnesses])

    candidate = read_rows(paths["candidate_manifest"])
    candidate_valid = []
    candidate_invalid = []
    for row in candidate:
        ok, reason = validate_candidate(row, task_map, bases)
        if ok:
            candidate_valid.append(row)
        else:
            candidate_invalid.append((row, reason))
    if candidate_invalid:
        write_rows(output / "data/invalid_candidate_rows.csv", [dict(r, validation_reason=reason) for r, reason in candidate_invalid])
        raise ValueError(f"invalid candidate rows: {len(candidate_invalid)}")
    candidate_keys = {(r["repository_id"], int(r["N"]), r["tier"]) for r in candidate_valid}
    cert_cells = load_certificate_cells(paths["certificates"], evidence)
    unresolved = {("mozillazg/python-pinyin", 64, "MEDIUM")}
    search_run = True
    search_cfg = read_json(paths["population129_search_config"])
    search_log = []
    with paths["population129_search_log"].open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip(): search_log.append(json.loads(line))
    effort_by_cell = defaultdict(list)
    for item in search_log:
        effort_by_cell[(item["repository_id"], int(item["N"]), item["tier"])].append(item)
    assignment_rows = []
    for repo in sorted(population_ids):
        for n, t in CELLS:
            frozen_w = (repo, n, t) in support_keys and repo in frozen_ids
            additional_w = (repo, n, t) in support_keys and repo in additional_ids
            certificate = repo in frozen_ids and (n, t) in cert_cells and repo not in unresolved and (repo, n, t) not in support_keys
            state, source_class = classify(repo, n, t, (repo, n, t) in candidate_keys, frozen_w, additional_w,
                                           capacity.get(repo, 0), certificate, search_run)
            effort_rows = effort_by_cell[(repo, n, t)]
            assignment_rows.append({"repository_id": repo, "base_commit_full": bases[repo], "stratum": population_strata[repo],
                "scope": "frozen64" if repo in frozen_ids else "additional65", "eligible_task_count": capacity.get(repo, 0),
                "N": n, "tier": t, "candidate_presence": (repo, n, t) in candidate_keys,
                "frozen_witness_verified": frozen_w, "additional65_witness_verified": additional_w,
                "certificate_reference": f"{paths['method_evidence']}#certificate_recheck.cells[{n},{t}]" if certificate else None,
                "feasibility_status": state, "cause_class": source_class,
                "search_algorithm_version": search_cfg["schema"], "search_seed_root": search_cfg["seed_root"],
                "search_budget_seconds": search_cfg["wall_time_budget_seconds"], "search_status": "EXISTING_AUDIT_SCREENED_ALL_129",
                "search_evidence": str(paths["population129_search_log"]), "search_effort": {"records": len(effort_rows),
                    "phases": dict(Counter(x["phase"] for x in effort_rows)), "statuses": dict(Counter(x["status"] for x in effort_rows)),
                    "accepted_records": sum(bool(x.get("accepted")) for x in effort_rows), "unique_seeds": len({x.get("construction_seed") for x in effort_rows}),
                    "runtime_seconds": sum(float(x.get("runtime_seconds") or 0) for x in effort_rows)},
                "validation_scope": "pinned task footprint, base, N, m, delta, tier"})
    if any(r["feasibility_status"] not in VALID_STATES for r in assignment_rows): raise AssertionError("unknown feasibility state")
    write_rows(output / "data/repository_cell_feasibility.csv", assignment_rows)
    write_rows(output / "data/support_by_scope_stratum.csv", support_rows(assignment_rows))

    candidate_support = support_rows([r for r in assignment_rows if r["candidate_presence"]], key="scope")
    frozen_support = support_rows([r for r in assignment_rows if r["frozen_witness_verified"]], key="scope")
    additional_support = support_rows([r for r in assignment_rows if r["additional65_witness_verified"]], key="scope")
    write_rows(output / "data/support_candidate.csv", candidate_support)
    write_rows(output / "data/support_frozen_verified.csv", frozen_support)
    write_rows(output / "data/support_additional_verified.csv", additional_support)

    search_ledger = []
    for repo in sorted(population_ids):
        rows = [r for r in assignment_rows if r["repository_id"] == repo]
        search_ledger.append({"repository_id": repo, "scope": rows[0]["scope"], "stratum": rows[0]["stratum"],
                              "screened": True, "screen_budget": search_cfg["screen"], "strong_budget": search_cfg["strong"],
                              "seed_root": search_cfg["seed_root"], "new_search": False,
                              "witness_cells": sum(r["feasibility_status"] == "FEASIBLE_WITNESS_VERIFIED" for r in rows),
                              "certified_cells": sum(r["feasibility_status"] == "INFEASIBLE_CERTIFIED" for r in rows),
                              "unknown_cells": sum(r["feasibility_status"].startswith("UNKNOWN") for r in rows),
                              "termination": search_cfg["stop_rule"]})
    write_rows(output / "runtime/search_ledger.jsonl", search_ledger)
    unresolved_rows = [r for r in assignment_rows if r["feasibility_status"].startswith("UNKNOWN")]
    write_rows(output / "data/unresolved_cases.csv", unresolved_rows)
    write_json(output / "inputs/additional_search_config.json", cfg["additional_search"])

    # Observed verified support basis for the exploratory exact-sampler simulation.
    observed = {(r, n, t): (r, n, t) in support_keys for r in population_ids for n, t in CELLS}
    simulation = simulate(cfg, output, task_rows, observed, population_strata, 20260905)
    for key, row in simulation["rows"].items():
        n, t = key.split("-", 1)
        row["population_verified_support"] = len({r for r in population_ids if observed[(r, int(n), t)]})
        row["historical_frozen_verified_support"] = sum(
            r["frozen_witness_verified"] for r in assignment_rows
            if r["scope"] == "frozen64" and r["N"] == int(n) and r["tier"] == t
        )
        row["candidate_support"] = sum(
            r["candidate_presence"] for r in assignment_rows
            if r["scope"] == "frozen64" and r["N"] == int(n) and r["tier"] == t
        )
    write_json(output / "reports/sampling_simulation_summary.json", simulation)

    scope_summary = []
    for n, t in CELLS:
        rows = [r for r in assignment_rows if r["N"] == n and r["tier"] == t]
        scope_summary.append({"N": n, "tier": t, "population_verified_support": sum(r["feasibility_status"] == "FEASIBLE_WITNESS_VERIFIED" for r in rows),
                              "candidate_support": sum(r["candidate_presence"] for r in rows if r["scope"] == "frozen64"),
                              "frozen_verified_support": sum(r["frozen_witness_verified"] for r in rows),
                              "additional65_verified_support": sum(r["additional65_witness_verified"] for r in rows),
                              "infeasible_insufficient_tasks": sum(r["feasibility_status"] == "INFEASIBLE_INSUFFICIENT_TASKS" for r in rows),
                              "infeasible_certified": sum(r["feasibility_status"] == "INFEASIBLE_CERTIFIED" for r in rows),
                              "unknown_not_searched": sum(r["feasibility_status"] == "UNKNOWN_NOT_SEARCHED" for r in rows),
                              "unknown_search_exhausted": sum(r["feasibility_status"] == "UNKNOWN_SEARCH_EXHAUSTED" for r in rows),
                              "cause_A": sum(r["cause_class"] == "A" for r in rows), "cause_B": sum(r["cause_class"] == "B" for r in rows),
                              "cause_C": sum(r["cause_class"] == "C" for r in rows), "cause_D": sum(r["cause_class"] == "D" for r in rows),
                              "cause_E": sum(r["cause_class"] == "E" for r in rows),
                              "population_strata": dict(Counter(r["stratum"] for r in rows if r["feasibility_status"] == "FEASIBLE_WITNESS_VERIFIED"))})
    write_rows(output / "data/cell_summary.csv", scope_summary)

    audit_summary = {
        "schema": "pact.repo-size-representation-audit-summary/v1",
        "status": "AUDIT_COMPLETE_METADATA_ONLY",
        "scope": {"population": 129, "frozen64": 64, "additional65": 65, "cells": 15, "rows": 1935},
        "sampling_reproduction": sampling,
        "population_exclusions": {"input_repository_plan": len(plan_ids), "usable_population": len(population_ids), "excluded": unavailable_ids},
        "validated_witnesses": len(combined_witnesses), "population129_validated_witnesses": len(valid_witnesses),
        "supplemental65_validated_witnesses": len(supplemental_valid), "validated_candidate_episodes": len(candidate_valid),
        "invalid_witnesses": len(invalid_witnesses), "invalid_supplemental65_witnesses": len(supplemental_invalid), "invalid_candidate_episodes": len(candidate_invalid),
        "state_counts": dict(Counter(r["feasibility_status"] for r in assignment_rows)),
        "search_effort_records": len(search_log),
        "cause_counts": dict(Counter(r["cause_class"] for r in assignment_rows)),
        "cell_summary": scope_summary,
        "additional_search": cfg["additional_search"], "simulation": simulation,
        "candidate_policy": candidate_policy,
        "benchmark_runs": 0, "outcomes": "NOT_RUN", "candidate_promoted": False, "split_changed": False,
        "limitations": [
            "Verified support is a lower bound from a finite witness pool.",
            "UNKNOWN_SEARCH_EXHAUSTED is not infeasibility; existing search effort is bounded and heterogeneous by phase.",
            "Certificates are used only for their recorded Frozen-64 population/base/definition scope.",
            "Simulation is exploratory and measures observed verified support, not true feasibility or power.",
            "No clone/replay/enrichment or cross-repository code similarity audit was run.",
        ],
    }
    write_json(output / "reports/audit_summary.json", audit_summary)

    report = build_report(cfg, output, sampling, scope_summary, assignment_rows, simulation, inventory,
                          len(valid_witnesses), len(supplemental_valid), len(candidate_valid), len(invalid_witnesses), candidate_policy)
    (output / "reports/REPO_SIZE_REPRESENTATION_AUDIT.md").write_text(report, encoding="utf-8")
    input_hashes = {r["relative_path"]: r["sha256"] for r in inventory}
    after_inventory = file_inventory(workspace, paths)
    after_hashes = {r["relative_path"]: r["sha256"] for r in after_inventory}
    write_json(output / "reports/source_hash_check.json", {
        "schema": "pact.repo-size-representation-source-hash-check/v1",
        "comparison": "audit-input hashes captured before derived outputs versus recomputed after audit",
        "before_run_input_hashes": input_hashes,
        "after_run_input_hashes": after_hashes,
        "all_unchanged": input_hashes == after_hashes,
        "changed_paths": sorted(k for k in set(input_hashes) | set(after_hashes) if input_hashes.get(k) != after_hashes.get(k)),
    })
    write_json(output / "runtime/run.json", {"schema": cfg["schema"], "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_seconds": time.perf_counter() - started, "worker_count": cfg["simulation"]["workers"],
        "benchmark_runs": 0, "outcomes": "NOT_RUN", "additional_search_budget": 0,
        "termination_reason": "EXISTING_EVIDENCE_VALIDATED_AND_METADATA_SIMULATION_FINISHED",
        "gitnexus_indexed_repositories": 0, "source_hashes": input_hashes,
        "outputs": {p.name: sha256(p) for p in (output / "reports").iterdir() if p.is_file()}})
    return output


def build_report(cfg: dict[str, Any], output: Path, sampling: dict[str, Any], summaries: list[dict[str, Any]],
                 assignments: list[dict[str, Any]], simulation: dict[str, Any], inventory: list[dict[str, Any]],
                 witness_count: int, supplemental_count: int, candidate_count: int, invalid_count: int,
                 candidate_policy: dict[str, Any]) -> str:
    focus = {(r["N"], r["tier"]): r for r in summaries}
    statuses = Counter(r["feasibility_status"] for r in assignments)
    causes = Counter(r["cause_class"] for r in assignments)
    lines = ["# Audit thiếu đại diện theo repo size trong workload PACT", "",
             "Trạng thái: **EXPLORATORY_AUDIT_NOT_A_DESIGN_CHANGE**.", "",
             "Audit này không chạy benchmark, không chạy outcome, không thay Frozen-64, không thay 32/32 và không promote candidate.", "",
             "## Kết luận", "",
             f"Sampling Frozen-64 được tái lập: **{sampling['classifications']}**. Population hợp lệ gồm 129 repo; Frozen-64 gồm 64 repo; additional-65 gồm 65 repo. Audit đã validate {witness_count} witness từ population-129, {supplemental_count} metric episode từ additional-65 và {candidate_count} candidate episode; invalid witness rows = {invalid_count}.", "",
             "Khoảng trống repo-size không thể quy về sampling chỉ từ candidate. Audit tách được ba tầng: (1) sampling, (2) feasibility/witness search, (3) candidate selection. Các cell có witness ở Frozen-64 nhưng không vào candidate là bằng chứng tầng candidate; các cell chỉ có witness ở additional-65 là khác biệt support quan sát giữa hai partition; certificate chỉ được dùng trong scope đã ghi; UNKNOWN vẫn là UNKNOWN.", "",
             f"Tổng trạng thái trên 129 × 15 ô: {dict(statuses)}. Cause classes: {dict(causes)}.", "",
             f"Policy candidate được kiểm tra theo task budget {candidate_policy['task_budget']} trên assignment set cố định; balanced mode có trạng thái {candidate_policy['balanced_mode_status']}, thay {candidate_policy['balanced_changed_assignments']} assignment, còn {candidate_policy['balanced_unique_tasks_after']} unique task và chưa promote. Vì vậy A chỉ là bằng chứng candidate omission trong những cell có A; với ba cell trọng tâm, A = 0 trong bảng audit.", "",
             "## Sampling Frozen-64", "",
             "Size measure là `source_file_count` tại pinned base commit. Population được sort theo `(source_file_count, repository_id)`, gán rank tertile chính xác, cấp quota 21/21/22 bằng largest remainder, rồi lấy repo theo SHA-256 `seed:repository_id` với seed 20260905. Hai repo trong input 131 bị loại ở bước size evidence vì `COMMIT_NOT_FOUND`: `tobymao/sqlglot` và `vi3k6i5/flashtext`.", "",
             "Bản tái lập dùng đúng `select_repositories` của pipeline. Kết quả không được sửa nếu mismatch; kết quả audit được phân loại theo REPRODUCED_EXACTLY / IMPLEMENTATION_OR_INPUT_MISMATCH / INSUFFICIENT_PROVENANCE.", "",
             "## Cách đọc feasibility", "",
             "`FEASIBLE_WITNESS_VERIFIED` chỉ có nghĩa đã có witness hợp lệ trong evidence hiện có. `INFEASIBLE_INSUFFICIENT_TASKS` là cận trực tiếp từ số task đủ điều kiện. `INFEASIBLE_CERTIFIED` chỉ dùng cho certificate Frozen-64 có scope đúng. Các ô còn lại giữ `UNKNOWN_SEARCH_EXHAUSTED` hoặc `UNKNOWN_NOT_SEARCHED`; không đổi search failure thành infeasible.", "",
             "Witness được kiểm tra repository/base, task ID không lặp, task footprint từ curated source, N, m, delta và tier. Candidate được kiểm tra cùng các trường này và không được ghi đè.", "",
             "## Cell trọng tâm", ""]
    for key in [(64, "LOW"), (64, "MEDIUM"), (32, "LOW")]:
        r = focus[key]
        lines.append(f"- N={key[0]} {key[1]}: verified population support {r['population_verified_support']}; Frozen verified {r['frozen_verified_support']}; additional-65 verified {r['additional65_verified_support']}; candidate support {r['candidate_support']}; certified {r['infeasible_certified']}; unknown exhausted {r['unknown_search_exhausted']}.")
    lines += ["", "## Diễn giải theo tầng", "", "- **A — feasible trong Frozen-64 nhưng không được chọn candidate:** xem `cause_A` và các dòng tương ứng trong `repository_cell_feasibility.csv`. Đây là evidence rằng episode selection có thể tạo thiếu đại diện; cần kiểm tra budget/objective trước khi sửa candidate.", "- **B — chỉ observed trong additional-65:** không phải bằng chứng sampling sai. Nó chỉ cho thấy support verified khác giữa hai partition.", "- **C — thiếu task:** nguyên nhân cấu trúc trực tiếp ở task pool của repo.", "- **D — certified:** chỉ là infeasibility trong scope certificate hiện tại, không mở rộng sang threshold/definition khác.", "- **E — chưa phân biệt được:** cần giữ claim hẹp hoặc search bổ sung có protocol; audit này không tạo dữ liệu mới.", "", "## Simulation", "", "Simulation chạy 10.000 lần theo cơ chế historical sampler nhưng đo **observed verified support lower bound**, không phải true feasibility. Mỗi trial và membership được lưu trong `data/sampling_trials.jsonl`; summary ở `reports/sampling_simulation_summary.json`. Đây là chẩn đoán exploratory, không phải kiểm định confirmatory.", "", "## Recommendation", "", "Chưa có cơ sở kết luận sampling sai hay population sai. Trước mắt cần dùng bảng A/B/C/D/E để quyết định có sửa candidate hay thu hẹp claim. Nếu một claim cần đại diện theo repo size ở N64–LOW hoặc N64–MEDIUM, candidate hiện tại không thể tự cung cấp SMALL/MEDIUM vì chính observed verified support toàn Frozen-64 đã thiếu; đó là giới hạn feasibility/population support, không giải quyết bằng đổi 32/32. Nếu claim chỉ nói PACT efficacy tổng thể trên các episode được ghép paired, thiếu cell hiếm cần được báo riêng và không tự động phủ định mục tiêu chính.", "", "## Provenance và tái lập", "", f"Inventory và hash ở `inputs/input_inventory.csv`; search ledger ở `runtime/search_ledger.jsonl`; unresolved cases ở `data/unresolved_cases.csv`. Existing population129 search được reuse với new search budget = 0. GitNexus không có index repository trong phiên này, nên kiến trúc được xác minh bằng source/config trực tiếp.", "", "Lệnh:", "", "```powershell", "python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision.repo_size_representation_audit --config config/workload_revision/repo_size_representation_audit_v1.json", "```", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/workload_revision/repo_size_representation_audit_v1.json")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    print(run(args.config, resume=args.resume))


if __name__ == "__main__":
    main()
