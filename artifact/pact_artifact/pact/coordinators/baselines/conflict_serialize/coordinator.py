import asyncio
from collections import deque
from collections.abc import Callable
from itertools import combinations
from math import isfinite
from numbers import Real

from pact_artifact.pact.core.coordinator import Coordinator, CoordinatorEvent
from pact_artifact.pact.core.types import Admission, EpisodeSpec, TaskSpec


ConflictPredictor = Callable[[TaskSpec, TaskSpec], float]


class ConflictSerializeCoordinator(Coordinator):
    """Run non-conflicting tasks together and queue predicted-conflicting tasks.

    The predictor is evaluated once per unordered task pair at episode start and
    must return a finite probability in the closed interval [0, 1].
    """

    def __init__(self, predictor: ConflictPredictor, *, threshold: float) -> None:
        if (
            not isinstance(threshold, Real)
            or isinstance(threshold, bool)
            or not isfinite(threshold)
            or not 0 <= threshold <= 1
        ):
            raise ValueError("threshold must be between 0 and 1")
        self.predictor = predictor
        self.threshold = float(threshold)
        self._tasks: dict[int, TaskSpec] = {}
        self._active: set[int] = set()
        self._waiting: deque[tuple[int, asyncio.Future[Admission]]] = deque()
        self._decisions: dict[int, dict[int, dict[str, object]]] = {}
        self._probabilities: dict[tuple[int, int], float] = {}
        self._events: tuple[CoordinatorEvent, ...] = ()
        self._lock = asyncio.Lock()

    async def on_episode_start(self, episode: EpisodeSpec) -> None:
        async with self._lock:
            if self._active or self._waiting:
                raise RuntimeError("conflict serializer is already running an episode")
            ordered_tasks = sorted(episode.tasks, key=lambda task: task.agent_id)
            self._tasks = {task.agent_id: task for task in ordered_tasks}
            if len(self._tasks) != len(ordered_tasks):
                raise ValueError("episode task agent IDs must be unique")
            if len({task.task_id for task in ordered_tasks}) != len(ordered_tasks):
                raise ValueError("episode task IDs must be unique")
            self._decisions = {task.agent_id: {} for task in episode.tasks}
            self._probabilities = {}
            events = []
            for left, right in combinations(ordered_tasks, 2):
                probability = self.predictor(left, right)
                if (
                    not isinstance(probability, Real)
                    or isinstance(probability, bool)
                    or not isfinite(probability)
                    or not 0 <= probability <= 1
                ):
                    raise ValueError("predictor probabilities must be finite and in [0, 1]")
                self._probabilities[(left.agent_id, right.agent_id)] = float(
                    probability
                )
                events.append(
                    CoordinatorEvent(
                        "conflict_prediction",
                        {
                            "left_agent_id": left.agent_id,
                            "left_task_id": left.task_id,
                            "probability": float(probability),
                            "right_agent_id": right.agent_id,
                            "right_task_id": right.task_id,
                            "serialized": probability >= self.threshold,
                            "threshold": self.threshold,
                        },
                    )
                )
            self._events = tuple(events)

    def episode_start_events(self) -> tuple[CoordinatorEvent, ...]:
        return self._events

    def _conflicts_with_active(self, agent_id: int) -> bool:
        task = self._tasks[agent_id]
        for other in sorted(self._active):
            other_task = self._tasks[other]
            probability = self._probabilities[tuple(sorted((agent_id, other)))]
            serialized = probability >= self.threshold
            self._decisions[agent_id].setdefault(
                other,
                {
                    "other_agent_id": other,
                    "other_task_id": other_task.task_id,
                    "probability": probability,
                    "serialized": serialized,
                    "threshold": self.threshold,
                },
            )
            if serialized:
                return True
        return False

    def _admit_waiting(self) -> None:
        deferred = deque()
        while self._waiting:
            agent_id, future = self._waiting.popleft()
            if future.cancelled():
                continue
            if self._conflicts_with_active(agent_id):
                deferred.append((agent_id, future))
                continue
            self._active.add(agent_id)
            future.set_result(
                Admission(
                    granted=True,
                    metadata={
                        "conflict_predictions": list(
                            self._decisions[agent_id].values()
                        )
                    },
                )
            )
        self._waiting = deferred

    async def on_agent_ready(self, agent_id: int) -> Admission:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Admission] = loop.create_future()
        async with self._lock:
            if agent_id not in self._tasks:
                raise ValueError(f"unknown agent: {agent_id}")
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
                raise RuntimeError("conflict serializer finished with pending agents")
            self._tasks = {}
            self._decisions = {}
            self._probabilities = {}
            self._events = ()
