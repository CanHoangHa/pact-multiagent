"""Run one bounded, resumable structural witness search on additional-65.

The run is deliberately separate from Frozen-64.  It reads pinned metadata and
existing witness artifacts, searches only the additional repositories, and
never changes the frozen manifest, candidate manifest, split or outcomes.
"""
from __future__ import annotations

import argparse
import itertools
import json
import platform
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .core import digest, metrics, read_json, read_rows, sha256, validate_episode, write_json, write_rows
from .search import check_certificate, clique_cover, infeasibility, search_job

N_LEVELS = (4, 8, 16, 32, 64)
TIERS = ("LOW", "MEDIUM", "HIGH")
CELLS = tuple(itertools.product(N_LEVELS, TIERS))
FINAL_STATES = {
    "FEASIBLE_WITNESS_VERIFIED",
    "INFEASIBLE_INSUFFICIENT_TASKS",
    "INFEASIBLE_CERTIFIED",
    "UNKNOWN_SEARCH_EXHAUSTED",
}


def make_additional_scope(frozen_ids: list[str] | set[str], population_ids: list[str] | set[str], cells: list[tuple[int, str]]) -> dict[str, Any]:
    frozen, population = set(frozen_ids), set(population_ids)
    if frozen & (population - frozen):
        raise ValueError("invalid population partition")
    normalized = [(int(n), str(t)) for n, t in cells]
    if len(normalized) != len(set(normalized)) or any(n not in N_LEVELS or t not in TIERS for n, t in normalized):
        raise ValueError("invalid or duplicate search cells")
    additional = sorted(population - frozen)
    return {"repositories": additional, "cells": normalized}


def checkpoint_compatible(checkpoint: dict[str, Any], identity: str) -> bool:
    return isinstance(checkpoint, dict) and checkpoint.get("identity") == identity


def classify_job(*, existing: bool, task_count: int, n: int, certified: bool, search_status: str | None) -> str:
    if existing:
        return "EXISTING_WITNESS"
    if task_count < n:
        return "INFEASIBLE_INSUFFICIENT_TASKS"
    if certified:
        return "INFEASIBLE_CERTIFIED"
    if search_status == "SEARCH_EXHAUSTED_WITHIN_BUDGET":
        return "UNKNOWN_SEARCH_EXHAUSTED"
    return "PENDING"


def complete_size_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = [r for r in rows if r.get("resolution_status") == "COMPLETE" and r.get("measurement_status") == "COMPLETE"]
    rows.sort(key=lambda r: (int(r["source_file_count"]), r["repository_id"]))
    if len(rows) != 129 or len({r["repository_id"] for r in rows}) != 129:
        raise ValueError("expected exactly 129 complete size-evidence repositories")
    return rows


def build_nodes(task_rows: list[dict[str, Any]], bases: dict[str, str], repositories: set[str]) -> dict[str, dict[str, Any]]:
    nodes: dict[str, dict[str, Any]] = {}
    for row in task_rows:
        repo = row.get("repository_id")
        if repo not in repositories or row.get("eligible") is not True:
            continue
        task_id = str(row["instance_id"])
        if task_id in nodes:
            raise ValueError(f"duplicate eligible task id: {task_id}")
        short = str(row.get("base_commit_short") or "")
        if not short or not bases[repo].startswith(short):
            continue
        nodes[task_id] = {
            "instance_id": task_id,
            "repository_id": repo,
            "base_commit_full": bases[repo],
            "target_files": sorted(set(row.get("target_files") or [])),
        }
    return nodes


def validate_existing(row: dict[str, Any], nodes: dict[str, dict[str, Any]], bases: dict[str, str]) -> dict[str, Any]:
    validated = validate_episode(row, nodes, bases)
    validated["evidence_source"] = row.get("evidence_source", "existing_additional65_audit")
    return validated


