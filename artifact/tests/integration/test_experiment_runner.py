import asyncio
import json
from pathlib import Path

import pytest
from pact_artifact.pact.agents.model_client import FakeModelClient
from pact_artifact.pact.coordinators.baselines.conflict_serialize.coordinator import (
    ConflictSerializeCoordinator,
)
from pact_artifact.pact.coordinators.baselines.fifo.coordinator import FIFOCoordinator
from pact_artifact.pact.core.coordinator import Coordinator
from pact_artifact.pact.core.types import Admission, EpisodeSpec, TaskSpec
from pact_artifact.pact.logging.event_logger import JsonlEventLogger
from pact_artifact.pact.resources.ci import CIResource
from pact_artifact.pact.runner.experiment import ExperimentRunner
from pact_artifact.pact.workspace.shared import SharedWorkspace


class AdmitAllCoordinator(Coordinator):
    async def on_episode_start(self, episode: EpisodeSpec) -> None:
        pass

    async def on_agent_ready(self, agent_id: int) -> Admission:
        return Admission(granted=True)


def test_runner_executes_synthetic_episode_and_writes_trace(
    tmp_path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    trace_path = tmp_path / "run" / "events.jsonl"
    episode = EpisodeSpec(
        episode_id="synthetic-1",
        repository="synthetic",
        base_commit=base_commit,
        tasks=(
            TaskSpec("task-a", 0, "synthetic", base_commit, "a.py"),
            TaskSpec("task-b", 1, "synthetic", base_commit, "b.py"),
        ),
        agent_count=2,
        overlap_level="low",
        ci_capacity=1,
        seed=7,
    )
    model = FakeModelClient(
        lambda request: {
            "path": request["prompt"],
            "content": f"VALUE = {request['agent_id'] + 1}\n",
        }
    )

    async def agent_worker(task, tools, model_client):
        action = await model_client.complete(
            {"prompt": task.prompt, "agent_id": task.agent_id}
        )
        decision = await tools.write_text(action["path"], action["content"])
        assert decision.allowed
        await tools.run_ci(
            lambda: asyncio.sleep(0, result=True), code_state_id=task.task_id
        )
        return {"verified": True}

    runner = ExperimentRunner(
        run_id="run-1",
        method="test",
        coordinator=AdmitAllCoordinator(),
        workspace=SharedWorkspace(root),
        ci_resource=CIResource(capacity=1),
        model_client=model,
        event_logger=JsonlEventLogger(trace_path),
        agent_worker=agent_worker,
    )

    result = asyncio.run(runner.run(episode))

    assert (root / "a.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    assert (root / "b.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert result.outcomes == ({"verified": True}, {"verified": True})
    records = [json.loads(line) for line in trace_path.read_text().splitlines()]
    event_types = [record["event_type"] for record in records]
    assert event_types.count("episode_started") == 1
    assert event_types.count("agent_finished") == 2
    assert event_types.count("file_write_committed") == 2
    assert event_types.count("ci_finished") == 2
    assert event_types.count("episode_finished") == 1
    ci_events = [record for record in records if record["event_type"].startswith("ci_")]
    assert all("code_state_id" in record["metadata"] for record in ci_events)
    ci_started = [
        index for index, record in enumerate(records) if record["event_type"] == "ci_started"
    ]
    ci_finished = [
        index for index, record in enumerate(records) if record["event_type"] == "ci_finished"
    ]
    assert ci_finished[0] < ci_started[1]


def test_runner_records_failed_ci_and_completes_agent_lifecycle(
    tmp_path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    trace_path = tmp_path / "failed-run" / "events.jsonl"
    task = TaskSpec("task-a", 0, "synthetic", base_commit, "a.py")
    episode = EpisodeSpec(
        episode_id="synthetic-failure",
        repository="synthetic",
        base_commit=base_commit,
        tasks=(task,),
        agent_count=1,
        overlap_level="low",
        ci_capacity=1,
        seed=7,
    )

    async def agent_worker(task, tools, model_client):
        del task, model_client

        async def fail_ci():
            raise RuntimeError("synthetic failure")

        await tools.run_ci(fail_ci, code_state_id="state-before-failure")

    runner = ExperimentRunner(
        run_id="run-failure",
        method="test",
        coordinator=AdmitAllCoordinator(),
        workspace=SharedWorkspace(root),
        ci_resource=CIResource(capacity=1),
        model_client=FakeModelClient(lambda request: request),
        event_logger=JsonlEventLogger(trace_path),
        agent_worker=agent_worker,
    )

    result = asyncio.run(runner.run(episode))

    assert result.outcomes == ({"status": "crashed", "error": "RuntimeError"},)
    records = [json.loads(line) for line in trace_path.read_text().splitlines()]
    failed_ci = [record for record in records if record["event_type"] == "ci_finished"]
    assert failed_ci[0]["metadata"] == {
        "code_state_id": "state-before-failure",
        "error": "RuntimeError",
        "success": False,
    }
    assert records[-2]["event_type"] == "agent_finished"
    assert records[-1]["event_type"] == "episode_finished"


def test_runner_rejects_ci_capacity_mismatch(
    tmp_path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    episode = EpisodeSpec(
        episode_id="synthetic-capacity",
        repository="synthetic",
        base_commit=base_commit,
        tasks=(),
        agent_count=0,
        overlap_level="low",
        ci_capacity=1,
        seed=7,
    )
    runner = ExperimentRunner(
        run_id="run-capacity",
        method="test",
        coordinator=AdmitAllCoordinator(),
        workspace=SharedWorkspace(root),
        ci_resource=CIResource(capacity=2),
        model_client=FakeModelClient(lambda request: request),
        event_logger=JsonlEventLogger(tmp_path / "capacity" / "events.jsonl"),
        agent_worker=lambda task, tools, model: asyncio.sleep(0),
    )

    with pytest.raises(ValueError, match="CI capacity"):
        asyncio.run(runner.run(episode))


def test_runner_closes_trace_when_coordinator_startup_fails(
    tmp_path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    trace_path = tmp_path / "startup-failure" / "events.jsonl"
    tasks = (
        TaskSpec("task-a", 0, "synthetic", base_commit, "a.py"),
        TaskSpec("task-b", 1, "synthetic", base_commit, "b.py"),
    )
    episode = EpisodeSpec(
        "startup-failure", "synthetic", base_commit, tasks, 2, "high", 1, 7
    )
    runner = ExperimentRunner(
        run_id="startup-failure",
        method="conflict_serialize",
        coordinator=ConflictSerializeCoordinator(
            lambda left, right: float("nan"),
            threshold=0.5,
        ),
        workspace=SharedWorkspace(root),
        ci_resource=CIResource(capacity=1),
        model_client=FakeModelClient(lambda request: request),
        event_logger=JsonlEventLogger(trace_path),
        agent_worker=lambda task, tools, model: asyncio.sleep(0),
    )

    with pytest.raises(ValueError, match="probabilities"):
        asyncio.run(runner.run(episode))

    records = [json.loads(line) for line in trace_path.read_text().splitlines()]
    assert [record["event_type"] for record in records] == [
        "episode_started",
        "episode_finished",
    ]
    assert records[-1]["metadata"]["status"] == "failed"


def test_runner_releases_fifo_slot_when_worker_is_cancelled(
    tmp_path, synthetic_repo: tuple[Path, str]
) -> None:
    root, base_commit = synthetic_repo
    trace_path = tmp_path / "cancelled" / "events.jsonl"
    episode = EpisodeSpec(
        episode_id="synthetic-cancelled",
        repository="synthetic",
        base_commit=base_commit,
        tasks=(TaskSpec("task-a", 0, "synthetic", base_commit, "a.py"),),
        agent_count=1,
        overlap_level="low",
        ci_capacity=1,
        seed=7,
    )
    coordinator = FIFOCoordinator(max_active=1)
    worker_started = asyncio.Event()

    async def agent_worker(task, tools, model_client):
        del task, tools, model_client
        worker_started.set()
        await asyncio.Event().wait()

    runner = ExperimentRunner(
        run_id="run-cancelled",
        method="fifo",
        coordinator=coordinator,
        workspace=SharedWorkspace(root),
        ci_resource=CIResource(capacity=1),
        model_client=FakeModelClient(lambda request: request),
        event_logger=JsonlEventLogger(trace_path),
        agent_worker=agent_worker,
    )

    async def scenario() -> None:
        run = asyncio.create_task(runner.run(episode))
        await worker_started.wait()
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
        await coordinator.on_episode_finish()

    asyncio.run(scenario())

    records = [json.loads(line) for line in trace_path.read_text().splitlines()]
    assert records[-2]["metadata"]["status"] == "cancelled"
    assert records[-1]["event_type"] == "episode_finished"
