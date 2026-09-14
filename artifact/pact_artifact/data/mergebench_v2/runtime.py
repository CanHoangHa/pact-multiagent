"""Fail-closed runtime identity, native checkout, and namespace helpers."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


_GITHUB_HOSTS = {"github.com", "www.github.com"}
_UID_LOCKS: dict[str, threading.Lock] = {}
_UID_LOCKS_GUARD = threading.Lock()
_RUNTIME_ONLY_KEYS = {
    "runtime_metadata", "run_identity", "repository_path", "source_repository_path",
    "git_root", "worktree_root", "result_path", "started_at", "finished_at",
    "resource_before", "resource_after", "pause_rss_bytes", "pause_disk_free_bytes",
}


def normalize_semantic_artifact(value: object) -> object:
    """Drop execution-only fields while preserving provenance evidence exactly."""
    if isinstance(value, dict):
        return {
            str(key): normalize_semantic_artifact(item)
            for key, item in sorted(value.items())
            if key not in _RUNTIME_ONLY_KEYS and not str(key).endswith("_seconds")
        }
    if isinstance(value, list):
        return [normalize_semantic_artifact(item) for item in value]
    return value


@dataclass(frozen=True)
class RuntimeRepository:
    path: Path
    repository_uid: str
    canonical_identity: str
    snapshot_identity: str
    source_path: Path
    hydrated: bool


def _canonical_json(value: object) -> str:
    def normalize(item: object) -> object:
        if isinstance(item, Path):
            return str(item)
        if isinstance(item, dict):
            return {str(key): normalize(item[key]) for key in sorted(item)}
        if isinstance(item, (list, tuple)):
            return [normalize(part) for part in item]
        return item

    return json.dumps(normalize(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def manifest_hash(manifest: object) -> str:
    return hashlib.sha256(_canonical_json(manifest).encode("utf-8")).hexdigest()


def effective_config_hash(config: object) -> str:
    return hashlib.sha256(_canonical_json(config).encode("utf-8")).hexdigest()


def _split_remote(value: str, default_host: str) -> tuple[str, str]:
    raw = str(value).strip()
    if not raw:
        raise ValueError("repository identity cannot be empty")
    if "://" in raw:
        parsed = urlparse(raw)
        host = parsed.hostname or ""
        path = parsed.path
    elif raw.startswith("git@") and ":" in raw:
        host, path = raw[4:].split(":", 1)
    elif raw.count("/") >= 2 and ":" not in raw.split("/", 1)[0]:
        host, path = raw.split("/", 1)
    else:
        host, path = default_host, raw
    host = host.strip().lower().rstrip(".")
    path = path.strip().strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [part for part in path.split("/") if part]
    if len(parts) != 2 or not all(parts) or not host:
        raise ValueError(f"invalid Git remote identity: {value!r}")
    if host in _GITHUB_HOSTS:
        parts = [part.lower() for part in parts]
        host = "github.com"
    return host, "/".join(parts)


def canonical_remote_identity(value: str, default_host: str = "github.com") -> str:
    host, path = _split_remote(value, default_host)
    return f"{host}/{path}"


def repository_uid(repository: str, remote: str | None = None) -> str:
    identity = canonical_remote_identity(remote or repository)
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


def _run_git(repo: Path, args: list[str], timeout_seconds: int) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return 124, str(exc.stdout or "")[-2_000:]
    return completed.returncode, completed.stdout[-20_000:]


def _is_git_repository(path: Path, timeout_seconds: int) -> bool:
    if not path.is_dir():
        return False
    code, output = _run_git(path, ["rev-parse", "--git-dir"], timeout_seconds)
    return code == 0 and bool(output.strip())


def git_remote_identity(path: Path, timeout_seconds: int) -> str | None:
    code, output = _run_git(path, ["config", "--get", "remote.origin.url"], timeout_seconds)
    if code != 0 or not output.strip():
        return None
    try:
        return canonical_remote_identity(output.strip())
    except ValueError:
        return None


def git_remote_url(path: Path, timeout_seconds: int) -> str | None:
    code, output = _run_git(path, ["config", "--get", "remote.origin.url"], timeout_seconds)
    return output.strip() if code == 0 and output.strip() else None


def repository_snapshot_identity(repo: Path, timeout_seconds: int) -> str:
    if not _is_git_repository(Path(repo), timeout_seconds):
        raise ValueError(f"not a valid Git repository: {repo}")
    records: dict[str, str] = {}
    for key, args in (
        ("object_format", ["rev-parse", "--show-object-format"]),
        ("head", ["rev-parse", "--verify", "HEAD"]),
        ("refs", ["for-each-ref", "--format=%(refname) %(objectname)"]),
    ):
        code, output = _run_git(Path(repo), args, timeout_seconds)
        if code != 0 and key != "head":
            raise ValueError(f"snapshot identity query failed for {repo}: {output[-500:]}")
        records[key] = "\n".join(sorted(output.splitlines()))
    return hashlib.sha256(_canonical_json(records).encode("utf-8")).hexdigest()


def worktree_path(worktree_root: Path, repository_uid: str, merge_index: int, merge_sha: str) -> Path:
    if not repository_uid or Path(repository_uid).name != repository_uid:
        raise ValueError("repository_uid must be a single path-safe component")
    if merge_index < 0:
        raise ValueError("merge_index must be non-negative")
    prefix = str(merge_sha).strip()[:12]
    if not prefix or any(char not in "0123456789abcdefABCDEF" for char in prefix):
        raise ValueError("merge_sha must contain hexadecimal characters")
    return Path(worktree_root).expanduser().resolve() / repository_uid / f"{merge_index:04d}_{prefix}"


def _validate_runtime_target(
    target: Path,
    *,
    expected_uid: str,
    expected_remote: str | None,
    required_snapshot: str | None,
    timeout_seconds: int,
) -> str:
    if not _is_git_repository(target, timeout_seconds):
        raise ValueError(f"native Git runtime is invalid: {target}")
    actual_remote = git_remote_identity(target, timeout_seconds)
    if expected_remote and actual_remote != expected_remote:
        raise ValueError(
            f"native Git runtime identity mismatch for {expected_uid}: expected {expected_remote!r}, got {actual_remote!r}"
        )
    actual_snapshot = repository_snapshot_identity(target, timeout_seconds)
    if required_snapshot and actual_snapshot != required_snapshot:
        raise ValueError(
            f"native Git runtime snapshot mismatch for {expected_uid}: expected {required_snapshot}, got {actual_snapshot}"
        )
    return actual_snapshot


def _uid_lock(uid: str) -> threading.Lock:
    with _UID_LOCKS_GUARD:
        return _UID_LOCKS.setdefault(uid, threading.Lock())


def _process_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


@contextmanager
def _exclusive_hydration_lock(root: Path, uid: str):
    lock_path = root / f".{uid}.hydrate.lock"
    try:
        lock_path.mkdir()
    except FileExistsError:
        owner_file = lock_path / "pid"
        try:
            owner_pid = int(owner_file.read_text(encoding="ascii"))
        except (OSError, ValueError):
            owner_pid = -1
        if owner_pid > 0 and _process_alive(owner_pid):
            raise ValueError(f"native Git hydration already active for repository UID {uid}")
        shutil.rmtree(lock_path, ignore_errors=True)
        lock_path.mkdir()
    try:
        (lock_path / "pid").write_text(str(os.getpid()), encoding="ascii")
        yield
    finally:
        shutil.rmtree(lock_path, ignore_errors=True)


def resolve_runtime_repository(
    source_repo: Path,
    repository: str,
    *,
    git_root: Path | None,
    required_snapshot: str | None,
    timeout_seconds: int,
) -> RuntimeRepository:
    source = Path(source_repo).expanduser().resolve()
    if not _is_git_repository(source, timeout_seconds):
        raise ValueError(f"manifest repository is not a valid Git checkout: {source}")
    source_remote = git_remote_identity(source, timeout_seconds)
    canonical_identity = canonical_remote_identity(source_remote or repository)
    uid = repository_uid(repository, source_remote)
    expected_remote = source_remote
    source_snapshot = repository_snapshot_identity(source, timeout_seconds)
    expected_snapshot = required_snapshot or source_snapshot
    if required_snapshot and source_snapshot != required_snapshot:
        raise ValueError(f"manifest source snapshot mismatch for {repository}: {source}")
    if git_root is None:
        _validate_runtime_target(
            source,
            expected_uid=uid,
            expected_remote=expected_remote,
            required_snapshot=expected_snapshot,
            timeout_seconds=timeout_seconds,
        )
        return RuntimeRepository(source, uid, canonical_identity, expected_snapshot, source, False)

    root = Path(git_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / uid
    with _uid_lock(uid):
        with _exclusive_hydration_lock(root, uid):
            cleanup_partial_runtime_directories(root, uid)
            if target.exists():
                snapshot = _validate_runtime_target(
                    target,
                    expected_uid=uid,
                    expected_remote=expected_remote,
                    required_snapshot=expected_snapshot,
                    timeout_seconds=timeout_seconds,
                )
                return RuntimeRepository(target, uid, canonical_identity, snapshot, source, False)

            partial = root / f".{uid}.partial-{uuid.uuid4().hex}"
            try:
                if os.name == "nt":
                    # Copy only Git's administrative store.  A full tree copy can
                    # traverse WSL-created symlinks that Windows cannot access.
                    shutil.copytree(source / ".git", partial / ".git", symlinks=True)
                    reset = subprocess.run(
                        ["git", "-C", str(partial), "reset", "--hard", "HEAD"],
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=timeout_seconds,
                        check=False,
                    )
                    if reset.returncode != 0:
                        raise ValueError(f"native Git worktree hydration failed: {reset.stderr[-1000:]}")
                else:
                    shutil.copytree(source, partial, symlinks=True)
                snapshot = _validate_runtime_target(
                    partial,
                    expected_uid=uid,
                    expected_remote=expected_remote,
                    required_snapshot=expected_snapshot,
                    timeout_seconds=timeout_seconds,
                )
                os.replace(partial, target)
                return RuntimeRepository(target, uid, canonical_identity, snapshot, source, True)
            except Exception:
                if partial.exists():
                    shutil.rmtree(partial, ignore_errors=True)
                raise


def cleanup_partial_runtime_directories(git_root: Path, repository_uid_value: str) -> list[str]:
    """Remove only abandoned partial directories for one UID namespace."""
    root = Path(git_root).expanduser().resolve()
    if not root.exists():
        return []
    removed: list[str] = []
    prefix = f".{repository_uid_value}.partial-"
    for candidate in root.iterdir():
        if candidate.name.startswith(prefix) and candidate.is_dir():
            shutil.rmtree(candidate, ignore_errors=False)
            removed.append(str(candidate))
    return sorted(removed)


def cleanup_orphan_worktrees(
    repo: Path,
    worktree_root: Path,
    repository_uid_value: str,
    *,
    run_id: str,
    timeout_seconds: int,
    expected_paths: list[Path] | None = None,
) -> dict:
    """Remove only registered/current-run worktrees in one UID namespace."""
    namespace = Path(worktree_root).expanduser().resolve() / repository_uid_value
    expected = {Path(path).expanduser().resolve() for path in (expected_paths or [])}
    for path in expected:
        if namespace not in path.parents:
            raise ValueError(f"orphan cleanup path is outside repository namespace: {path}")
    code, output = _run_git(Path(repo), ["worktree", "list", "--porcelain"], timeout_seconds)
    if code != 0:
        raise ValueError(f"cannot inspect worktrees for cleanup: {output[-500:]}")
    registered = {
        Path(line[9:]).expanduser().resolve()
        for line in output.splitlines()
        if line.startswith("worktree ")
    }
    removed: list[str] = []
    for candidate in sorted(expected):
        if candidate not in registered and not candidate.exists():
            continue
        if candidate in registered:
            _run_git(candidate, ["merge", "--abort"], timeout_seconds)
            remove_code, remove_output = _run_git(
                Path(repo), ["worktree", "remove", "--force", str(candidate)], timeout_seconds
            )
            if remove_code != 0:
                raise ValueError(f"orphan worktree removal failed for {candidate}: {remove_output[-500:]}")
        elif candidate.exists():
            shutil.rmtree(candidate, ignore_errors=False)
        removed.append(str(candidate))
    return {"run_id": run_id, "namespace": str(namespace), "removed": removed}
