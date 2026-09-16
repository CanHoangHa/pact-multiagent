import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from time import perf_counter, time
from typing import Any

from pact_artifact.pact.agents.tools.runtime import AgentContext, ToolMiddleware
from pact_artifact.pact.core.coordinator import Coordinator
from pact_artifact.pact.core.events import Event
from pact_artifact.pact.core.types import EpisodeSpec, TaskSpec
from pact_artifact.pact.core.workspace import Workspace
from pact_artifact.pact.logging.event_logger import JsonlEventLogger
from pact_artifact.pact.resources.ci import CIResource


AgentWorker = Callable[[TaskSpec, ToolMiddleware, Any], Awaitable[Any]]
FinalVerifier = Callable[[EpisodeSpec, Any], Awaitable[Mapping[str, bool]]]


@dataclass(frozen=True)
class EpisodeResult:
    outcomes: tuple[Any, ...]
    final_state: Any
    verification: Mapping[str, bool] | None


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
        final_verifier: FinalVerifier | None = None,
    ) -> None:
        self.run_id = run_id
        self.method = method
        self.coordinator = coordinator
        self.workspace = workspace
        self.ci_resource = ci_resource
        self.model_client = model_client
        self.event_logger = event_logger
        self.agent_worker = agent_worker
        self.final_verifier = final_verifier

    async def _emit(
        self,
        episode: EpisodeSpec,
        event_type: str,
        *,
        event_timestamp: float | None = None,
        agent_id: int | None = None,
        task_id: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        duration_ms: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        await self.event_logger.emit(
            Event(
                timestamp=time() if event_timestamp is None else event_timestamp,
                run_id=self.run_id,
                episode_id=episode.episode_id,
                method=self.method,
                seed=episode.seed,
                event_type=event_type,
                agent_id=agent_id,
                task_id=task_id,
                resource_type=(
                    resource_type
                    if resource_type is not None
                    else "agent" if agent_id is not None else None
                ),
                resource_id=(
                    resource_id
                    if resource_id is not None
                    else str(agent_id) if agent_id is not None else None
                ),
                duration_ms=duration_ms,
                metadata=metadata or {},
            )
        )

    async def _run_task(self, episode: EpisodeSpec, task: TaskSpec) -> Any:
        await self._emit(
            episode, "agent_ready", agent_id=task.agent_id, task_id=task.task_id
        )
        requested_at = perf_counter()
        admission = await self.coordinator.on_agent_ready(task.agent_id)
        wait_ms = (perf_counter() - requested_at) * 1000
        if not admission.granted:
            outcome = {"status": "blocked", "reason": admission.reason}
            await self._emit(
                episode,
                "agent_blocked",
                agent_id=task.agent_id,
                task_id=task.task_id,
                duration_ms=wait_ms,
                metadata={**admission.metadata, "reason": admission.reason},
            )
            await self.coordinator.on_agent_finish(task.agent_id, outcome)
            await self._emit(
                episode,
                "agent_finished",
                agent_id=task.agent_id,
                task_id=task.task_id,
                metadata={"status": "blocked"},
            )
            return outcome

        outcome: Any = {"status": "cancelled"}
        try:
            await self._emit(
                episode,
                "agent_admitted",
                agent_id=task.agent_id,
                task_id=task.task_id,
                duration_ms=wait_ms,
                metadata=admission.metadata,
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
        finally:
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
        status = "completed"
        verification: Mapping[str, bool] | None = None
        try:
            await self.coordinator.on_episode_start(episode)
            for event in self.coordinator.episode_start_events():
                await self._emit(
                    episode,
                    event.event_type,
                    metadata=event.metadata,
                )
            outcomes = await asyncio.gather(
                *(self._run_task(episode, task) for task in episode.tasks)
            )
            final_state = await self.workspace.finalize()
            for event in self.workspace.finalization_events(final_state):
                await self._emit(
                    episode,
                    event.event_type,
                    event_timestamp=event.timestamp,
                    agent_id=event.agent_id,
                    resource_type=event.resource_type,
                    resource_id=event.resource_id,
                    duration_ms=event.duration_ms,
                    metadata=event.metadata,
                )
                if event.fatal:
                    status = "failed"
            if self.final_verifier is not None:
                await self._emit(episode, "verification_started")
                try:
                    verification = await self.final_verifier(episode, final_state)
                    expected_tasks = {task.task_id for task in episode.tasks}
                    if set(verification) != expected_tasks or any(
                        type(value) is not bool for value in verification.values()
                    ):
                        raise ValueError(
                            "final verifier must return one boolean per episode task"
                        )
                except Exception as error:
                    await self._emit(
                        episode,
                        "verification_finished",
                        metadata={
                            "all_passed": False,
                            "error": type(error).__name__,
                        },
                    )
                    raise
                all_passed = all(verification.values())
                await self._emit(
                    episode,
                    "verification_finished",
                    metadata={
                        "all_passed": all_passed,
                        "tasks_verified": sum(verification.values()),
                        "tasks_total": len(verification),
                    },
                )
                if not all_passed:
                    status = "failed"
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception:
            status = "failed"
            raise
        finally:
            try:
                await self.coordinator.on_episode_finish()
            finally:
                await self._emit(
                    episode, "episode_finished", metadata={"status": status}
                )
        return EpisodeResult(tuple(outcomes), final_state, verification)
