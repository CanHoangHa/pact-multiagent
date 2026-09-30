from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping, Protocol, runtime_checkable

from ..game import (
    AgentId,
    Allocation,
    CandidateSet,
    DelayProvider,
    GameConfig,
    InteractionGraph,
)


DiagnosticValue = bool | int | float | str


@dataclass(frozen=True)
class CoordinationInstance:
    """One immutable problem instance shared unchanged by every method."""

    candidates: Mapping[AgentId, CandidateSet]
    initial_allocation: Allocation
    graph: InteractionGraph
    delays: DelayProvider
    game_config: GameConfig
    activation_order: tuple[AgentId, ...] | None = None
    task_interactions: Mapping[tuple[AgentId, AgentId], float] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        copied_candidates = dict(self.candidates)
        if not copied_candidates:
            raise ValueError("candidates must contain at least one agent")
        if not all(isinstance(agent, AgentId) for agent in copied_candidates):
            raise TypeError("candidate keys must be AgentId values")
        if not all(
            isinstance(candidate_set, CandidateSet)
            for candidate_set in copied_candidates.values()
        ):
            raise TypeError("candidate values must be CandidateSet values")
        if not isinstance(self.initial_allocation, Allocation):
            raise TypeError("initial_allocation must be an Allocation")
        if set(self.initial_allocation.agents) != set(copied_candidates):
            raise ValueError("allocation and candidate agents must match")
        if any(
            self.initial_allocation.bundle_of(agent)
            not in copied_candidates[agent]
            for agent in self.initial_allocation.agents
        ):
            raise ValueError("every initial bundle must belong to its CandidateSet")
        if not isinstance(self.graph, InteractionGraph):
            raise TypeError("graph must implement InteractionGraph")
        if not isinstance(self.delays, DelayProvider):
            raise TypeError("delays must implement DelayProvider")
        if not isinstance(self.game_config, GameConfig):
            raise TypeError("game_config must be a GameConfig")

        activation_order = (
            tuple(sorted(copied_candidates))
            if self.activation_order is None
            else tuple(self.activation_order)
        )
        if not all(isinstance(agent, AgentId) for agent in activation_order):
            raise TypeError("activation_order entries must be AgentId values")
        if len(activation_order) != len(set(activation_order)):
            raise ValueError("activation_order must not contain duplicate agents")
        if set(activation_order) != set(copied_candidates):
            raise ValueError("activation_order must be a permutation of candidate agents")

        copied_interactions: dict[tuple[AgentId, AgentId], float] = {}
        for pair, weight in self.task_interactions.items():
            if (
                not isinstance(pair, tuple)
                or len(pair) != 2
                or not all(isinstance(agent, AgentId) for agent in pair)
            ):
                raise TypeError(
                    "task_interaction keys must be pairs of AgentId values"
                )
            left, right = pair
            if left == right:
                raise ValueError("task_interactions may not contain self-pairs")
            if left not in copied_candidates or right not in copied_candidates:
                raise ValueError("task_interactions may only name candidate agents")
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise TypeError("task interaction weights must be real numbers")
            normalized_weight = float(weight)
            if not math.isfinite(normalized_weight) or normalized_weight < 0:
                raise ValueError(
                    "task interaction weights must be finite and non-negative"
                )
            canonical = (left, right) if left < right else (right, left)
            existing = copied_interactions.get(canonical)
            if existing is not None and not math.isclose(
                existing, normalized_weight, rel_tol=1e-12, abs_tol=1e-12
            ):
                raise ValueError(f"asymmetric task interaction supplied for {canonical}")
            copied_interactions[canonical] = normalized_weight

        object.__setattr__(
            self,
            "candidates",
            MappingProxyType(copied_candidates),
        )
        object.__setattr__(self, "activation_order", activation_order)
        object.__setattr__(
            self,
            "task_interactions",
            MappingProxyType(copied_interactions),
        )

    def task_interaction(self, left: AgentId, right: AgentId) -> float:
        """Frozen abstract interaction weight ``c_ij`` between two tasks."""

        if left == right:
            return 0.0
        pair = (left, right) if left < right else (right, left)
        return self.task_interactions.get(pair, 0.0)


@dataclass(frozen=True)
class RunBudget:
    seed: int
    max_decisions: int
    solver_config: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise TypeError("seed must be an integer")
        if not isinstance(self.max_decisions, int) or isinstance(
            self.max_decisions, bool
        ):
            raise TypeError("max_decisions must be an integer")
        if self.max_decisions < 0:
            raise ValueError("max_decisions must be non-negative")
        if not isinstance(self.solver_config, Mapping):
            raise TypeError("solver_config must be a mapping")
        object.__setattr__(self, "solver_config", MappingProxyType(dict(self.solver_config)))


