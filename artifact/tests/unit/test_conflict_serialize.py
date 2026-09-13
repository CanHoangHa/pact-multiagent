import asyncio

import pytest

from pact_artifact.pact.coordinators.baselines.conflict_serialize.coordinator import (
    ConflictSerializeCoordinator,
)
from pact_artifact.pact.core.types import EpisodeSpec, TaskSpec
from pact_artifact.pact.predictors.conflict.oracle import OracleConflictPredictor


def test_conflict_serialize_waits_only_for_conflicting_tasks() -> None:
    tasks = tuple(
        TaskSpec(f"task-{agent_id}", agent_id, "synthetic", "base", "prompt")
        for agent_id in range(3)
    )
    episode = EpisodeSpec(
        episode_id="conflict-serialize",
        repository="synthetic",
        base_commit="base",
        tasks=tasks,
        agent_count=3,
        overlap_level="high",
        ci_capacity=1,
        seed=7,
    )
    coordinator = ConflictSerializeCoordinator(
        OracleConflictPredictor([("task-0", "task-1")]),
        threshold=0.5,
    )

    async def scenario() -> None:
        await coordinator.on_episode_start(episode)
        first = asyncio.create_task(coordinator.on_agent_ready(0))
        await asyncio.sleep(0)
        conflicting = asyncio.create_task(coordinator.on_agent_ready(1))
        await asyncio.sleep(0)
        independent = asyncio.create_task(coordinator.on_agent_ready(2))
        await asyncio.sleep(0)

        assert (await first).granted
        assert not conflicting.done()
        assert (await independent).granted

        await coordinator.on_agent_finish(0, None)
        admission = await conflicting
        assert admission.granted
        assert admission.metadata["conflict_predictions"] == [
            {
                "other_agent_id": 0,
                "other_task_id": "task-0",
                "probability": 1.0,
                "serialized": True,
                "threshold": 0.5,
            },
            {
                "other_agent_id": 2,
                "other_task_id": "task-2",
                "probability": 0.0,
                "serialized": False,
                "threshold": 0.5,
            },
        ]
        await coordinator.on_agent_finish(1, None)
        await coordinator.on_agent_finish(2, None)
        await coordinator.on_episode_finish()

    asyncio.run(scenario())


def test_conflict_predictor_is_frozen_once_per_task_pair() -> None:
    tasks = tuple(
        TaskSpec(f"task-{agent_id}", agent_id, "synthetic", "base", "prompt")
        for agent_id in range(3)
    )
    episode = EpisodeSpec(
        "frozen-predictions", "synthetic", "base", tasks, 3, "high", 1, 7
    )
    calls: list[tuple[str, str]] = []

    def predictor(left: TaskSpec, right: TaskSpec) -> float:
        calls.append((left.task_id, right.task_id))
        return 0.0

    async def scenario() -> None:
        coordinator = ConflictSerializeCoordinator(predictor, threshold=0.5)
        await coordinator.on_episode_start(episode)
        assert calls == [
            ("task-0", "task-1"),
            ("task-0", "task-2"),
            ("task-1", "task-2"),
        ]
        await coordinator.on_episode_finish()

    asyncio.run(scenario())


@pytest.mark.parametrize("probability", [float("nan"), -0.1, 1.1, True])
def test_conflict_serialize_rejects_invalid_probabilities(probability: float) -> None:
    tasks = (
        TaskSpec("task-0", 0, "synthetic", "base", "prompt"),
        TaskSpec("task-1", 1, "synthetic", "base", "prompt"),
    )
    episode = EpisodeSpec(
        "invalid-prediction", "synthetic", "base", tasks, 2, "high", 1, 7
    )
    coordinator = ConflictSerializeCoordinator(
        lambda left, right: probability,
        threshold=0.5,
    )

    with pytest.raises(ValueError, match="probabilities"):
        asyncio.run(coordinator.on_episode_start(episode))


@pytest.mark.parametrize("threshold", [float("nan"), -0.1, 1.1, True, "0.5"])
def test_conflict_serialize_rejects_invalid_thresholds(threshold: object) -> None:
    with pytest.raises(ValueError, match="threshold"):
        ConflictSerializeCoordinator(
            lambda left, right: 0.0,
            threshold=threshold,  # type: ignore[arg-type]
        )


def test_cancelling_a_waiter_leaves_no_pending_episode_state() -> None:
    tasks = (
        TaskSpec("task-0", 0, "synthetic", "base", "prompt"),
        TaskSpec("task-1", 1, "synthetic", "base", "prompt"),
    )
    episode = EpisodeSpec("cancel", "synthetic", "base", tasks, 2, "high", 1, 7)
    coordinator = ConflictSerializeCoordinator(
        OracleConflictPredictor([("task-0", "task-1")]),
        threshold=0.5,
    )

    async def scenario() -> None:
        await coordinator.on_episode_start(episode)
        assert (await coordinator.on_agent_ready(0)).granted
        waiting = asyncio.create_task(coordinator.on_agent_ready(1))
        await asyncio.sleep(0)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await coordinator.on_agent_finish(0, None)
        await coordinator.on_episode_finish()

    asyncio.run(scenario())
