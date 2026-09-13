import asyncio
from collections import deque

from pact_artifact.pact.core.coordinator import Coordinator
from pact_artifact.pact.core.types import Admission, EpisodeSpec


class FIFOCoordinator(Coordinator):
    def __init__(self, max_active: int) -> None:
        if max_active < 1:
            raise ValueError("max_active must be at least 1")
        self.max_active = max_active
        self._active: set[int] = set()
        self._waiting: deque[tuple[int, asyncio.Future[Admission]]] = deque()
        self._lock = asyncio.Lock()

    async def on_episode_start(self, episode: EpisodeSpec) -> None:
        del episode
        async with self._lock:
            if self._active or self._waiting:
                raise RuntimeError("FIFO coordinator is already running an episode")

    def _admit_waiting(self) -> None:
        while self._waiting and len(self._active) < self.max_active:
            agent_id, future = self._waiting.popleft()
            if future.cancelled():
                continue
            self._active.add(agent_id)
            future.set_result(Admission(granted=True))

    async def on_agent_ready(self, agent_id: int) -> Admission:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Admission] = loop.create_future()
        async with self._lock:
            waiting_ids = {waiting_id for waiting_id, _ in self._waiting}
            if agent_id in self._active or agent_id in waiting_ids:
                raise ValueError(f"agent is already active or queued: {agent_id}")
            self._waiting.append((agent_id, future))
            self._admit_waiting()

        try:
            return await future
        except asyncio.CancelledError:
            async with self._lock:
                self._active.discard(agent_id)
                self._waiting = deque(
                    item for item in self._waiting if item[0] != agent_id
                )
                self._admit_waiting()
            raise

    async def on_agent_finish(self, agent_id: int, outcome: object) -> None:
        del outcome
        async with self._lock:
            if agent_id not in self._active:
                raise ValueError(f"agent is not active: {agent_id}")
            self._active.remove(agent_id)
            self._admit_waiting()

    async def on_episode_finish(self) -> None:
        async with self._lock:
            if self._active or self._waiting:
                raise RuntimeError("FIFO episode finished with pending agents")