class TerminationReason(Enum):
    COMPLETED = "completed"
    CONVERGED = "converged"
    # A heuristic no-change threshold is a stopping rule, not a certificate that
    # no improving move exists.
    NO_CHANGE_LIMIT = "no_change_limit"
    BUDGET_EXHAUSTED = "budget_exhausted"
    TIMED_OUT = "timed_out"
    #: The method could not run at all -- a missing solver backend, say.  Distinct from
    #: TIMED_OUT because a timeout produces an incumbent and this produces nothing.
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class CoordinationResult:
    """Method-neutral outcome; evaluators derive costs from the allocation."""

    final_allocation: Allocation
    decisions: int
    termination: TerminationReason
    diagnostics: Mapping[str, DiagnosticValue] = field(default_factory=dict)
    #: Optional decision trajectory.  A one-shot allocator leaves it empty and the
    #: runner writes an outcome trace; PACT fills it and the runner writes the same
    #: outcome trace plus the trajectory that produced it.  Either way the runner is
    #: the only component that turns a transcript into JSONL.
    transcript: "MethodTranscript" = ()

    def __post_init__(self) -> None:
        if not isinstance(self.final_allocation, Allocation):
            raise TypeError("final_allocation must be an Allocation")
        if not isinstance(self.decisions, int) or isinstance(self.decisions, bool):
            raise TypeError("decisions must be an integer")
        if self.decisions < 0:
            raise ValueError("decisions must be non-negative")
        if not isinstance(self.termination, TerminationReason):
            raise TypeError("termination must be a TerminationReason")
        if not isinstance(self.transcript, tuple):
            raise TypeError("transcript must be a tuple of DecisionRecord values")

        copied_diagnostics = dict(self.diagnostics)
        for key, value in copied_diagnostics.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("diagnostic keys must be non-empty strings")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("floating diagnostics must be finite")
            if not isinstance(value, (bool, int, float, str)):
                raise TypeError("diagnostics must contain scalar values")
        object.__setattr__(
            self,
            "diagnostics",
            MappingProxyType(copied_diagnostics),
        )


@runtime_checkable
class CoordinationMethod(Protocol):
    """Runs one allocation method against the common problem boundary."""

    @property
    def name(self) -> str:
        ...

    def run(
        self,
        instance: CoordinationInstance,
        budget: RunBudget,
    ) -> CoordinationResult:
        ...


def validate_coordination_result(
    instance: CoordinationInstance,
    budget: RunBudget,
    result: CoordinationResult,
) -> None:
    """Enforce the feasibility and budget invariants shared by all methods."""

    if not isinstance(result, CoordinationResult):
        raise TypeError("method must return a CoordinationResult")
    if set(result.final_allocation.agents) != set(instance.candidates):
        raise ValueError("result and candidate agents must match")
    if any(
        result.final_allocation.bundle_of(agent) not in instance.candidates[agent]
        for agent in result.final_allocation.agents
    ):
        raise ValueError("every final bundle must belong to its CandidateSet")
    if result.decisions > budget.max_decisions:
        raise ValueError("result exceeds the decision budget")
    validate_transcript(instance, result.transcript)
    committed = [
        record for record in result.transcript if record.kind is DecisionKind.COMMITTED
    ]
    if committed:
        # A trajectory that ends somewhere other than the reported allocation would
        # make the trace and the result two different stories.
        last: dict[str, tuple[str, ...]] = {}
        for record in committed:
            last[record.task_id] = tuple(sorted(record.resources))
        for agent in result.final_allocation.agents:
            final = tuple(
                sorted(
                    resource.value
                    for resource in result.final_allocation.bundle_of(agent)
                )
            )
            if agent.value in last and last[agent.value] != final:
                raise ValueError(
                    f"task {agent.value} ends its transcript on a different placement "
                    "than the final allocation reports"
                )


def run_coordination(
    method: CoordinationMethod,
    instance: CoordinationInstance,
    budget: RunBudget,
) -> CoordinationResult:
    """Run and validate a method through the boundary used by evaluation code."""

    if not isinstance(method, CoordinationMethod):
        raise TypeError("method must implement CoordinationMethod")
    if not isinstance(method.name, str) or not method.name.strip():
        raise ValueError("method name must be a non-empty string")
    if not isinstance(instance, CoordinationInstance):
        raise TypeError("instance must be a CoordinationInstance")
    if not isinstance(budget, RunBudget):
        raise TypeError("budget must be a RunBudget")

    result = method.run(instance, budget)
    validate_coordination_result(instance, budget, result)
    return result


