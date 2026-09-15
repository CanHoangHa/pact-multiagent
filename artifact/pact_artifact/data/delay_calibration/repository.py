from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import WorkloadSpec


@dataclass(frozen=True)
class ResolvedRepository:
    source_path: Path
    execution_path: Path
    source_kind: str
    repository_id: str
    expected_revision: str
    resolved_revision: str | None
    materialized: bool


def _git(source: Path, *arguments: str, timeout: float = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(source), *arguments],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _source_path(workload: WorkloadSpec) -> Path:
    return Path(workload.repository_locator or workload.repository_path).expanduser().resolve()


def _git_kind(source: Path) -> str | None:
    try:
        bare = _git(source, "rev-parse", "--is-bare-repository", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if bare.returncode != 0:
        return None
    return "bare_cache" if bare.stdout.strip().lower() == "true" else "working_tree"


def preflight_repository(workload: WorkloadSpec) -> dict[str, Any]:
    """Validate a locator without mutating it or creating a shared worktree."""
    source = _source_path(workload)
    result: dict[str, Any] = {
        "valid": False,
        "repository_id": workload.repository_id,
        "source_path": str(source),
        "locator_mode": workload.locator_mode,
        "expected_revision": workload.repository_commit,
    }
    if not source.is_dir():
        result["reason"] = f"repository_path/repository locator does not exist: {source}"
        return result
    kind = _git_kind(source)
    if kind is None:
        result["reason"] = "repository locator is not a Git checkout/repository"
        return result
    result["source_kind"] = kind
    if workload.locator_mode in {"bare_cache", "mirror"} and kind != "bare_cache":
        result["reason"] = f"locator_mode={workload.locator_mode} requires a bare Git cache"
        return result
    identity_token = workload.repository_id.replace("/", "__").lower()
    cache_token = source.name.removesuffix(".git").lower()
    identity_verified = kind != "bare_cache" or cache_token == identity_token
    if not identity_verified:
        result["reason"] = f"repository identity mismatch: expected cache name {identity_token}, got {cache_token}"
        return result
    try:
        revision = _git(source, "cat-file", "-e", workload.repository_commit, timeout=10)
        object_type = _git(source, "cat-file", "-t", workload.repository_commit, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        result["reason"] = f"cannot inspect repository revision: {type(exc).__name__}"
        return result
    if revision.returncode != 0 or object_type.stdout.strip() != "commit":
        result["reason"] = f"expected base revision is unavailable: {workload.repository_commit}"
        return result
    result.update({"identity_verified": identity_verified, "revision_materializable": True, "materialization_mode": "clone_local", "valid": True})
    return result


def materialize_repository(workload: WorkloadSpec, request_root: Path) -> ResolvedRepository:
    """Create an isolated repository copy for one request.

    Bare/mirror caches are never used as execution worktrees. A local clone is
    created beneath the request directory and pinned to the manifest revision.
    """
    request_root = Path(request_root).expanduser().resolve()
    source = _source_path(workload)
    preflight = preflight_repository(workload)
    if not preflight["valid"]:
        if workload.workspace_mode == "request_directory" and source.is_dir():
            workdir = request_root / "workdir"
            workdir.mkdir(parents=True, exist_ok=False)
            return ResolvedRepository(source, workdir, "non_git_directory", workload.repository_id, workload.repository_commit, None, False)
        raise ValueError(f"{workload.workload_id}: {preflight.get('reason', 'invalid repository locator')}")
    repository_root = request_root / "repository"
    if repository_root.exists():
        raise ValueError(f"repository materialization path already exists: {repository_root}")
    request_root.mkdir(parents=True, exist_ok=True)
    cloned = subprocess.run(
        ["git", "clone", "--no-local", "--no-hardlinks", str(source), str(repository_root)],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=120,
        check=False,
    )
    if cloned.returncode != 0:
        raise ValueError(f"git clone failed for {workload.repository_id}: {cloned.stderr[-1000:]}")
    checkout = _git(repository_root, "checkout", "--detach", workload.repository_commit, timeout=60)
    if checkout.returncode != 0:
        raise ValueError(f"base revision checkout failed for {workload.repository_id}: {checkout.stderr[-1000:]}")
    observed = _git(repository_root, "rev-parse", "HEAD", timeout=10).stdout.strip()
    if observed != workload.repository_commit:
        raise ValueError(f"materialized revision mismatch: expected {workload.repository_commit}, got {observed}")
    return ResolvedRepository(source, repository_root, preflight["source_kind"], workload.repository_id, workload.repository_commit, observed, True)
