"""Prepare and preflight the Frozen-64 workload without opening outcomes.

This stage reuses validated cache, normalization, H and Git-history artifacts,
then writes an immutable processing manifest and an execution-harness contract.
It does not run a benchmark, create a split, or build production G from
unfrozen workload inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .core import read_json, read_rows, sha256, write_json, write_rows
from pact_artifact.interaction_graph.common.io_utils import population_hash


def validate_frozen_population(rows: list[dict[str, Any]], expected_hash: str | None = None) -> int:
    ids = [str(row.get("repository_id")) for row in rows]
    if len(rows) != 64 or len(set(ids)) != 64:
        raise ValueError("Frozen-64 must contain exactly 64 unique repositories")
    if any(not row.get("base_commit_full") or len(str(row["base_commit_full"])) != 40 for row in rows):
        raise ValueError("Frozen-64 rows require full base commits")
    actual = population_hash(ids)
    if expected_hash not in (None, "unused") and actual != expected_hash:
        raise ValueError(f"Frozen-64 population hash mismatch: {actual} != {expected_hash}")
    return len(set(ids))


def build_harness_contract(rows: list[dict[str, Any]], workload_rows: int) -> dict[str, Any]:
    validate_frozen_population(rows)
    if int(workload_rows) != 288:
        raise ValueError("harness contract expects 288 candidate episode assignments")
    return {
        "schema": "pact.swesmith-frozen64-harness-contract/v1",
        "status": "PREPARED_NOT_EXECUTED",
        "frozen_repositories": 64,
        "workload_assignments": int(workload_rows),
        "input_contract": {
            "repository_identity": "selected_repositories.parquet; repository_id + full base_commit_full",
            "episode_identity": "episode_id + repository_id + base_commit_full + sorted task_ids",
            "task_assignment": "M=N; task IDs unique within episode; target file footprints remain metadata evidence",
            "repository_locator": "verified Frozen-64 cache path; fail closed if exact base commit is absent",
            "run_manifest": "candidate balanced run_manifest.parquet; execution manifest remains unpromoted",
        },
        "required_outcome_states": ["NOT_RUN", "PASS", "FAILED", "TIMED_OUT", "UNSUPPORTED"],
        "heldout_outcomes_closed": True,
        "execution_started": False,
        "outcome_gate": "execution and analysis gates must be locked before held-out outcomes are opened",
        "oracle_contract": "PENDING: conflict attribution, baseline failure, timeout/censoring and oracle visibility require lock",
    }


def _inventory(paths: dict[str, Path]) -> list[dict[str, Any]]:
    rows = []
    for name, path in sorted(paths.items()):
        row = {"name": name, "path": str(path.resolve()), "sha256": sha256(path), "bytes": path.stat().st_size,
               "scope": "frozen64_processing_input", "provenance_role": "pinned_existing_artifact", "exists": path.is_file()}
        if path.suffix == ".parquet":
            row["rows"] = pq.ParquetFile(path).metadata.num_rows
            row["schema"] = [{"name": f.name, "type": str(f.type), "nullable": f.nullable} for f in pq.read_schema(path)]
        elif path.suffix == ".json":
            value = read_json(path)
            row["top_level"] = sorted(value) if isinstance(value, dict) else type(value).__name__
        rows.append(row)
    return rows


def _check_base(cache_path: Path, base: str) -> bool:
    result = subprocess.run(["git", "cat-file", "-e", f"{base}^{{commit}}"], cwd=cache_path,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", timeout=30)
    return result.returncode == 0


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
    before = _inventory(paths)
    write_rows(output / "inputs/input_inventory.csv", before)
    write_json(output / "inputs/config.json", cfg)

    selected = read_rows(paths["selected"])
    pop_hash = cfg["population_hash"]
    validate_frozen_population(selected, pop_hash)
    base_by_repo = {r["repository_id"]: r["base_commit_full"] for r in selected}

    episode_rows = read_rows(paths["episode_manifest"])
    episode_ids = {r["episode_id"] for r in episode_rows}
    if len(episode_rows) != 288 or len(episode_ids) != 288:
        raise ValueError("candidate episode manifest must contain 288 unique assignments")
    if any(r["repository_id"] not in base_by_repo or r["base_commit_full"] != base_by_repo[r["repository_id"]] for r in episode_rows):
        raise ValueError("candidate episode repository/base differs from Frozen-64")
    run_rows = read_rows(paths["run_manifest"])
    if len(run_rows) != 5184 or any(r["episode_id"] not in episode_ids for r in run_rows):
        raise ValueError("run manifest is not the expected 5,184-row expansion of candidate episodes")
    task_ids = {task for row in episode_rows for task in row["task_ids"]}
    task_pool = read_rows(paths["task_pool"])
    task_pool_ids = {row.get("instance_id", row.get("task_id")) for row in task_pool}
    if len(task_pool_ids) != 2999 or task_ids != task_pool_ids:
        raise ValueError("candidate task pool does not match the 2,999 task episode union")

    h_nodes = read_rows(paths["h_nodes"])
    h_edges = read_rows(paths["h_edges"])
    if len(h_nodes) != 25806 or len(h_edges) != 826744:
        raise ValueError("H graph counts differ from pinned Frozen-64 artifact")
    if any(r["repository_id"] not in base_by_repo or r["base_commit_full"] != base_by_repo[r["repository_id"]] for r in h_nodes):
        raise ValueError("H node repository/base differs from Frozen-64")

    cache_summary = read_json(paths["cache_summary"])
    history_summary = read_json(paths["history_summary"])
    normalization_audit = read_json(paths["normalization_audit"])
    if cache_summary.get("status") != "PASS" or cache_summary.get("frozen_repositories") != 64 or cache_summary.get("population_hash") != pop_hash:
        raise ValueError("Frozen-64 cache gate failed")
    if history_summary.get("run_status") != "complete" or history_summary.get("repositories_success") != 64 or history_summary.get("population_hash") != pop_hash:
        raise ValueError("Frozen-64 Git-history gate failed")
    if normalization_audit.get("all_checks_pass") is not True:
        raise ValueError("normalization audit gate failed")

    cache_rows = read_rows(paths["cache_manifest"])
    cache_by_repo = {r["canonical_repository"]: r for r in cache_rows}
    base_checks = {repo: _check_base(Path(cache_by_repo[repo]["cache_path"]), base) for repo, base in base_by_repo.items()}
    if not all(base_checks.values()):
        raise ValueError("one or more Frozen-64 base commits are unavailable in cache")

    additional = read_json(paths["additional_summary"])
    if additional.get("outcomes") != "NOT_RUN" or additional.get("new_evidence", {}).get("valid_witnesses") != 1:
        raise ValueError("additional-65 bounded result is not the expected isolated run")
    harness = build_harness_contract(selected, len(episode_rows))
    graph_input = {
        "schema": "pact.swesmith-frozen64-graph-input/v1", "population_hash": pop_hash,
        "H": {"status": "COMPLETE", "nodes": len(h_nodes), "edges": len(h_edges), "definition": "shared target-file intersection"},
        "git_history": {"status": "COMPLETE", "cochange_edges": history_summary.get("unique_cochange_pairs"), "source": str(paths["history_summary"])},
        "production_G": {"status": "NOT_COMPLETE", "required_edge_types": ["IMPORT", "CALL", "COCHANGE", "COVERAGE"], "reason": "final workload/evidence extraction and edge contract are not fully locked"},
        "candidate_workload": {"status": "CANDIDATE_NOT_PROMOTED", "episodes": len(episode_rows), "tasks": len(task_ids)},
    }
    write_json(output / "data/graph_input_manifest.json", graph_input)
    write_json(output / "data/harness_contract.json", harness)
    write_json(output / "data/normalization_reuse.json", {"status": "VALIDATED_REUSED", "audit": str(paths["normalization_audit"]), "all_checks_pass": True})
    write_json(output / "data/cache_base_preflight.json", {"population_hash": pop_hash, "repositories": 64, "base_commit_checks_pass": all(base_checks.values()), "per_repository": base_checks})

    after = _inventory(paths)
    before_hashes = {r["name"]: r["sha256"] for r in before}
    after_hashes = {r["name"]: r["sha256"] for r in after}
    write_json(output / "reports/source_hash_check.json", {"schema": "pact.frozen64-processing-source-hash/v1", "before_run_input_hashes": before_hashes,
               "after_run_input_hashes": after_hashes, "all_unchanged": before_hashes == after_hashes,
               "changed_paths": [k for k in before_hashes if before_hashes[k] != after_hashes[k]]})
    summary = {"schema": "pact.frozen64-processing-summary/v1", "status": "PREPARED_NOT_EXECUTED", "population_hash": pop_hash,
               "frozen_repositories": 64, "candidate_episodes": len(episode_rows), "run_manifest_rows": len(run_rows), "candidate_tasks": len(task_ids),
               "cache": {"status": cache_summary["status"], "verification_status": "PASS", "base_commit_preflight": "PASS"},
               "normalization": {"status": "VALIDATED_REUSED", "all_checks_pass": True}, "graphs": graph_input,
               "harness": harness, "additional65": {"status": additional["status"], "new_witnesses": additional["new_evidence"]["valid_witnesses"], "outcomes": additional["outcomes"]},
               "heldout_outcomes": "CLOSED", "execution_started": False, "benchmark_runs": 0, "source_hashes_unchanged": before_hashes == after_hashes,
               "runtime_seconds": time.perf_counter() - started, "python": platform.python_version()}
    write_json(output / "reports/processing_summary.json", summary)
    lines = ["# Frozen-64 processing/preflight", "", "Trạng thái: **PREPARED_NOT_EXECUTED**.", "",
             "Processing này xác minh cache, base commit, normalization, H, Git-history và candidate manifest; không chạy benchmark và không mở held-out outcomes.", "",
             f"Frozen-64: 64 repo; candidate: {len(episode_rows)} episode, {len(task_ids)} task; run manifest: {len(run_rows)} rows. Cache/base preflight PASS; normalization reuse PASS; H = {len(h_nodes)} nodes/{len(h_edges)} edges; Git-history = complete.", "",
             "Production Interaction Graph G vẫn NOT_COMPLETE vì workload chưa promote/freeze và IMPORT/CALL/COVERAGE chưa có contract/evidence đầy đủ. Harness đã được chuẩn bị ở mức contract, execution_started=false.", "",
             "Additional-65 được giữ riêng; bounded search có 1 witness mới ở N64-MEDIUM và không thay Frozen-64.", "",
             "Held-out outcomes giữ CLOSED cho đến khi execution gate và analysis gate được khóa.", "", "## Artifacts", "",
             "- `data/graph_input_manifest.json` — graph input/status contract.", "- `data/harness_contract.json` — harness input/output contract.",
             "- `data/cache_base_preflight.json` — exact base check for all 64 repositories.", "- `data/normalization_reuse.json` — validated normalization reuse.",
             "- `reports/processing_summary.json` — machine-readable summary.", "- `reports/source_hash_check.json` — source integrity.", "", "Lệnh tái lập:", "", "```powershell", "python -m pact_artifact.data.benchmark.concurrent_swe.workload_revision.frozen64_processing --config config/workload_revision/frozen64_processing_v1.json --resume", "```"]
    (output / "reports/FROZEN64_PROCESSING.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(output / "runtime/run.json", {"schema": cfg["schema"], "status": summary["status"], "runtime_seconds": time.perf_counter() - started,
               "base_preflight": "PASS", "execution_started": False, "heldout_outcomes": "CLOSED", "benchmark_runs": 0,
               "source_hashes_unchanged": before_hashes == after_hashes, "output": str(output.resolve())})
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/workload_revision/frozen64_processing_v1.json")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    print(run(args.config, resume=args.resume))


if __name__ == "__main__":
    main()
