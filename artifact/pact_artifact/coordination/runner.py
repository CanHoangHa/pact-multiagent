"""AllocationRunner: the one path from a frozen episode to canonical evidence.

Every confirmatory method runs through here, so the trace a method produces is a
function of the shared contract and not of the method's own logging taste.  The runner
owns the events; a method owns only its :class:`CoordinationResult`.

Determinism: given the same manifest, parameters, method and seed, the emitted bytes are
identical.  The clock is injectable for that reason, and the runner never reads wall
time by default.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..game import system_cost
from .adapter import AdaptedEpisode, action_id, bundle_key
from .contracts import CoordinationMethod, RunBudget, run_coordination
from .trace import JsonlTraceWriter, RunIdentity, counting_clock


@dataclass(frozen=True)
class RunOutcome:
    """Where the evidence landed, and the identity that names it."""

    trace_path: Path
    identity: RunIdentity
    decisions: int
    termination: str
    events_written: int


class AllocationRunner:
    """Runs one method against one adapted episode and writes canonical JSONL."""

    def __init__(
        self,
        episode: AdaptedEpisode,
        *,
        run_id: str,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.episode = episode
        self.run_id = run_id
        self._clock_factory = clock if clock is not None else counting_clock

    def identity_for(self, method_name: str) -> RunIdentity:
        return RunIdentity(
            run_id=self.run_id,
            episode_id=self.episode.manifest.episode_id,
            method=method_name,
            seed=self.episode.manifest.seed,
            manifest_checksum=self.episode.manifest.checksum(),
            parameters_checksum=self.episode.parameters.checksum,
        )

    def run(
        self,
        method: CoordinationMethod,
        trace_path: str | Path,
        *,
        max_decisions: int | None = None,
    ) -> RunOutcome:
        instance = self.episode.instance
        manifest = self.episode.manifest
        budget = RunBudget(
            seed=manifest.seed,
            max_decisions=(
                max_decisions
                if max_decisions is not None
                else 64 * len(manifest.tasks)
            ),
        )
        identity = self.identity_for(method.name)
        clock = self._clock_factory() if callable(self._clock_factory) else None

        with JsonlTraceWriter(trace_path, identity=identity, clock=clock) as sink:
            sink.emit(
                "episode_started",
                metadata={
                    "task_count": manifest.task_count,
                    "manifest_checksum": identity.manifest_checksum,
                    "parameters_checksum": identity.parameters_checksum,
                    "gamma": self.episode.parameters.gamma,
                    "repository": manifest.repository,
                    "revision": manifest.revision,
                    "routable_conflict_share": manifest.routable.share,
                    "x_max": manifest.routable.x_max,
                },
            )

            try:
                result = run_coordination(method, instance, budget)
            except Exception as error:
                sink.emit(
                    "failure",
                    outcome="failed",
                    failure_code="internal_error",
                    metadata={"stage": "method", "error": type(error).__name__},
                )
                sink.emit(
                    "episode_finished",
                    outcome="failed",
                    failure_code="internal_error",
                    metadata={"status": "failed", "committed_tasks": 0},
                )
                raise

            for index, (agent, bundle) in enumerate(result.final_allocation.items()):
                task_id = agent.value
                placement = self.episode.placement_of[(task_id, bundle_key(bundle))]
                sink.emit(
                    "placement_committed",
                    task_id=task_id,
                    action_id=action_id(placement),
                    resources=tuple(resource.value for resource in bundle),
                    metadata={
                        "decision_index": index,
                        "workspace_id": placement.workspace_id,
                        "worker_id": placement.worker_id,
                    },
                )

            terminated = result.termination.value
            sink.emit(
                "method_converged" if terminated in {"converged", "completed"} else "method_terminated",
                metadata={
                    "decisions": result.decisions,
                    "termination": terminated,
                    **{key: value for key, value in result.diagnostics.items()},
                },
            )
            sink.emit(
                "episode_finished",
                metadata={
                    "status": "completed",
                    "committed_tasks": len(result.final_allocation.agents),
                    # Recorded for cross-checking only; the evaluator recomputes this
                    # from the committed placements and must agree.
                    "system_cost_reference": system_cost(
                        result.final_allocation,
                        instance.graph,
                        instance.delays,
                        instance.game_config.gamma,
                    ),
                },
            )
            written = sink.events_written

        return RunOutcome(
            trace_path=Path(trace_path),
            identity=identity,
            decisions=result.decisions,
            termination=terminated,
            events_written=written,
        )