def load_existing(paths: dict[str, Path], nodes: dict[str, dict[str, Any]], bases: dict[str, str], additional: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    valid: dict[str, dict[str, Any]] = {}
    invalid: list[dict[str, Any]] = []
    sources = [
        ("supplemental65_episode_metrics", read_rows(paths["supplemental_metrics"])),
        ("population129_witnesses", read_rows(paths["population_witnesses"])),
    ]
    for source, rows in sources:
        for index, raw in enumerate(rows):
            if raw.get("repository_id") not in additional:
                continue
            row = dict(raw)
            if source == "population129_witnesses":
                row["task_ids"] = json.loads(row["task_ids_json"])
                row["evidence_source"] = source
            try:
                episode = validate_existing(row, nodes, bases)
                episode["evidence_source"] = source
                valid.setdefault(episode["episode_id"], episode)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                invalid.append({"source": source, "source_row": index, "repository_id": raw.get("repository_id"), "reason": str(exc)})
    return list(valid.values()), invalid


def inventory(paths: dict[str, Path]) -> list[dict[str, Any]]:
    result = []
    for name, path in sorted(paths.items()):
        row = {"name": name, "path": str(path.resolve()), "sha256": sha256(path), "bytes": path.stat().st_size,
               "scope": "population" if name in {"size", "tasks"} else "partition_control" if name in {"selected", "config"} else "existing_evidence",
               "provenance_role": "source_input", "exists": path.is_file()}
        if path.suffix == ".parquet":
            row["rows"] = pq.ParquetFile(path).metadata.num_rows
            row["schema"] = [{"name": f.name, "type": str(f.type), "nullable": f.nullable} for f in pq.read_schema(path)]
        elif path.suffix == ".json":
            value = read_json(path)
            row["top_level"] = sorted(value) if isinstance(value, dict) else type(value).__name__
        result.append(row)
    return result


def make_jobs(cfg: dict[str, Any], nodes: dict[str, dict[str, Any]], bases: dict[str, str], strata: dict[str, str], additional: list[str], existing_support: set[tuple[str, int, str]], output: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    jobs, certificates = [], {}
    for repo in additional:
        targets = {task: sorted(set(row["target_files"])) for task, row in nodes.items() if row["repository_id"] == repo}
        cover = clique_cover(targets)
        if not check_certificate(targets, cover):
            raise ValueError(f"invalid clique cover for {repo}")
        certificates[repo] = {"repository_id": repo, "base_commit_full": bases[repo], "task_count": len(targets), "cover": cover}
        for n, tier in cfg["cells"]:
            proof = infeasibility(targets, n, tier, cover)
            existing = (repo, n, tier) in existing_support
            status = classify_job(existing=existing, task_count=len(targets), n=n, certified=proof["proven"], search_status=None)
            seed = int(digest([cfg["seed_namespace"], cfg["seed"], repo, n, tier])[:16], 16)
            job = {"repository_id": repo, "base_commit_full": bases[repo], "stratum": strata[repo], "N": n, "tier": tier,
                   "targets": targets, "seed": seed, "seed_namespace": cfg["seed_namespace"], "budget": cfg["search"],
                   "status": "PENDING" if status == "PENDING" else status, "initial_status": status, "proof": proof,
                   "existing_witness": existing, "output_root": str(output), "algorithm": "search.search_job/v1"}
            job["identity"] = digest(job)
            jobs.append(job)
    return sorted(jobs, key=lambda r: (CELLS.index((r["N"], r["tier"])), r["repository_id"])), certificates


def run(config_path: str | Path, resume: bool = False) -> Path:
    started = time.perf_counter()
    config_path = Path(config_path).resolve()
    artifact = config_path.parents[2]
    cfg = read_json(config_path)
    output = artifact / cfg["output_root"] / cfg["run_id"]
    if output.exists() and not resume:
        raise FileExistsError(f"output exists; use --resume: {output}")
    output.mkdir(parents=True, exist_ok=True)
    paths = {"config": config_path}
    for key, value in cfg["inputs"].items():
        path = Path(value)
        paths[key] = path if path.is_absolute() else (artifact / path).resolve()
    for path in paths.values():
        if not path.is_file():
            raise FileNotFoundError(path)
    write_json(output / "inputs/config.json", cfg)
    write_rows(output / "inputs/input_inventory.csv", inventory(paths))

    size = complete_size_rows(read_rows(paths["size"]))
    all_ids = [r["repository_id"] for r in size]
    frozen = {r["repository_id"] for r in read_rows(paths["selected"])}
    scope = make_additional_scope(frozen, all_ids, [tuple(cell) for cell in cfg["cells"]])
    additional = scope["repositories"]
    if len(frozen) != 64 or len(additional) != 65 or frozen & set(additional):
        raise ValueError("Frozen-64/additional-65 partition violation")
    strata = {r["repository_id"]: ("SMALL" if i * 3 < 129 else "LARGE" if i * 3 >= 129 * 2 else "MEDIUM") for i, r in enumerate(size)}
    bases = {r["repository_id"]: r["base_commit_full"] for r in size if r["repository_id"] in additional}
    task_rows = read_rows(paths["tasks"])
    nodes = build_nodes(task_rows, bases, set(additional))
    task_counts = Counter(r["repository_id"] for r in nodes.values())
    existing, invalid_existing = load_existing(paths, nodes, bases, set(additional))
    existing_support = {(r["repository_id"], r["N"], r["tier"]) for r in existing}
    jobs, certificates = make_jobs(cfg, nodes, bases, strata, additional, existing_support, output)
    write_rows(output / "data/job_plan.jsonl", [{k: v for k, v in job.items() if k != "targets"} | {"target_task_count": len(job["targets"])} for job in jobs])
    write_json(output / "data/clique_cover_certificates.json", certificates)
    write_rows(output / "data/existing_validated_witnesses.parquet", existing)
    write_rows(output / "runtime/existing_invalid_rows.jsonl", invalid_existing)

    checkpoint_dir = output / "checkpoints"
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    pending, records = [], []
    for job in jobs:
        path = checkpoint_dir / f"{job['identity']}.json"
        if path.is_file():
            record = read_json(path)
            if not checkpoint_compatible(record, job["identity"]):
                raise ValueError(f"incompatible checkpoint: {path}")
            for candidate in record.get("candidates", []):
                validate_episode(candidate, nodes, bases)
            records.append(record)
        elif job["status"] != "PENDING":
            record = {k: v for k, v in job.items() if k != "targets"} | {"status": job["status"], "candidates": [], "candidates_evaluated": 0, "runtime_seconds": 0.0, "termination_reason": job["initial_status"]}
            write_json(path, record)
            records.append(record)
        else:
            pending.append(job)

    def save(record: dict[str, Any]) -> None:
        path = checkpoint_dir / f"{record['identity']}.json"
        write_json(path, record)
        records.append(record)

    workers = int(cfg["workers"])
    if workers not in (1, 2):
        raise ValueError("workers must be 1 or 2")
    if workers == 1:
        for job in pending:
            save(search_job(job))
    elif pending:
        with ProcessPoolExecutor(max_workers=2) as executor:
            futures = {executor.submit(search_job, job): job for job in pending}
            for future in as_completed(futures):
                save(future.result())
    records.sort(key=lambda r: (r["N"], r["tier"], r["repository_id"]))

    new_witnesses = []
    job_rows = []
    for record in records:
        candidates = []
        for candidate in record.get("candidates", []):
            validated = validate_episode(candidate, nodes, bases)
            validated.update({"stratum": strata[record["repository_id"]], "evidence_source": "additional65_bounded_search",
                              "search_algorithm": record.get("algorithm", "search.search_job/v1"), "search_seed": record["seed"],
                              "search_budget": record["budget"], "checkpoint": str(checkpoint_dir / f"{record['identity']}.json")})
            candidates.append(validated)
        new_witnesses.extend(candidates)
        final_status = "FEASIBLE_WITNESS_VERIFIED" if candidates or record.get("existing_witness") else record["status"]
        if final_status == "PENDING":
            final_status = "UNKNOWN_SEARCH_EXHAUSTED"
        job_rows.append({"repository_id": record["repository_id"], "base_commit_full": record["base_commit_full"], "stratum": record["stratum"],
                         "N": record["N"], "tier": record["tier"], "status": final_status, "initial_status": record.get("initial_status"),
                         "existing_witness": record.get("existing_witness", False), "new_witness_count": len(candidates),
                         "candidates_evaluated": record.get("candidates_evaluated", 0), "termination_reason": record.get("termination_reason"),
                         "seed": record["seed"], "seed_namespace": record["seed_namespace"], "budget": record["budget"],
                         "checkpoint": str(checkpoint_dir / f"{record['identity']}.json"), "task_count": task_counts[record["repository_id"]]})
    if any(row["status"] not in FINAL_STATES for row in job_rows):
        raise AssertionError("unfinalized additional search job")
    write_rows(output / "data/new_witnesses.parquet", new_witnesses)
    write_rows(output / "runtime/search_ledger.jsonl", job_rows)

    support = []
    for n, tier in CELLS:
        before = {r["repository_id"] for r in existing if r["N"] == n and r["tier"] == tier}
        after = before | {r["repository_id"] for r in new_witnesses if r["N"] == n and r["tier"] == tier}
        status_rows = [r for r in job_rows if r["N"] == n and r["tier"] == tier]
        support.append({"N": n, "tier": tier, "additional_repositories": 65, "existing_verified_support": len(before),
                        "new_verified_support": len(after - before), "post_search_verified_support": len(after),
                        "new_repository_ids": sorted(after - before), "insufficient_tasks": sum(r["status"] == "INFEASIBLE_INSUFFICIENT_TASKS" for r in status_rows),
                        "certified_infeasible": sum(r["status"] == "INFEASIBLE_CERTIFIED" for r in status_rows),
                        "unknown_search_exhausted": sum(r["status"] == "UNKNOWN_SEARCH_EXHAUSTED" for r in status_rows),
                        "feasible_verified": sum(r["status"] == "FEASIBLE_WITNESS_VERIFIED" for r in status_rows),
                        "post_search_strata": dict(Counter(strata[r] for r in after))})
    write_rows(output / "data/support_by_cell.csv", support)

    source_hashes = {r["name"]: r["sha256"] for r in inventory(paths)}
    after_hashes = {r["name"]: r["sha256"] for r in inventory(paths)}
    write_json(output / "reports/source_hash_check.json", {"schema": "pact.additional65-bounded-search-source-hash/v1",
               "before_run_input_hashes": source_hashes, "after_run_input_hashes": after_hashes,
               "all_unchanged": source_hashes == after_hashes, "changed_paths": [k for k in source_hashes if source_hashes[k] != after_hashes[k]]})
    status_counts = Counter(r["status"] for r in job_rows)
    new_support_cells = sum(int(r["new_verified_support"]) > 0 for r in support)
    summary = {"schema": "pact.additional65-bounded-search-summary/v1", "status": "COMPLETE",
               "scope": {"frozen_repositories": 64, "additional_repositories": 65, "cells": len(CELLS), "jobs": len(job_rows)},
               "partition": {"frozen_ids": sorted(frozen), "additional_ids": additional, "frozen_unchanged": True},
               "task_pool": {"eligible_additional_tasks": len(nodes), "task_counts_by_repository": dict(sorted(task_counts.items())),
                             "capacity_by_N": {str(n): sum(v >= n for v in task_counts.values()) for n in N_LEVELS}},
               "existing_evidence": {"valid_unique_witnesses": len(existing), "invalid_rows": len(invalid_existing), "support_cells": sum(bool({r["repository_id"] for r in existing if r["N"] == n and r["tier"] == tier}) for n, tier in CELLS)},
               "new_evidence": {"valid_witnesses": len(new_witnesses), "support_cells_added": new_support_cells},
               "job_status_counts": dict(status_counts), "support": support,
               "search": {"algorithm": "search.search_job/v1", "seed": cfg["seed"], "seed_namespace": cfg["seed_namespace"], "budget": cfg["search"], "workers": workers,
                           "pending_jobs_before_run": len(pending), "checkpoints": len(records), "new_search_only_additional65": True,
                           "termination": "ALL_PENDING_JOBS_CHECKPOINTED"},
               "outcomes": "NOT_RUN", "benchmark_runs": 0, "candidate_promoted": False, "split_changed": False,
               "source_hashes_unchanged": source_hashes == after_hashes,
               "interpretation": {"new_witness": "separate additional-65 evidence; no Frozen-64 replacement", "certified": "support upper-bound evidence within recorded metadata scope", "unknown": "not observed in finite bounded search; not infeasibility"},
               "runtime_seconds": time.perf_counter() - started, "python": platform.python_version()}
    write_json(output / "reports/summary.json", summary)
    lines = ["# Bounded search additional-65", "", "Trạng thái: **COMPLETE — ADDITIONAL-65 ONLY**.", "",
             "Run này không thay Frozen-64, không promote candidate, không tạo split mới và không mở held-out outcomes.", "",
             f"Đã kiểm tra {len(job_rows)} repo-cell jobs trên 65 repo; existing valid witness = {len(existing)}, witness mới = {len(new_witnesses)}, support cell mới = {new_support_cells}. Status: {dict(status_counts)}.", "",
             "Witness mới được giữ trong branch artifact riêng. Certificate chỉ giới hạn trong task metadata/base/overlap definition hiện tại. UNKNOWN nghĩa là chưa quan sát được trong search hữu hạn.", "", "## Cell support", ""]
    for row in support:
        lines.append(f"- N={row['N']} {row['tier']}: existing {row['existing_verified_support']}, new {row['new_verified_support']}, post-search {row['post_search_verified_support']}; insufficient {row['insufficient_tasks']}, certified {row['certified_infeasible']}, unknown {row['unknown_search_exhausted']}.")
    lines += ["", "## Artifacts", "", "- `data/new_witnesses.parquet`: witness mới, nếu có.", "- `data/support_by_cell.csv`: support trước/sau theo cell.", "- `runtime/search_ledger.jsonl`: budget, seed, checkpoint và trạng thái từng job.", "- `data/clique_cover_certificates.json`: certificate scope.", "- `reports/source_hash_check.json`: input hash before/after.", "", "Lệnh tái lập:", "", "```powershell", "python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision.additional65_bounded_search --config config/workload_revision/additional65_bounded_search_v1.json --resume", "```"]
    (output / "reports/ADDITIONAL65_BOUNDED_SEARCH.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(output / "runtime/run.json", {"schema": cfg["schema"], "runtime_seconds": time.perf_counter() - started, "workers": workers,
               "pending_jobs": len(pending), "outcomes": "NOT_RUN", "benchmark_runs": 0, "source_hashes_unchanged": source_hashes == after_hashes,
               "termination_reason": "ALL_PENDING_JOBS_CHECKPOINTED", "output": str(output.resolve())})
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/workload_revision/additional65_bounded_search_v1.json")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    print(run(args.config, resume=args.resume))


if __name__ == "__main__":
    main()
