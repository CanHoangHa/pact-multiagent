import asyncio

from pact_artifact.pact.coordinators.baselines.no_coord.coordinator import NoCoordCoordinator
from pact_artifact.pact.core.types import EpisodeSpec


def test_no_coord_admits_every_ready_agent() -> None:
    coordinator = NoCoordCoordinator()
    episode = EpisodeSpec(
        episode_id="no-coord",
        repository="synthetic",
        base_commit="base",
        tasks=(),
        agent_count=2,
        overlap_level="high",
        ci_capacity=1,
        seed=7,
    )

    async def scenario() -> None:
        await coordinator.on_episode_start(episode)
        admissions = await asyncio.gather(
            coordinator.on_agent_ready(0), coordinator.on_agent_ready(1)
        )
        assert all(admission.granted for admission in admissions)

    asyncio.run(scenario())
