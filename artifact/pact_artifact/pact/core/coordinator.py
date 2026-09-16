from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from pact_artifact.pact.core.types import Admission, EpisodeSpec, WriteDecision


@dataclass(frozen=True)
class CoordinatorEvent:
    event_type: str
    metadata: dict[str, Any]


class Coordinator(ABC):
    @abstractmethod
    async def on_episode_start(self, episode: EpisodeSpec) -> None:
        pass

    @abstractmethod
    async def on_agent_ready(self, agent_id: int) -> Admission:
        pass

    async def before_read(self, context: Any, path: str) -> None:
        pass

    async def after_read(self, context: Any, path: str, result: Any) -> None:
        pass

    async def before_write(
        self, context: Any, path: str, payload: Any
    ) -> WriteDecision:
        return WriteDecision.allow()

    async def after_write(self, context: Any, path: str, result: Any) -> None:
        pass

    async def request_ci(self, context: Any, job: Any) -> Admission:
        return Admission(granted=True)

    async def on_agent_finish(self, agent_id: int, outcome: Any) -> None:
        pass

    async def on_episode_finish(self) -> None:
        pass

    def episode_start_events(self) -> tuple[CoordinatorEvent, ...]:
        return ()
