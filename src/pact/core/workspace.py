from abc import ABC, abstractmethod
from typing import Any


class Workspace(ABC):
    @abstractmethod
    async def read_text(self, agent_id: int, path: str) -> str:
        pass

    @abstractmethod
    async def write_text(self, agent_id: int, path: str, content: str) -> None:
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
