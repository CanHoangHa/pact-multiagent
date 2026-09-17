"""Freeze the exact SWE-Smith task pool without changing its source bytes."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Mapping, Sequence

import pyarrow.parquet as pq


SCHEMA = "pact.swesmith-task-pool-freeze/v1"
REQUIRED_POOL_COLUMNS = ("task_id", "repository_id", "base_commit_full")


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _file_record(path: Path, root: Path) -> dict[str, Any]:
    return {
        "path": path.resolve().relative_to(root.resolve()).as_posix(),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
    }


def _git_identity(root: Path) -> dict[str, Any]:
    def rev_parse(*args: str) -> str | None:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.stdout.strip() or None if result.returncode == 0 else None

    return {
        "head": rev_parse("HEAD"),
        "merge_head": rev_parse("MERGE_HEAD"),
        "merge_in_progress": (root / ".git" / "MERGE_HEAD").is_file(),
    }


def _canonical_task_ids(task_ids: Sequence[str]) -> bytes:
    return b"".join(
        (json.dumps({"task_id": task_id}, sort_keys=True, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
        for task_id in task_ids
    )


def freeze_task_pool(
    *,
    task_pool: Path,
    selected_repositories: Path,
    h_nodes: Path,
    migration_report: Path,
    output_root: Path,
    budget: int = 3000,
    selection_seed: int = 20260905,
    root: Path | None = None,
) -> dict[str, Any]:
    """Validate and freeze the exact task pool and its provenance."""

    root = (root or Path.cwd()).resolve()
    inputs = {
        "candidate_task_pool": task_pool.resolve(),
        "selected_repositories": selected_repositories.resolve(),
        "h_nodes": h_nodes.resolve(),
        "migration_report": migration_report.resolve(),
    }
    missing = [name for name, path in inputs.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"missing freeze inputs: {missing}")

    pool_table = pq.read_table(inputs["candidate_task_pool"])
    missing_columns = [
        name for name in REQUIRED_POOL_COLUMNS if name not in pool_table.column_names
    ]
    if missing_columns:
        raise ValueError(f"task pool missing required columns: {missing_columns}")
    pool_rows = pool_table.select(list(REQUIRED_POOL_COLUMNS)).to_pylist()
    task_ids = [row["task_id"] for row in pool_rows]
    if any(not isinstance(value, str) or not value or value != value.strip() for value in task_ids):
        raise ValueError("task IDs must be non-empty, trimmed strings")
    if len(task_ids) != len(set(task_ids)):
        raise ValueError("task pool contains duplicate task IDs")
    if len(task_ids) > budget:
        raise ValueError(f"task budget exceeded: {len(task_ids)} > {budget}")

    repo_rows = pq.read_table(inputs["selected_repositories"]).to_pylist()
    repo_identity = {
        (row["repository_id"], row["base_commit_full"]): row
        for row in repo_rows
    }
    if len(repo_identity) != len(repo_rows):
        raise ValueError("selected repository table contains duplicate identities")
    pool_identity = {
        (row["repository_id"], row["base_commit_full"])
        for row in pool_rows
    }
    unknown_repos = pool_identity - set(repo_identity)
    if unknown_repos:
        raise ValueError(f"task pool contains repository/base identities outside selection: {sorted(unknown_repos)}")
    if any(not isinstance(row["base_commit_full"], str) or len(row["base_commit_full"]) != 40 for row in pool_rows):
        raise ValueError("every task must have a full 40-character base commit")

    node_table = pq.read_table(
        inputs["h_nodes"], columns=["instance_id", "repository_id", "base_commit_full"]
    )
    nodes = {row["instance_id"]: row for row in node_table.to_pylist()}
    missing_tasks = [task_id for task_id in task_ids if task_id not in nodes]
    if missing_tasks:
        raise ValueError(f"task pool contains task IDs absent from H nodes: {missing_tasks[:5]}")
    identity_mismatches = [
        row["task_id"]
        for row in pool_rows
        if (nodes[row["task_id"]]["repository_id"], nodes[row["task_id"]]["base_commit_full"])
        != (row["repository_id"], row["base_commit_full"])
    ]
    if identity_mismatches:
        raise ValueError(f"task pool/H-node identity mismatch: {identity_mismatches[:5]}")

    canonical_ids = _canonical_task_ids(sorted(task_ids))
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty output: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    frozen_pool = output_root / "task_pool_frozen.parquet"
    canonical_path = output_root / "task_ids_sorted.jsonl"
    manifest_path = output_root / "task_pool_freeze_manifest.json"
    shutil.copyfile(inputs["candidate_task_pool"], frozen_pool)
    canonical_path.write_bytes(canonical_ids)

    files = {
        name: _file_record(path, root)
        for name, path in inputs.items()
    }
    files["frozen_task_pool"] = _file_record(frozen_pool, root)
    files["canonical_task_ids"] = _file_record(canonical_path, root)
    report = json.loads(inputs["migration_report"].read_text(encoding="utf-8"))
    migration_pool = report.get("candidate_pool") or {}
    if migration_pool.get("unique_tasks") != len(task_ids) or not migration_pool.get("membership_exact"):
        raise ValueError("migration report does not certify the exact candidate pool")

    manifest = {
        "schema": SCHEMA,
        "status": "FROZEN_CANDIDATE",
        "evidence_class": "candidate",
        "pool_id": "swesmith_v1_candidate_2999",
        "protocol_version": "v1",
        "unique_tasks": len(task_ids),
        "budget": budget,
        "budget_status": "BUDGET_MET",
        "unique_repositories": len({row["repository_id"] for row in pool_rows}),
        "task_identity": "task_id; repository_id + base_commit_full must be unique per task",
        "canonical_task_id_order": "lexicographic UTF-8 JSONL",
        "task_id_list_sha256": hashlib.sha256(canonical_ids).hexdigest(),
        "selection_seed": selection_seed,
        "legacy_tier_is_selection_key": False,
        "density_assigned": False,
        "h_metrics_assigned": False,
        "g_evidence": "COCHANGE-only, not bound at task-pool freeze",
        "inputs": files,
        "git_identity": _git_identity(root),
        "source_artifacts_modified": False,
    }
    payload_bytes = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )
    manifest["manifest_payload_sha256"] = hashlib.sha256(payload_bytes).hexdigest()
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-pool", type=Path, required=True)
    parser.add_argument("--selected-repositories", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--migration-report", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--budget", type=int, default=3000)
    parser.add_argument("--selection-seed", type=int, default=20260905)
    args = parser.parse_args(argv)
    print(json.dumps(freeze_task_pool(**vars(args)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
