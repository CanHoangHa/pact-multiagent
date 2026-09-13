import asyncio
import os

import pytest

from pact_artifact.pact.workspace.shared import SharedWorkspace


def test_shared_workspace_exposes_writes_to_every_agent(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "value.py").write_text("VALUE = 1\n", encoding="utf-8")
    workspace = SharedWorkspace(root)

    async def scenario() -> None:
        before = await workspace.snapshot(agent_id=0)
        await workspace.write_text(0, "value.py", "VALUE = 2\n")

        assert await workspace.read_text(1, "value.py") == "VALUE = 2\n"
        assert await workspace.snapshot(agent_id=1) != before
        assert set((await workspace.diff(agent_id=0))) == {"value.py"}
        assert await workspace.finalize() == await workspace.snapshot(agent_id=0)

    asyncio.run(scenario())


def test_shared_workspace_detects_conflict_atomically(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "counter.txt").write_text("0", encoding="utf-8")
    workspace = SharedWorkspace(root)

    async def scenario() -> None:
        assert await workspace.read_text(0, "counter.txt") == "0"
        assert await workspace.read_text(1, "counter.txt") == "0"

        first = await workspace.write_text(0, "counter.txt", "1")
        second = await workspace.write_text(1, "counter.txt", "1")

        assert not first.conflict
        assert second.conflict

    asyncio.run(scenario())


def test_shared_workspace_rejects_paths_outside_root(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    workspace = SharedWorkspace(root)

    with pytest.raises(ValueError, match="escapes workspace"):
        asyncio.run(workspace.write_text(0, "../outside.txt", "unsafe"))


def test_shared_workspace_rejects_symlink_aliases(tmp_path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "target.txt").write_text("content", encoding="utf-8")
    try:
        (root / "alias.txt").symlink_to(root / "target.txt")
    except OSError as error:
        if os.name == "nt" and error.winerror == 1314:
            pytest.skip("creating symlinks requires Windows Developer Mode or elevation")
        raise
    workspace = SharedWorkspace(root)

    with pytest.raises(ValueError, match="symlinks are not supported"):
        asyncio.run(workspace.read_text(0, "alias.txt"))
