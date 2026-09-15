from __future__ import annotations

import argparse
import os
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json
from ..maintenance.clone_repositories import (
    PRINT_LOCK,
    directory_bytes,
    guarded_remove,
    license_files,
    run_git,
    safe_directory_name,
)

ORIGINAL_CLONE_VERSION = "pact.original-full-clone/v1"
RESULT_SCHEMA = pa.schema([
    ("repository_id", pa.string()), ("repo_source", pa.string()),
    ("clone_url", pa.string()), ("local_path", pa.string()),
    ("short_commit", pa.string()), ("full_commit", pa.string()),
    ("status", pa.string()), ("error", pa.string()),
    ("history_commit_count", pa.int64()), ("git_directory_bytes", pa.int64()),
    ("license_files", pa.list_(pa.string())), ("checked_out_detached", pa.bool_()),
    ("completed_at", pa.string()), ("clone_version", pa.string()),
])


def clone_original(row: dict[str, Any], root: Path, min_free_bytes: int) -> dict[str, Any]:
    destination = root / safe_directory_name(row["repository_id"])
    partial = destination.with_name(destination.name + ".partial")
    url = row["fallback_clone_url"]
    try:
        if shutil.disk_usage(root).free < min_free_bytes:
            raise RuntimeError("free_space_below_safety_floor")
        if not (destination / ".git").is_dir():
            guarded_remove(partial, root)
            try:
                run_git(["clone", "--no-checkout", "--origin", "origin", url, str(partial)])
                os.replace(partial, destination)
            except Exception:
                guarded_remove(partial, root)
                raise
        run_git(["config", "core.longpaths", "true"], cwd=destination)
        full_commit = run_git(["rev-parse", f"{row['short_commit']}^{{commit}}"], cwd=destination)
        run_git(["checkout", "--detach", "--force", full_commit], cwd=destination)
        observed = run_git(["rev-parse", "HEAD"], cwd=destination)
        if observed != full_commit:
            raise RuntimeError(f"checkout verification mismatch: {observed} != {full_commit}")
        result = {
            "repository_id": row["repository_id"], "repo_source": row["repo_source"],
            "clone_url": url, "local_path": destination.as_posix(),
            "short_commit": row["short_commit"], "full_commit": full_commit,
            "status": "resolved_and_checked_out", "error": None,
            "history_commit_count": int(run_git(["rev-list", "--count", "--all"], cwd=destination)),
            "git_directory_bytes": directory_bytes(destination / ".git"),
            "license_files": license_files(destination), "checked_out_detached": True,
            "completed_at": utc_now(), "clone_version": ORIGINAL_CLONE_VERSION,
        }
    except Exception as exc:
        result = {
            "repository_id": row["repository_id"], "repo_source": row["repo_source"],
            "clone_url": url, "local_path": destination.as_posix(),
            "short_commit": row["short_commit"], "full_commit": None,
            "status": "failed", "error": str(exc), "history_commit_count": None,
            "git_directory_bytes": directory_bytes(destination / ".git") if (destination / ".git").is_dir() else None,
            "license_files": [], "checked_out_detached": False,
            "completed_at": utc_now(), "clone_version": ORIGINAL_CLONE_VERSION,
        }
    with PRINT_LOCK:
        print(
            f"[{result['status']}] {row['repository_id']} "
            f"{result.get('full_commit') or result.get('error')}", flush=True,
        )
    return result


def clone_all(
    plan_path: Path, root: Path, metadata_root: Path,
    *, workers: int = 3, min_free_gib: int = 20,
) -> Path:
    plan = pq.read_table(plan_path).to_pylist()
    root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)
    floor = min_free_gib * 1024**3
    results = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(clone_original, row, root, floor): row for row in plan}
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda row: row["repository_id"])
    results_path = metadata_root / "resolved_python_original_repositories.parquet"
    pq.write_table(pa.Table.from_pylist(results, schema=RESULT_SCHEMA), results_path, compression="zstd")
    successful = [row for row in results if row["status"] == "resolved_and_checked_out"]
    manifest = {
        "schema": "pact.clone-manifest/v1", "clone_version": ORIGINAL_CLONE_VERSION,
        "generated_at": utc_now(), "plan_path": plan_path.as_posix(),
        "plan_sha256": sha256_file(plan_path),
        "clone_mode": "original repository; full history; no depth; no blob filter",
        "checkout_mode": "detached at resolved full commit", "workers": workers,
        "free_space_safety_floor_gib": min_free_gib, "requested": len(plan),
        "successful": len(successful), "failed": len(results) - len(successful),
        "results_path": results_path.as_posix(), "results_sha256": sha256_file(results_path),
        "total_git_bytes": sum(row["git_directory_bytes"] or 0 for row in successful),
        "failures": [
            {"repository_id": row["repository_id"], "short_commit": row["short_commit"],
             "error": row["error"]}
            for row in results if row["status"] == "failed"
        ],
        "note": "SWE-Smith mirrors are not accepted as Git-history sources because they squash the original base history.",
    }
    output = metadata_root / "clone_original_manifest.json"
    write_json(output, manifest)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Full-clone original Python SWE-Smith repositories")
    parser.add_argument("--plan", type=Path, default=Path("data/curated/swe_smith_python_clone_plan.parquet"))
    parser.add_argument("--repositories-root", type=Path, default=Path("data/repos/python_original"))
    parser.add_argument("--metadata-root", type=Path, default=Path("data/metadata"))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--min-free-gib", type=int, default=20)
    args = parser.parse_args()
    print(clone_all(
        args.plan, args.repositories_root, args.metadata_root,
        workers=args.workers, min_free_gib=args.min_free_gib,
    ))


if __name__ == "__main__":
    main()
