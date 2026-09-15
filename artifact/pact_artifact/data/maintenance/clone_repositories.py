from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json

CLONE_VERSION = "pact.full-clone/v1"
PRINT_LOCK = threading.Lock()

RESULT_SCHEMA = pa.schema([
    ("repository_id", pa.string()), ("repo_source", pa.string()),
    ("clone_url", pa.string()), ("clone_source", pa.string()),
    ("local_path", pa.string()), ("short_commit", pa.string()),
    ("full_commit", pa.string()), ("status", pa.string()),
    ("error", pa.string()), ("history_commit_count", pa.int64()),
    ("git_directory_bytes", pa.int64()), ("license_files", pa.list_(pa.string())),
    ("checked_out_detached", pa.bool_()), ("completed_at", pa.string()),
    ("clone_version", pa.string()),
])


def safe_directory_name(repo_source: str) -> str:
    value = repo_source.replace("/", "___")
    return re.sub(r"[^A-Za-z0-9_.-]", "_", value)


def run_git(arguments: list[str], *, cwd: Path | None = None, timeout: int = 3600) -> str:
    process = subprocess.run(
        ["git", *arguments], cwd=cwd, text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False,
    )
    if process.returncode:
        detail = process.stderr.strip() or process.stdout.strip()
        raise RuntimeError(f"git {' '.join(arguments[:3])} failed: {detail[-2000:]}")
    return process.stdout.strip()


def directory_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def license_files(path: Path) -> list[str]:
    patterns = ("LICENSE*", "COPYING*", "NOTICE*")
    return sorted({item.name for pattern in patterns for item in path.glob(pattern) if item.is_file()})


def guarded_remove(path: Path, root: Path) -> None:
    resolved_root = root.resolve()
    resolved = path.resolve()
    if resolved.parent != resolved_root or not path.name.endswith(".partial"):
        raise RuntimeError(f"Refusing to remove unguarded path: {resolved}")
    if path.exists():
        shutil.rmtree(path, onerror=_remove_readonly)


def _remove_readonly(function, path: str, error_info) -> None:
    """Retry removal after clearing Git's readonly bit on Windows pack files."""

    error = error_info[1]
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def clone_one(row: dict[str, Any], root: Path, min_free_bytes: int) -> dict[str, Any]:
    destination = root / safe_directory_name(row["repo_source"])
    partial = destination.with_name(destination.name + ".partial")
    selected_url = row["primary_clone_url"]
    selected_source = "swesmith_mirror"
    error: str | None = None
    try:
        if shutil.disk_usage(root).free < min_free_bytes:
            raise RuntimeError("free_space_below_safety_floor")
        if not (destination / ".git").is_dir():
            guarded_remove(partial, root)
            attempts = [
                (row["primary_clone_url"], "swesmith_mirror"),
                (row["fallback_clone_url"], "original_repository"),
            ]
            failures = []
            for url, source in attempts:
                try:
                    run_git(["clone", "--no-checkout", "--origin", "origin", url, str(partial)])
                    selected_url, selected_source = url, source
                    os.replace(partial, destination)
                    break
                except Exception as exc:
                    failures.append(f"{source}: {exc}")
                    guarded_remove(partial, root)
            else:
                raise RuntimeError(" | ".join(failures))
        else:
            selected_url = run_git(["remote", "get-url", "origin"], cwd=destination)
            selected_source = "existing_checkout"

        run_git(["config", "core.longpaths", "true"], cwd=destination)
        full_commit = run_git(["rev-parse", f"{row['short_commit']}^{{commit}}"], cwd=destination)
        run_git(["checkout", "--detach", "--force", full_commit], cwd=destination)
        observed = run_git(["rev-parse", "HEAD"], cwd=destination)
        if observed != full_commit:
            raise RuntimeError(f"checkout verification mismatch: {observed} != {full_commit}")
        history_count = int(run_git(["rev-list", "--count", "--all"], cwd=destination))
        status = "resolved_and_checked_out"
        result = {
            "repository_id": row["repository_id"], "repo_source": row["repo_source"],
            "clone_url": selected_url, "clone_source": selected_source,
            "local_path": destination.as_posix(), "short_commit": row["short_commit"],
            "full_commit": full_commit, "status": status, "error": None,
            "history_commit_count": history_count,
            "git_directory_bytes": directory_bytes(destination / ".git"),
            "license_files": license_files(destination), "checked_out_detached": True,
            "completed_at": utc_now(), "clone_version": CLONE_VERSION,
        }
    except Exception as exc:
        error = str(exc)
        result = {
            "repository_id": row["repository_id"], "repo_source": row["repo_source"],
            "clone_url": selected_url, "clone_source": selected_source,
            "local_path": destination.as_posix(), "short_commit": row["short_commit"],
            "full_commit": None, "status": "failed", "error": error,
            "history_commit_count": None, "git_directory_bytes": None,
            "license_files": [], "checked_out_detached": False,
            "completed_at": utc_now(), "clone_version": CLONE_VERSION,
        }
    with PRINT_LOCK:
        print(f"[{result['status']}] {row['repository_id']} {result.get('full_commit') or error}", flush=True)
    return result


def clone_all(
    plan_path: Path, repositories_root: Path, metadata_root: Path,
    *, workers: int = 3, min_free_gib: int = 20,
) -> Path:
    plan = pq.read_table(plan_path).to_pylist()
    repositories_root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)
    min_free_bytes = min_free_gib * 1024**3
    results = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(clone_one, row, repositories_root, min_free_bytes): row
            for row in plan if row["clone_required"]
        }
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda row: row["repository_id"])
    results_path = metadata_root / "resolved_python_repositories.parquet"
    pq.write_table(pa.Table.from_pylist(results, schema=RESULT_SCHEMA), results_path, compression="zstd")
    successful = [row for row in results if row["status"] == "resolved_and_checked_out"]
    manifest = {
        "schema": "pact.clone-manifest/v1", "clone_version": CLONE_VERSION,
        "generated_at": utc_now(), "plan_path": plan_path.as_posix(),
        "plan_sha256": sha256_file(plan_path), "clone_mode": "full history; no depth; no blob filter",
        "checkout_mode": "detached at resolved full commit", "workers": workers,
        "free_space_safety_floor_gib": min_free_gib, "requested": len(plan),
        "successful": len(successful), "failed": len(results) - len(successful),
        "results_path": results_path.as_posix(), "results_sha256": sha256_file(results_path),
        "total_git_bytes": sum(row["git_directory_bytes"] or 0 for row in successful),
        "failures": [
            {"repository_id": row["repository_id"], "error": row["error"]}
            for row in results if row["status"] == "failed"
        ],
    }
    manifest_path = metadata_root / "clone_manifest.json"
    write_json(manifest_path, manifest)
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Full-clone Python SWE-Smith repositories and resolve SHAs")
    parser.add_argument("--plan", type=Path, default=Path("data/curated/swe_smith_python_clone_plan.parquet"))
    parser.add_argument("--repositories-root", type=Path, default=Path("data/repos/python"))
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

