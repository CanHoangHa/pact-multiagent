import asyncio
import json
import shutil
from pathlib import Path

from pact_artifact.pact.agents.model_client import FakeModelClient
from pact_artifact.pact.coordinators.baselines.conflict_serialize.coordinator import (
    ConflictSerializeCoordinator,
)
from pact_artifact.pact.coordinators.baselines.fifo.coordinator import FIFOCoordinator
from pact_artifact.pact.coordinators.baselines.no_coord.coordinator import NoCoordCoordinator
from pact_artifact.pact.core.types import EpisodeSpec, TaskSpec
from pact_artifact.pact.logging.event_logger import JsonlEventLogger
from pact_artifact.pact.predictors.conflict.oracle import OracleConflictPredictor
from pact_artifact.pact.resources.ci import CIResource
from pact_artifact.pact.runner.experiment import ExperimentRunner
from pact_artifact.pact.workspace.shared import SharedWorkspace


def test_cheap_baselines_share_harness_but_change_contention(
    tmp_path, synthetic_repo: tuple[Path, str]
) -> None:
    source, base_commit = synthetic_repo

    async def run(method, coordinator):
        root = tmp_path / method
        shutil.copytree(source, root)
        trace_path = tmp_path / f"{method}.jsonl"
        episode = EpisodeSpec(
            episode_id="same-file",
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
            value = int(await tools.read_text(task.prompt))
            await asyncio.sleep(0)
            content = await model_client.complete(value + 1)
            await tools.write_text(task.prompt, content)
            await tools.run_ci(
                lambda: asyncio.sleep(0, result=True),
                code_state_id=f"{task.task_id}:{content}",
            )
            return {"verified": True}

        runner = ExperimentRunner(
            run_id=f"pilot-{method}",
            method=method,
            coordinator=coordinator,
            workspace=SharedWorkspace(root),
            ci_resource=CIResource(capacity=1),
            model_client=FakeModelClient(lambda value: str(value)),
            event_logger=JsonlEventLogger(trace_path),
            agent_worker=worker,
        )
        await runner.run(episode)
        records = [json.loads(line) for line in trace_path.read_text().splitlines()]
        return (root / "counter.txt").read_text(), records

    async def scenario() -> None:
        no_coord_value, no_coord_trace = await run(
            "no_coord", NoCoordCoordinator()
        )
        fifo_value, fifo_trace = await run("fifo", FIFOCoordinator(max_active=1))
        conflict_value, conflict_trace = await run(
            "conflict_serialize",
            ConflictSerializeCoordinator(
                OracleConflictPredictor([("task-0", "task-1")]),
                threshold=0.5,
            ),
        )

        assert no_coord_value == "1"
        assert fifo_value == "2"
        assert conflict_value == "2"
        assert sum(
            event["event_type"] == "conflict_detected"
            for event in no_coord_trace
        ) == 1
        no_coord_event_types = [event["event_type"] for event in no_coord_trace]
        assert max(
            index
            for index, event_type in enumerate(no_coord_event_types)
            if event_type == "agent_admitted"
        ) < no_coord_event_types.index("agent_finished")
        assert not any(
            event["event_type"] in {"file_write_rejected", "repair_started"}
            for event in no_coord_trace
        )
        assert not any(
            event["event_type"] == "conflict_detected" for event in fifo_trace
        )
        fifo_admissions = [
            event for event in fifo_trace if event["event_type"] == "agent_admitted"
        ]
        assert [event["agent_id"] for event in fifo_admissions] == [0, 1]
        assert all(event["duration_ms"] is not None for event in fifo_admissions)
        conflict_admissions = [
            event
            for event in conflict_trace
            if event["event_type"] == "agent_admitted"
        ]
        task_1_admission = next(
            event for event in conflict_admissions if event["agent_id"] == 1
        )
        assert task_1_admission["metadata"]["conflict_predictions"][0][
            "serialized"
        ] is True
        predictions = [
            event
            for event in conflict_trace
            if event["event_type"] == "conflict_prediction"
        ]
        assert len(predictions) == 1
        assert predictions[0]["metadata"] == {
            "left_agent_id": 0,
            "left_task_id": "task-0",
            "probability": 1.0,
            "right_agent_id": 1,
            "right_task_id": "task-1",
            "serialized": True,
            "threshold": 0.5,
        }

    asyncio.run(scenario())
