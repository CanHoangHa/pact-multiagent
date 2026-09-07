import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import time
from typing import Any

from pact.agents.tools.runtime import AgentContext, ToolMiddleware
from pact.core.coordinator import Coordinator
from pact.core.events import Event
from pact.core.types import EpisodeSpec, TaskSpec
from pact.core.workspace import Workspace
from pact.logging.event_logger import JsonlEventLogger
from pact.resources.ci import CIResource


AgentWorker = Callable[[TaskSpec, ToolMiddleware, Any], Awaitable[Any]]


@dataclass(frozen=True)
class EpisodeResult:
    outcomes: tuple[Any, ...]
    final_state: Any


class ExperimentRunner:
    def __init__(
        self,
        *,
        run_id: str,
        method: str,
        coordinator: Coordinator,
        workspace: Workspace,
        ci_resource: CIResource,
        model_client: Any,
        event_logger: JsonlEventLogger,
        agent_worker: AgentWorker,
    ) -> None:
        self.run_id = run_id
        self.method = method
        self.coordinator = coordinator
        self.workspace = workspace
        self.ci_resource = ci_resource
        self.model_client = model_client
        self.event_logger = event_logger
        self.agent_worker = agent_worker

    async def _emit(
        self,
        episode: EpisodeSpec,
        event_type: str,
        *,
        agent_id: int | None = None,
        task_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        await self.event_logger.emit(
            Event(
                timestamp=time(),
                run_id=self.run_id,
                episode_id=episode.episode_id,
                method=self.method,
                seed=episode.seed,
                event_type=event_type,
                agent_id=agent_id,
                task_id=task_id,
                resource_type="agent" if agent_id is not None else None,
                resource_id=str(agent_id) if agent_id is not None else None,
                duration_ms=None,
                metadata=metadata or {},
            )
        )

    async def _run_task(self, episode: EpisodeSpec, task: TaskSpec) -> Any:
        await self._emit(
            episode, "agent_ready", agent_id=task.agent_id, task_id=task.task_id
        )
        admission = await self.coordinator.on_agent_ready(task.agent_id)
        if not admission.granted:
            outcome = {"status": "blocked", "reason": admission.reason}
            await self._emit(
                episode,
                "agent_blocked",
                agent_id=task.agent_id,
                task_id=task.task_id,
                metadata={"reason": admission.reason},
            )
        else:
            await self._emit(
                episode,
                "agent_admitted",
                agent_id=task.agent_id,
                task_id=task.task_id,
            )
            tools = ToolMiddleware(
                AgentContext(
                    run_id=self.run_id,
                    episode_id=episode.episode_id,
                    method=self.method,
                    seed=episode.seed,
                    agent_id=task.agent_id,
                    task_id=task.task_id,
                ),
                self.coordinator,
                self.workspace,
                self.ci_resource,
                self.event_logger,
            )
            try:
                outcome = await self.agent_worker(task, tools, self.model_client)
            except Exception as error:
                outcome = {
                    "status": "crashed",
                    "error": type(error).__name__,
                }

        await self.coordinator.on_agent_finish(task.agent_id, outcome)
        await self._emit(
            episode,
            "agent_finished",
            agent_id=task.agent_id,
            task_id=task.task_id,
            metadata={
                "status": outcome.get("status", "completed")
                if isinstance(outcome, dict)
                else "completed"
            },
        )
        return outcome

    async def run(self, episode: EpisodeSpec) -> EpisodeResult:
        if self.ci_resource.capacity != episode.ci_capacity:
            raise ValueError(
                "CI capacity does not match episode: "
                f"{self.ci_resource.capacity} != {episode.ci_capacity}"
            )
        await self._emit(episode, "episode_started")
        await self.coordinator.on_episode_start(episode)
        outcomes = await asyncio.gather(
            *(self._run_task(episode, task) for task in episode.tasks)
        )
        final_state = await self.workspace.finalize()
        await self.coordinator.on_episode_finish()
        await self._emit(episode, "episode_finished")
        return EpisodeResult(tuple(outcomes), final_state)
