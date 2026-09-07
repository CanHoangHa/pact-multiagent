from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WorkspaceWriteResult:
    conflict: bool
    observed_hash: str | None
    current_hash: str | None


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
