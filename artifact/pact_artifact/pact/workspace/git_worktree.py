import asyncio
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from time import perf_counter, time

from pact_artifact.pact.core.workspace import Workspace, WorkspaceEvent, WorkspaceWriteResult


Snapshot = dict[str, str]
Diff = dict[str, tuple[str | None, str | None]]


@dataclass(frozen=True)
class WorktreeMergeConflict:
    agent_id: int
    paths: tuple[str, ...]
    worktree_path: Path


@dataclass(frozen=True)
class WorktreeMergeRecord:
    agent_id: int
    status: str
    started_at: float
    duration_ms: float
    commit: str | None
    changed_paths: tuple[str, ...]


@dataclass(frozen=True)
class WorktreeFinalizeResult:
    snapshot: Snapshot
    merge_order: tuple[int, ...]
    merged_agents: tuple[int, ...]
    merges: tuple[WorktreeMergeRecord, ...]
    conflict: WorktreeMergeConflict | None


class GitWorktreeWorkspace(Workspace):
    """Give each agent an isolated detached worktree and merge by agent ID."""

    def __init__(
        self,
        root: str | Path,
        *,
        base_commit: str,
        worktree_root: str | Path | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise ValueError(f"workspace root must be a directory: {root}")
        self.base_commit = base_commit
        self.worktree_root = Path(
            worktree_root or self.root.parent / f"{self.root.name}-worktrees"
        ).resolve()
        if self.worktree_root.is_relative_to(self.root):
            raise ValueError("worktree root must be outside the source repository")
        git_root = Path(self._git("rev-parse", "--show-toplevel")).resolve()
        if git_root != self.root:
            raise ValueError("workspace root must be the Git repository root")
        if self._git("rev-parse", "HEAD") != self._git("rev-parse", base_commit):
            raise ValueError("workspace HEAD must match base_commit")
        if self._git("status", "--porcelain"):
            raise ValueError("workspace repository must be clean")

        self.worktree_root.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self._agent_roots: dict[int, Path] = {}
        self._observed_hashes: dict[tuple[int, str], str] = {}
        self._initial_snapshot = self._capture_snapshot(self.root)
        self._final_result: WorktreeFinalizeResult | None = None

    def _git(
        self,
        *args: str,
        cwd: Path | None = None,
        check: bool = True,
        env: dict[str, str] | None = None,
    ) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd or self.root,
            check=check,
            capture_output=True,
            text=True,
            env=env,
        )
        return result.stdout.strip()

    def _agent_root(self, agent_id: int) -> Path:
        if agent_id < 0:
            raise ValueError("agent_id must be non-negative")
        if self._final_result is not None:
            raise RuntimeError("workspace is already finalized")
        if agent_id not in self._agent_roots:
            target = self.worktree_root / f"agent-{agent_id}"
            self._git("worktree", "add", "--detach", "-q", str(target), self.base_commit)
            self._agent_roots[agent_id] = target
        return self._agent_roots[agent_id]

    @staticmethod
    def _resolve(root: Path, path: str) -> Path:
        relative = Path(path)
        if relative.is_absolute():
            raise ValueError(f"path escapes workspace: {path}")
        if any(part.casefold() == ".git" for part in relative.parts):
            raise ValueError(f"path targets Git metadata: {path}")
        target = (root / relative).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"path escapes workspace: {path}")
        current = root
        for part in relative.parts:
            current /= part
            if current.is_symlink():
                raise ValueError(f"symlinks are not supported: {path}")
        return target

    @staticmethod
    def _capture_snapshot(root: Path) -> Snapshot:
        paths = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            check=True,
            capture_output=True,
        ).stdout.split(b"\0")
        snapshot: Snapshot = {}
        for raw_path in sorted(path for path in paths if path):
            relative = raw_path.decode("utf-8", errors="surrogateescape")
            path = root / relative
            if path.is_symlink() or not path.is_file():
                continue
            snapshot[relative] = sha256(path.read_bytes()).hexdigest()
        return snapshot

    async def read_text(self, agent_id: int, path: str) -> str:
        async with self._lock:
            root = self._agent_root(agent_id)
            target = self._resolve(root, path)
            content = target.read_text(encoding="utf-8")
            key = target.relative_to(root).as_posix()
            self._observed_hashes[(agent_id, key)] = sha256(
                content.encode()
            ).hexdigest()
            return content

    async def write_text(
        self, agent_id: int, path: str, content: str
    ) -> WorkspaceWriteResult:
        async with self._lock:
            root = self._agent_root(agent_id)
            target = self._resolve(root, path)
            key = target.relative_to(root).as_posix()
            observed_hash = self._observed_hashes.get((agent_id, key))
            current_hash = (
                sha256(target.read_bytes()).hexdigest() if target.exists() else None
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            self._observed_hashes[(agent_id, key)] = sha256(
                content.encode()
            ).hexdigest()
            return WorkspaceWriteResult(
                conflict=observed_hash is not None and observed_hash != current_hash,
                observed_hash=observed_hash,
                current_hash=current_hash,
            )

    async def snapshot(self, agent_id: int) -> Snapshot:
        async with self._lock:
            return self._capture_snapshot(self._agent_root(agent_id))

    async def diff(self, agent_id: int) -> Diff:
        current = await self.snapshot(agent_id)
        paths = self._initial_snapshot.keys() | current.keys()
        return {
            path: (self._initial_snapshot.get(path), current.get(path))
            for path in sorted(paths)
            if self._initial_snapshot.get(path) != current.get(path)
        }

    async def finalize(self) -> WorktreeFinalizeResult:
        async with self._lock:
            if self._final_result is not None:
                return self._final_result

            merge_order = tuple(sorted(self._agent_roots))
            merged: list[int] = []
            merge_records: list[WorktreeMergeRecord] = []
            conflict: WorktreeMergeConflict | None = None
            commit_env = {
                **os.environ,
                "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+00:00",
                "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+00:00",
                "GIT_AUTHOR_NAME": "PACT Worktree",
                "GIT_AUTHOR_EMAIL": "worktree@example.invalid",
                "GIT_COMMITTER_NAME": "PACT Worktree",
                "GIT_COMMITTER_EMAIL": "worktree@example.invalid",
            }
            for agent_id in merge_order:
                started_at = time()
                started = perf_counter()
                agent_root = self._agent_roots[agent_id]
                current = self._capture_snapshot(agent_root)
                changed_paths = tuple(
                    path
                    for path in sorted(self._initial_snapshot.keys() | current.keys())
                    if self._initial_snapshot.get(path) != current.get(path)
                )
                self._git("add", "-A", cwd=agent_root)
                if not self._git("status", "--porcelain", cwd=agent_root):
                    merged.append(agent_id)
                    self._git("worktree", "remove", str(agent_root))
                    merge_records.append(
                        WorktreeMergeRecord(
                            agent_id,
                            "no_changes",
                            started_at,
                            (perf_counter() - started) * 1000,
                            None,
                            changed_paths,
                        )
                    )
                    continue
                self._git(
                    "commit",
                    "-q",
                    "-m",
                    f"PACT worktree agent {agent_id}",
                    cwd=agent_root,
                    env=commit_env,
                )
                commit = self._git("rev-parse", "HEAD", cwd=agent_root)
                merge = subprocess.run(
                    ["git", "merge", "--no-ff", "--no-edit", commit],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    env=commit_env,
                )
                if merge.returncode:
                    paths = tuple(
                        self._git("diff", "--name-only", "--diff-filter=U").splitlines()
                    )
                    merge_in_progress = subprocess.run(
                        ["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                        cwd=self.root,
                        capture_output=True,
                    ).returncode == 0
                    if merge_in_progress:
                        self._git("merge", "--abort")
                    if not paths:
                        raise RuntimeError(f"git merge failed: {merge.stderr.strip()}")
                    conflict = WorktreeMergeConflict(agent_id, paths, agent_root)
                    merge_records.append(
                        WorktreeMergeRecord(
                            agent_id,
                            "conflict",
                            started_at,
                            (perf_counter() - started) * 1000,
                            commit,
                            changed_paths,
                        )
                    )
                    break
                merged.append(agent_id)
                self._git("worktree", "remove", str(agent_root))
                merge_records.append(
                    WorktreeMergeRecord(
                        agent_id,
                        "merged",
                        started_at,
                        (perf_counter() - started) * 1000,
                        commit,
                        changed_paths,
                    )
                )

            self._final_result = WorktreeFinalizeResult(
                snapshot=self._capture_snapshot(self.root),
                merge_order=merge_order,
                merged_agents=tuple(merged),
                merges=tuple(merge_records),
                conflict=conflict,
            )
            return self._final_result

    def finalization_events(
        self, final_state: WorktreeFinalizeResult
    ) -> tuple[WorkspaceEvent, ...]:
        events: list[WorkspaceEvent] = []
        for merge in final_state.merges:
            metadata = {
                "workspace": "worktree",
                "status": merge.status,
                "commit": merge.commit,
                "changed_paths": list(merge.changed_paths),
            }
            events.append(
                WorkspaceEvent(
                    "merge_started",
                    timestamp=merge.started_at,
                    agent_id=merge.agent_id,
                    resource_type="git",
                    resource_id=f"agent-{merge.agent_id}",
                    metadata=metadata,
                )
            )
            finished_at = merge.started_at + merge.duration_ms / 1000
            if merge.status == "conflict":
                assert final_state.conflict is not None
                events.append(
                    WorkspaceEvent(
                        "merge_conflict",
                        timestamp=finished_at,
                        agent_id=merge.agent_id,
                        resource_type="git",
                        resource_id=f"agent-{merge.agent_id}",
                        duration_ms=merge.duration_ms,
                        metadata={
                            **metadata,
                            "paths": list(final_state.conflict.paths),
                        },
                        fatal=True,
                    )
                )
            events.append(
                WorkspaceEvent(
                    "merge_finished",
                    timestamp=finished_at,
                    agent_id=merge.agent_id,
                    resource_type="git",
                    resource_id=f"agent-{merge.agent_id}",
                    duration_ms=merge.duration_ms,
                    metadata={**metadata, "success": merge.status != "conflict"},
                    fatal=merge.status == "conflict",
                )
            )
        return tuple(events)

    async def cleanup(self) -> None:
        """Remove retained worktrees; safe to call more than once."""
        async with self._lock:
            for path in self._agent_roots.values():
                if path.exists():
                    self._git("worktree", "remove", "--force", str(path))
            self._git("worktree", "prune")
