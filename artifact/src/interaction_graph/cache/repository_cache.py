from __future__ import annotations

import os
import shutil
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..common.concurrency import run_workers
from ..common.failure_types import classify_error
from ..common.git_utils import GitError, run_git, verify_history
from ..common.io_utils import atomic_json, directory_bytes, free_bytes, population_hash
from ..common.repository_identity import cache_path, canonical_repository
from .cache_manifest import SCHEMA
from .failure_policy import RetryPolicy


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_population(manifest: Path) -> tuple[list[dict[str, Any]], str]:
    rows = pq.read_table(manifest).to_pylist()
    names = [canonical_repository(row["repository_id"]) for row in rows]
    if len(rows) != 64 or len(set(names)) != 64:
        raise ValueError(f"frozen manifest must contain 64 unique repositories, found {len(set(names))}")
    return sorted(rows, key=lambda row: canonical_repository(row["repository_id"])), population_hash(names)


def _storage_guard(root: Path, min_free: int, max_cache: int) -> None:
    if directory_bytes(root.parent) >= max_cache:
        raise RuntimeError("max-cache-gib guard reached")
    if free_bytes(root.parent) < min_free:
        raise RuntimeError("min-free-disk-gib guard reached")


def _base(row: dict[str, Any], target: Path, pop_hash: str) -> dict[str, Any]:
    repo = canonical_repository(row["repository_id"])
    return {"repository": repo, "canonical_repository": repo, "cache_path": target.as_posix(),
            "population_hash": pop_hash, "cache_status": "FAILED", "clone_status": "NOT_ATTEMPTED",
            "fetch_status": "NOT_ATTEMPTED", "verification_status": "NOT_ATTEMPTED",
            "head_commit": None, "head_ref": None, "cache_size_bytes": 0,
            "elapsed_seconds": 0.0, "retry_count": 0, "error_class": None,
            "error_retryable": None, "error_message": None, "verified_at": None,
            "repository_cache_eligible": False}


def cache_one(row: dict[str, Any], *, repo_root: Path, pop_hash: str, min_free: int,
              max_cache: int, refresh: bool, retries: int) -> dict[str, Any]:
    started = time.perf_counter()
    repo = canonical_repository(row["repository_id"])
    target = cache_path(repo_root / "repos", repo)
    result = _base(row, target, pop_hash)
    policy = RetryPolicy(max_attempts=retries)
    try:
        if target.exists():
            try:
                verify_history(target)
                result["cache_status"] = "REUSED"
            except Exception as exc:
                raise GitError(f"existing cache failed verification: {exc}") from exc
            if refresh:
                _storage_guard(repo_root / "repos", min_free, max_cache)
                _, used = policy.run(lambda: run_git(["remote", "update", "--prune"], cwd=target))
                result["fetch_status"] = "UPDATED"
                result["retry_count"] += used
            else:
                result["fetch_status"] = "NOT_NEEDED"
        else:
            _storage_guard(repo_root / "repos", min_free, max_cache)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + f".tmp-{os.getpid()}-{time.thread_time_ns()}")
            try:
                _, used = policy.run(lambda: run_git(["clone", "--mirror", "--no-tags",
                                                       row["fallback_clone_url"], str(temporary)], timeout=3600))
                result["retry_count"] += used
                os.replace(temporary, target)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary, ignore_errors=True)
            result["cache_status"] = "NEW"
            result["clone_status"] = "CLONED"
            result["fetch_status"] = "NOT_NEEDED"
        evidence = verify_history(target)
        result.update({"verification_status": "PASS", "head_commit": evidence["head_commit"],
                       "head_ref": evidence["head_ref"], "repository_cache_eligible": True,
                       "verified_at": _now()})
    except Exception as exc:
        failure = classify_error(str(exc))
        result.update({"error_class": failure.error_class.value, "error_retryable": failure.retryable,
                       "error_message": str(exc)[-4000:], "verification_status": "FAIL"})
    result["cache_size_bytes"] = directory_bytes(target)
    result["elapsed_seconds"] = time.perf_counter() - started
    return result


def write_manifest(path: Path, rows: list[dict[str, Any]]) -> None:
    temporary = path.with_name(path.name + ".tmp")
    pq.write_table(pa.Table.from_pylist(sorted(rows, key=lambda x: x["canonical_repository"]), schema=SCHEMA),
                   temporary, compression="zstd")
    os.replace(temporary, path)


def run(*, artifact_root: Path, manifest_path: Path, workers: int = 6,
        min_free_disk_gib: float = 20.0, max_cache_gib: float = 100.0,
        refresh: bool = False, retries: int = 3, limit: int | None = None) -> dict[str, Any]:
    repo_root = artifact_root / "interaction_graph_v1" / "repo_cache"
    repo_root.mkdir(parents=True, exist_ok=True)
    rows, pop_hash = load_population(manifest_path)
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        rows = rows[:limit]
    plan = {row["repository_id"]: row for row in pq.read_table(
        artifact_root / "data/curated/swe_smith_python_clone_plan.parquet").to_pylist()}
    work = []
    for row in rows:
        item = dict(row)
        item["fallback_clone_url"] = plan.get(row["repository_id"], {}).get("fallback_clone_url") or \
            plan.get(row["repository_id"], {}).get("primary_clone_url")
        if not item["fallback_clone_url"]:
            item["fallback_clone_url"] = f"https://github.com/{row['repository_id']}.git"
        work.append(item)
    started = time.perf_counter()
    results = run_workers(work, lambda item: cache_one(item, repo_root=repo_root, pop_hash=pop_hash,
                                                       min_free=int(min_free_disk_gib * 2**30),
                                                       max_cache=int(max_cache_gib * 2**30),
                                                       refresh=refresh, retries=retries), workers)
    results.sort(key=lambda x: x["canonical_repository"])
    write_manifest(repo_root / "cache_manifest.parquet", results)
    successes = [r for r in results if r["verification_status"] == "PASS"]
    summary = {"schema": "pact.interaction-graph-repository-cache/v1", "status": "PASS" if len(successes) == len(results) and len(results) == 64 else "PARTIAL",
               "frozen_repositories": 64, "requested_repositories": len(rows), "population_hash": pop_hash, "population_hash_method": "sha256(sorted canonical repository IDs joined by LF plus terminal LF)",
               "source_manifest_path": manifest_path.as_posix(), "workers": workers,
               "cache_success": len(successes), "cache_failed": len(results) - len(successes),
               "cache_reused": sum(r["cache_status"] == "REUSED" for r in results),
               "cache_new": sum(r["cache_status"] == "NEW" for r in results),
               "total_cache_bytes": sum(r["cache_size_bytes"] for r in results),
               "total_cache_gib": sum(r["cache_size_bytes"] for r in results) / 2**30,
               "total_runtime_seconds": time.perf_counter() - started,
               "repositories_per_minute": len(results) / max((time.perf_counter() - started) / 60, 1e-9),
               "failure_counts_by_class": dict(Counter(r["error_class"] for r in results if r["error_class"])),
               "manifest_repositories": len(results), "manifest_unique_repositories": len({r["canonical_repository"] for r in results}),
               "refresh": refresh, "min_free_disk_gib": min_free_disk_gib, "max_cache_gib": max_cache_gib,
               "downstream_extraction_started": False}
    atomic_json(repo_root / "cache_summary.json", summary)
    return summary, results
