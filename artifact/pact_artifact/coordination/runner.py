"""AllocationRunner: the one path from a frozen episode to canonical evidence.

Every confirmatory method runs through here, so the trace a method produces is a
function of the shared contract and not of the method's own logging taste.  The runner
owns the events; a method owns its :class:`CoordinationResult` and, optionally, the
:class:`MethodTranscript` describing how it got there.

Two rules the rest of the harness depends on:

* a method never writes a byte.  A trajectory reaches the trace only by being recorded
  as ``DecisionRecord`` values that this module replays;
* the final allocation is written as ``placement_committed`` events carrying
  ``final: true``, exactly one per task, after any trajectory events.  The evaluator
  reads those and treats earlier commits as audit history.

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
from .contracts import (
    CoordinationMethod,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    run_coordination,
)
from .trace import JsonlTraceWriter, RunIdentity, counting_clock

#: A factory, not a clock: every run needs its own clock state, and sharing one counter
#: across runs would make the second run's timestamps depend on the first.
ClockFactory = Callable[[], Callable[[], float]]

#: Kind -> canonical event type.  The runner owns this mapping so a method cannot
#: choose which event type its decision becomes.
_EVENT_TYPE = {
    DecisionKind.ACTIVATION: "activation_started",
    DecisionKind.CANDIDATE_SCORED: "candidate_scored",
    DecisionKind.COMMITTED: "placement_committed",
    DecisionKind.REJECTED: "placement_rejected",
}


class TraceAlreadyExists(FileExistsError):
    """Raised when a run would land on top of existing canonical evidence."""


@dataclass(frozen=True)
class RunOutcome:
    """Where the evidence landed, and the identity that names it."""

    trace_path: Path
    identity: RunIdentity
    decisions: int
    termination: str
    events_written: int
    transcript_length: int


class AllocationRunner:
    """Runs one method against one adapted episode and writes canonical JSONL."""

    def __init__(
        self,
        episode: AdaptedEpisode,
        *,
        run_id: str,
        clock_factory: ClockFactory = counting_clock,
    ) -> None:
        if not callable(clock_factory):
            raise TypeError(
                "clock_factory must be a zero-argument callable returning a clock; "
                "pass `counting_clock`, not `counting_clock()`"
            )
        self.episode = episode
        self.run_id = run_id
        self._clock_factory = clock_factory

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
        destination = Path(trace_path)
        if destination.exists():
            raise TraceAlreadyExists(
                f"{destination} already holds canonical evidence. Raw traces are "
                "append-only: use a new run_id rather than overwriting a run."
            )

        instance = self.episode.instance
        manifest = self.episode.manifest
        budget = RunBudget(
            seed=manifest.seed,
            max_decisions=(
                max_decisions if max_decisions is not None else 64 * len(manifest.tasks)
            ),
        )
        identity = self.identity_for(method.name)

        with JsonlTraceWriter(
            destination, identity=identity, clock=self._clock_factory()
        ) as sink:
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

            self._replay_transcript(sink, result)
            self._write_settled_allocation(sink, result)

            terminated = result.termination.value
            sink.emit(
                "method_converged"
                if terminated in {"converged", "completed"}
                else "method_terminated",
                metadata={
                    "decisions": result.decisions,
                    "termination": terminated,
                    "transcript_length": len(result.transcript),
                    **dict(result.diagnostics),
                },
            )
            sink.emit(
                "episode_finished",
                metadata={
                    "status": "completed",
                    "committed_tasks": len(result.final_allocation.agents),
                    # Recorded for cross-checking only; the evaluator recomputes this
                    # from the settled placements and must agree.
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
            trace_path=destination,
            identity=identity,
            decisions=result.decisions,
            termination=terminated,
            events_written=written,
            transcript_length=len(result.transcript),
        )

    # -- trace writing ---------------------------------------------------------

    def _replay_transcript(
        self, sink: JsonlTraceWriter, result: CoordinationResult
    ) -> None:
        """Turn method-authored decisions into canonical events, in order."""

        for record in result.transcript:
            metadata: dict = {"decision_index": record.index, **dict(record.detail)}
            if record.cost is not None:
                metadata["candidate_cost"] = record.cost
            if record.kind is DecisionKind.COMMITTED:
                metadata.update(self._placement_metadata(record.task_id, record.resources))
                metadata["final"] = False
            sink.emit(
                _EVENT_TYPE[record.kind],
                outcome="rejected" if record.kind is DecisionKind.REJECTED else "ok",
                failure_code=record.failure_code,
                task_id=record.task_id,
                action_id=record.action_id,
                resources=record.resources,
                metadata=metadata,
            )

    def _write_settled_allocation(
        self, sink: JsonlTraceWriter, result: CoordinationResult
    ) -> None:
        """Exactly one ``final`` commit per task; this is what the evaluator reads."""

        offset = len(result.transcript)
        for index, (agent, bundle) in enumerate(result.final_allocation.items()):
            task_id = agent.value
            placement = self.episode.placement_of[(task_id, bundle_key(bundle))]
            sink.emit(
                "placement_committed",
                task_id=task_id,
                action_id=action_id(placement),
                resources=tuple(resource.value for resource in bundle),
                metadata={
                    "decision_index": offset + index,
                    "workspace_id": placement.workspace_id,
                    "worker_id": placement.worker_id,
                    "final": True,
                },
            )

    def _placement_metadata(self, task_id: str, resources: tuple[str, ...]) -> dict:
        from ..game import Bundle, ResourceId

        bundle = Bundle(ResourceId(value) for value in resources)
        placement = self.episode.placement_of[(task_id, bundle_key(bundle))]
        return {
            "workspace_id": placement.workspace_id,
            "worker_id": placement.worker_id,
        }
