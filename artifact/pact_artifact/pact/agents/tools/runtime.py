from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import perf_counter, time
from typing import Any

from pact_artifact.pact.core.coordinator import Coordinator
from pact_artifact.pact.core.events import Event
from pact_artifact.pact.core.types import Admission, WriteDecision
from pact_artifact.pact.core.workspace import Workspace
from pact_artifact.pact.logging.event_logger import JsonlEventLogger
from pact_artifact.pact.resources.ci import CIResource


@dataclass(frozen=True)
class AgentContext:
    run_id: str
    episode_id: str
    method: str
    seed: int
    agent_id: int
    task_id: str


class ToolMiddleware:
    def __init__(
        self,
        context: AgentContext,
        coordinator: Coordinator,
        workspace: Workspace,
        ci_resource: CIResource,
        event_logger: JsonlEventLogger,
    ) -> None:
        self.context = context
        self.coordinator = coordinator
        self.workspace = workspace
        self.ci_resource = ci_resource
        self.event_logger = event_logger

    async def _emit(
        self,
        event_type: str,
        *,
        resource_type: str | None = None,
        resource_id: str | None = None,
        duration_ms: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        await self.event_logger.emit(
            Event(
                timestamp=time(),
                run_id=self.context.run_id,
                episode_id=self.context.episode_id,
                method=self.context.method,
                seed=self.context.seed,
                event_type=event_type,
                agent_id=self.context.agent_id,
                task_id=self.context.task_id,
                resource_type=resource_type,
                resource_id=resource_id,
                duration_ms=duration_ms,
                metadata=metadata or {},
            )
        )

    async def read_text(self, path: str) -> str:
        started = perf_counter()
        await self.coordinator.before_read(self.context, path)
        result = await self.workspace.read_text(self.context.agent_id, path)
        await self._emit(
            "file_read",
            resource_type="file",
            resource_id=path,
            duration_ms=(perf_counter() - started) * 1000,
        )
        await self.coordinator.after_read(self.context, path, result)
        return result

    async def write_text(self, path: str, content: str) -> WriteDecision:
        await self._emit(
            "file_write_requested", resource_type="file", resource_id=path
        )
        decision = await self.coordinator.before_write(self.context, path, content)
        if not decision.allowed:
            await self._emit(
                "file_write_rejected",
                resource_type="file",
                resource_id=path,
                metadata={"reason": decision.reason},
            )
            return decision

        started = perf_counter()
        result = await self.workspace.write_text(
            self.context.agent_id, path, content
        )
        await self._emit(
            "file_write_committed",
            resource_type="file",
            resource_id=path,
            duration_ms=(perf_counter() - started) * 1000,
        )
        if result.conflict:
            await self._emit(
                "conflict_detected",
                resource_type="file",
                resource_id=path,
                metadata={
                    "observed_hash": result.observed_hash,
                    "current_hash": result.current_hash,
                },
            )
        await self.coordinator.after_write(self.context, path, result)
        return decision

    async def run_ci(
        self,
        job: Callable[[], Awaitable[Any]],
        *,
        code_state_id: str,
        resource_id: str = "default",
    ) -> Any | Admission:
        await self._emit(
            "ci_requested",
            resource_type="ci",
            resource_id=resource_id,
            metadata={"code_state_id": code_state_id},
        )
        admission = await self.coordinator.request_ci(self.context, job)
        if not admission.granted:
            await self._emit(
                "agent_blocked",
                resource_type="ci",
                resource_id=resource_id,
                metadata={
                    "code_state_id": code_state_id,
                    "reason": admission.reason,
                },
            )
            return admission

        requested = perf_counter()
        async with self.ci_resource.slot():
            started = perf_counter()
            await self._emit(
                "ci_started",
                resource_type="ci",
                resource_id=resource_id,
                metadata={
                    "code_state_id": code_state_id,
                    "queue_wait_ms": (started - requested) * 1000,
                },
            )
            try:
                result = await job()
            except Exception as error:
                await self._emit(
                    "ci_finished",
                    resource_type="ci",
                    resource_id=resource_id,
                    duration_ms=(perf_counter() - started) * 1000,
                    metadata={
                        "code_state_id": code_state_id,
                        "success": False,
                        "error": type(error).__name__,
                    },
                )
                raise
            await self._emit(
                "ci_finished",
                resource_type="ci",
                resource_id=resource_id,
                duration_ms=(perf_counter() - started) * 1000,
                metadata={"code_state_id": code_state_id, "success": True},
            )
        return result