class DecisionKind(Enum):
    """What one entry of a :class:`MethodTranscript` records.

    The vocabulary is deliberately small and maps one-to-one onto canonical event
    types, so a method describes *what it did* and the runner decides *how it is
    written*.  A method that wants a new kind is proposing a protocol change.
    """

    ACTIVATION = "activation"
    CANDIDATE_SCORED = "candidate_scored"
    COMMITTED = "committed"
    REJECTED = "rejected"


@dataclass(frozen=True)
class DecisionRecord:
    """One immutable step of a method's decision trajectory.

    ``CoordinationResult`` used to carry only a final allocation and scalar
    diagnostics, which is enough for a one-shot allocator and not enough for PACT:
    activation order, candidate scores, CAS aborts and ticket fallbacks are evidence
    for the convergence and information-boundary claims, and a scalar count cannot be
    audited.  A record is method-authored data; it is not a log line, and the method
    never formats or writes anything.
    """

    index: int
    kind: DecisionKind
    task_id: str
    action_id: str | None = None
    resources: tuple[str, ...] = ()
    cost: float | None = None
    failure_code: str | None = None
    detail: Mapping[str, DiagnosticValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.index, int) or isinstance(self.index, bool):
            raise TypeError("index must be an integer")
        if self.index < 0:
            raise ValueError("index must be non-negative")
        if not isinstance(self.kind, DecisionKind):
            raise TypeError("kind must be a DecisionKind")
        if not isinstance(self.task_id, str) or not self.task_id.strip():
            raise ValueError("task_id must be a non-empty string")
        if self.action_id is not None and (
            not isinstance(self.action_id, str) or not self.action_id.strip()
        ):
            raise ValueError("action_id must be a non-empty string when present")
        if not isinstance(self.resources, tuple) or not all(
            isinstance(resource, str) and resource for resource in self.resources
        ):
            raise TypeError("resources must be a tuple of non-empty strings")
        if self.cost is not None:
            if isinstance(self.cost, bool) or not isinstance(self.cost, (int, float)):
                raise TypeError("cost must be a real number when present")
            if not math.isfinite(self.cost):
                raise ValueError("cost must be finite")
        # Per-kind obligations.  A record that cannot be replayed into a canonical
        # event is rejected where it is built, not where it is written.
        if self.kind is not DecisionKind.ACTIVATION and self.action_id is None:
            raise ValueError(f"{self.kind.value} records must name their action")
        if self.kind is DecisionKind.CANDIDATE_SCORED and self.cost is None:
            raise ValueError(
                "candidate_scored records must carry the cost they scored; a score "
                "event without its value cannot be audited"
            )
        if self.kind is DecisionKind.COMMITTED and not self.resources:
            raise ValueError(
                "committed records must name the resources the action occupies; the "
                "evaluator reconstructs the trajectory from them"
            )

        copied = dict(self.detail)
        for key, value in copied.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("detail keys must be non-empty strings")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("floating detail values must be finite")
            if not isinstance(value, (bool, int, float, str)):
                raise TypeError("detail values must be scalars")
        object.__setattr__(self, "detail", MappingProxyType(copied))


#: A method's decision trajectory, in the order the method took the steps.
MethodTranscript = tuple[DecisionRecord, ...]


def validate_transcript(
    instance: CoordinationInstance, transcript: MethodTranscript
) -> None:
    """Full transcript check, run before any byte of a trace is written.

    Everything here is decidable from the instance alone, so a method that reports an
    impossible trajectory fails at its own boundary rather than leaving a half-written
    trace behind.
    """

    from ..game import Bundle, ResourceId  # local: keeps the module import-cycle free

    if not isinstance(transcript, tuple):
        raise TypeError("transcript must be a tuple of DecisionRecord values")
    by_task = {
        agent.value: instance.candidates[agent]
        for agent in instance.initial_allocation.agents
    }
    for position, record in enumerate(transcript):
        if not isinstance(record, DecisionRecord):
            raise TypeError("transcript entries must be DecisionRecord values")
        if record.index != position:
            raise ValueError(
                f"transcript index {record.index} at position {position}; indices must "
                "be dense and ordered so a trace can be replayed"
            )
        if record.task_id not in by_task:
            raise ValueError(
                f"transcript names task {record.task_id!r}, which is not in the instance"
            )
        if record.resources:
            bundle = Bundle(ResourceId(value) for value in record.resources)
            if bundle not in by_task[record.task_id]:
                raise ValueError(
                    f"transcript entry {record.index} places task {record.task_id} on "
                    "resources outside its frozen candidate set; a method may only "
                    "choose among the placements the manifest froze"
                )
