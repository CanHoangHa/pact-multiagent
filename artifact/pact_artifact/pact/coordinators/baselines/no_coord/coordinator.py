from pact_artifact.pact.core.coordinator import Coordinator
from pact_artifact.pact.core.types import Admission, EpisodeSpec


class NoCoordCoordinator(Coordinator):
    async def on_episode_start(self, episode: EpisodeSpec) -> None:
        pass

    async def on_agent_ready(self, agent_id: int) -> Admission:
        return Admission(granted=True)
