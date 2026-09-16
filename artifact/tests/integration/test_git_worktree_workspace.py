import asyncio
import json
from pathlib import Path
import subprocess

import pytest

from pact_artifact.pact.agents.model_client import FakeModelClient
from pact_artifact.pact.coordinators.baselines.no_coord.coordinator import NoCoordCoordinator
from pact_artifact.pact.core.types import EpisodeSpec, TaskSpec
from pact_artifact.pact.logging.event_logger import JsonlEventLogger
from pact_artifact.pact.resources.ci import CIResource
from pact_artifact.pact.runner.experiment import ExperimentRunner
from pact_artifact.pact.workspace.git_worktree import GitWorktreeWorkspace


def test_worktrees_isolate_agents_and_merge_by_agent_id(
    tmp_path: Path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    workspace = GitWorktreeWorkspace(
        root,
        base_commit=base_commit,
        worktree_root=tmp_path / "worktrees",
    )

    async def scenario():
        await workspace.write_text(1, "b.py", "VALUE = 2\n")
        await workspace.write_text(0, "a.py", "VALUE = 1\n")

        assert (root / "a.py").read_text(encoding="utf-8") == "VALUE = 0\n"
        assert (root / "b.py").read_text(encoding="utf-8") == "VALUE = 0\n"
        assert set(await workspace.diff(0)) == {"a.py"}
        assert set(await workspace.diff(1)) == {"b.py"}

        result = await workspace.finalize()
        assert result.merge_order == (0, 1)
        assert result.merged_agents == (0, 1)
        assert [merge.status for merge in result.merges] == ["merged", "merged"]
        assert all(merge.duration_ms > 0 for merge in result.merges)
        assert result.conflict is None
        assert await workspace.finalize() == result

    asyncio.run(scenario())

    assert (root / "a.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    assert (root / "b.py").read_text(encoding="utf-8") == "VALUE = 2\n"


def test_merge_conflict_is_reported_and_failed_worktree_is_preserved(
    tmp_path: Path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    workspace = GitWorktreeWorkspace(
        root,
        base_commit=base_commit,
        worktree_root=tmp_path / "worktrees",
    )

    async def scenario():
        await workspace.write_text(0, "counter.txt", "agent zero")
        await workspace.write_text(1, "counter.txt", "agent one")
        result = await workspace.finalize()

        assert result.merged_agents == (0,)
        assert result.conflict is not None
        assert result.conflict.agent_id == 1
        assert result.conflict.paths == ("counter.txt",)
        assert result.conflict.worktree_path.is_dir()
        events = workspace.finalization_events(result)
        assert "merge_conflict" in {event.event_type for event in events}
        assert all(
            event.duration_ms is not None
            for event in events
            if event.event_type == "merge_finished"
        )

        await workspace.cleanup()
        await workspace.cleanup()

    asyncio.run(scenario())

    assert (root / "counter.txt").read_text(encoding="utf-8") == "agent zero"
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert status == ""


def test_worktree_rejects_git_metadata_paths(
    tmp_path: Path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    workspace = GitWorktreeWorkspace(
        root,
        base_commit=base_commit,
        worktree_root=tmp_path / "worktrees",
    )

    async def scenario():
        with pytest.raises(ValueError, match="Git metadata"):
            await workspace.read_text(0, ".git")
        with pytest.raises(ValueError, match="Git metadata"):
            await workspace.write_text(0, ".git/config", "unsafe")
        await workspace.cleanup()

    asyncio.run(scenario())


def test_runner_marks_merge_conflict_and_failed_verification(
    tmp_path: Path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    workspace = GitWorktreeWorkspace(
        root,
        base_commit=base_commit,
        worktree_root=tmp_path / "worktrees",
    )
    trace_path = tmp_path / "events.jsonl"
    episode = EpisodeSpec(
        episode_id="worktree-conflict",
        repository="synthetic",
        base_commit=base_commit,
        tasks=(
            TaskSpec("task-0", 0, "synthetic", base_commit, "counter.txt"),
            TaskSpec("task-1", 1, "synthetic", base_commit, "counter.txt"),
        ),
        agent_count=2,
        overlap_level="high",
        ci_capacity=1,
        seed=7,
    )

    async def worker(task, tools, model_client):
        del model_client
        await tools.write_text(task.prompt, f"agent {task.agent_id}")
        return {"verified": True}

    async def verify(_episode, _final_state):
        value = (root / "counter.txt").read_text(encoding="utf-8")
        return {"task-0": value == "agent 0", "task-1": value == "agent 1"}

    runner = ExperimentRunner(
        run_id="worktree-conflict",
        method="worktree",
        coordinator=NoCoordCoordinator(),
        workspace=workspace,
        ci_resource=CIResource(capacity=1),
        model_client=FakeModelClient(lambda request: request),
        event_logger=JsonlEventLogger(trace_path),
        agent_worker=worker,
        final_verifier=verify,
    )

    result = asyncio.run(runner.run(episode))
    records = [json.loads(line) for line in trace_path.read_text().splitlines()]

    assert result.verification == {"task-0": True, "task-1": False}
    assert result.final_state.conflict.worktree_path.is_dir()
    assert [record["event_type"] for record in records].count("merge_conflict") == 1
    assert records[-2]["event_type"] == "verification_finished"
    assert records[-2]["metadata"]["all_passed"] is False
    assert records[-1]["metadata"]["status"] == "failed"

    asyncio.run(workspace.cleanup())
