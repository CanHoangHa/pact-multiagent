from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Protocol, runtime_checkable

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
        object.__setattr__(
            self,
            "candidates",
            MappingProxyType(copied_candidates),
        )


@dataclass(frozen=True)
class RunBudget:
    seed: int
    max_decisions: int

    def __post_init__(self) -> None:
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise TypeError("seed must be an integer")
        if not isinstance(self.max_decisions, int) or isinstance(
            self.max_decisions, bool
        ):
            raise TypeError("max_decisions must be an integer")
        if self.max_decisions < 0:
            raise ValueError("max_decisions must be non-negative")


class TerminationReason(Enum):
    COMPLETED = "completed"
    CONVERGED = "converged"
    BUDGET_EXHAUSTED = "budget_exhausted"
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class CoordinationResult:
    """Method-neutral outcome; evaluators derive costs from the allocation."""

    final_allocation: Allocation
    decisions: int
    termination: TerminationReason
    diagnostics: Mapping[str, DiagnosticValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.final_allocation, Allocation):
            raise TypeError("final_allocation must be an Allocation")
        if not isinstance(self.decisions, int) or isinstance(self.decisions, bool):
            raise TypeError("decisions must be an integer")
        if self.decisions < 0:
            raise ValueError("decisions must be non-negative")
        if not isinstance(self.termination, TerminationReason):
            raise TypeError("termination must be a TerminationReason")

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
