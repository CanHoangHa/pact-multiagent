import asyncio

import pytest

from pact_artifact.pact.coordinators.baselines.fifo.coordinator import FIFOCoordinator
from pact_artifact.pact.core.types import EpisodeSpec


def test_fifo_admits_in_arrival_order_without_exceeding_capacity() -> None:
    coordinator = FIFOCoordinator(max_active=1)
    episode = EpisodeSpec(
        episode_id="fifo",
        repository="synthetic",
        base_commit="base",
        tasks=(),
        agent_count=3,
        overlap_level="high",
        ci_capacity=1,
        seed=7,
    )

    async def scenario() -> None:
        await coordinator.on_episode_start(episode)
        first = asyncio.create_task(coordinator.on_agent_ready(2))
        await asyncio.sleep(0)
        second = asyncio.create_task(coordinator.on_agent_ready(0))
        await asyncio.sleep(0)
        third = asyncio.create_task(coordinator.on_agent_ready(1))
        await asyncio.sleep(0)

        assert first.done()
        assert not second.done()
        assert not third.done()

        await coordinator.on_agent_finish(2, {"status": "completed"})
        assert (await second).granted
        assert not third.done()

        await coordinator.on_agent_finish(0, {"status": "completed"})
        assert (await third).granted
        await coordinator.on_agent_finish(1, {"status": "completed"})
        await coordinator.on_episode_finish()

    asyncio.run(scenario())


def test_fifo_rejects_invalid_capacity() -> None:
    with pytest.raises(ValueError, match="max_active"):
        FIFOCoordinator(max_active=0)


def test_fifo_repeats_the_same_admission_order() -> None:
    async def admission_order() -> list[int]:
        coordinator = FIFOCoordinator(max_active=1)
        episode = EpisodeSpec(
            episode_id="fifo-repeat",
            repository="synthetic",
            base_commit="base",
            tasks=(),
            agent_count=3,
            overlap_level="high",
            ci_capacity=1,
            seed=7,
        )
        await coordinator.on_episode_start(episode)
        admitted: list[int] = []

        async def run_agent(agent_id: int) -> None:
            await coordinator.on_agent_ready(agent_id)
            admitted.append(agent_id)
            await asyncio.sleep(0)
            await coordinator.on_agent_finish(agent_id, None)

        tasks = []
        for agent_id in (2, 0, 1):
            tasks.append(asyncio.create_task(run_agent(agent_id)))
            await asyncio.sleep(0)
        await asyncio.gather(*tasks)
        await coordinator.on_episode_finish()
        return admitted

    assert asyncio.run(admission_order()) == asyncio.run(admission_order()) == [2, 0, 1]


def test_fifo_preserves_concurrency_up_to_capacity() -> None:
    coordinator = FIFOCoordinator(max_active=2)

    async def scenario() -> int:
        active = 0
        maximum_active = 0
        release = asyncio.Event()

        async def run_agent(agent_id: int) -> None:
            nonlocal active, maximum_active
            await coordinator.on_agent_ready(agent_id)
            active += 1
            maximum_active = max(maximum_active, active)
            await release.wait()
            active -= 1
            await coordinator.on_agent_finish(agent_id, None)

        tasks = [asyncio.create_task(run_agent(agent_id)) for agent_id in range(4)]
        await asyncio.sleep(0)
        assert maximum_active == 2
        release.set()
        await asyncio.gather(*tasks)
        return maximum_active

    assert asyncio.run(scenario()) == 2
