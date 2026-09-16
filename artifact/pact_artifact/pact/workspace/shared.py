import asyncio
from hashlib import sha256
from pathlib import Path

from pact_artifact.pact.core.workspace import Workspace, WorkspaceWriteResult


Snapshot = dict[str, str]
Diff = dict[str, tuple[str | None, str | None]]


class SharedWorkspace(Workspace):
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise ValueError(f"workspace root must be a directory: {root}")
        self._lock = asyncio.Lock()
        self._observed_hashes: dict[tuple[int, str], str] = {}
        self._initial_snapshot = self._capture_snapshot()

    def _resolve(self, path: str) -> Path:
        relative = Path(path)
        if relative.is_absolute():
            raise ValueError(f"path escapes workspace: {path}")
        candidate = self.root / relative
        target = candidate.resolve()
        if not target.is_relative_to(self.root):
            raise ValueError(f"path escapes workspace: {path}")
        current = self.root
        for part in relative.parts:
            current /= part
            if current.is_symlink():
                raise ValueError(f"symlinks are not supported: {path}")
        return target

    def _capture_snapshot(self) -> Snapshot:
        # ponytail: O(repository size); replace with Git tree IDs when large repos matter.
        snapshot: Snapshot = {}
        for path in sorted(self.root.rglob("*")):
            relative = path.relative_to(self.root)
            if path.is_symlink() or ".git" in relative.parts or not path.is_file():
                continue
            snapshot[relative.as_posix()] = sha256(path.read_bytes()).hexdigest()
        return snapshot

    async def read_text(self, agent_id: int, path: str) -> str:
        target = self._resolve(path)
        async with self._lock:
            content = target.read_text(encoding="utf-8")
            key = target.relative_to(self.root).as_posix()
            self._observed_hashes[(agent_id, key)] = sha256(
                content.encode()
            ).hexdigest()
            return content

    async def write_text(
        self, agent_id: int, path: str, content: str
    ) -> WorkspaceWriteResult:
        target = self._resolve(path)
        async with self._lock:
            key = target.relative_to(self.root).as_posix()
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
                conflict=(
                    observed_hash is not None and observed_hash != current_hash
                ),
                observed_hash=observed_hash,
                current_hash=current_hash,
            )

    async def snapshot(self, agent_id: int) -> Snapshot:
        del agent_id
        async with self._lock:
            return self._capture_snapshot()

    async def diff(self, agent_id: int) -> Diff:
        current = await self.snapshot(agent_id)
        paths = self._initial_snapshot.keys() | current.keys()
        return {
            path: (self._initial_snapshot.get(path), current.get(path))
            for path in sorted(paths)
            if self._initial_snapshot.get(path) != current.get(path)
        }

    async def finalize(self) -> Snapshot:
        return await self.snapshot(agent_id=-1)
