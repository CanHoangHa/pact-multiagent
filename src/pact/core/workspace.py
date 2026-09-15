from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WorkspaceWriteResult:
    conflict: bool
    observed_hash: str | None
    current_hash: str | None


@dataclass(frozen=True)
class WorkspaceEvent:
    event_type: str
    timestamp: float | None = None
    agent_id: int | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    duration_ms: float | None = None
    metadata: dict[str, Any] | None = None
    fatal: bool = False


class Workspace(ABC):
    @abstractmethod
    async def read_text(self, agent_id: int, path: str) -> str:
        pass

    @abstractmethod
    async def write_text(
        self, agent_id: int, path: str, content: str
    ) -> WorkspaceWriteResult:
        pass

    @abstractmethod
    async def snapshot(self, agent_id: int) -> Any:
        pass

    @abstractmethod
    async def diff(self, agent_id: int) -> Any:
        pass

    @abstractmethod
    async def finalize(self) -> Any:
        pass

    def finalization_events(self, final_state: Any) -> tuple[WorkspaceEvent, ...]:
        del final_state
        return ()
