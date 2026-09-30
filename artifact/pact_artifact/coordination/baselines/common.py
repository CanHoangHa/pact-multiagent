"""Small, pure helpers shared by the two established baselines."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from ...game import AgentId, Allocation, Bundle, system_cost
from ..contracts import CoordinationInstance


@dataclass
class EvaluationLedger:
    """Counters for effort diagnostics; the common evaluator remains authoritative."""

    max_objective_evaluations: int | None = None
    objective_evaluations: int = 0
    candidate_evaluations: int = 0
    unilateral_candidate_evaluations: int = 0
    joint_candidate_evaluations: int = 0
    full_evaluations: int = 0

    def record_candidate(self, count: int = 1) -> None:
        if count < 0:
            raise ValueError("candidate count must be non-negative")
        self.candidate_evaluations += count

    def record_unilateral_candidate(self, count: int = 1) -> None:
        self.record_candidate(count)
        self.unilateral_candidate_evaluations += count

    def record_joint_candidate(self, count: int = 1) -> None:
        self.record_candidate(count)
        self.joint_candidate_evaluations += count

    def record_objective(self) -> None:
        if (
            self.max_objective_evaluations is not None
            and self.objective_evaluations >= self.max_objective_evaluations
        ):
            raise EvaluationBudgetExceeded
        self.objective_evaluations += 1
        self.full_evaluations += 1


class EvaluationBudgetExceeded(RuntimeError):
    """Internal signal for stopping an external framework at an exact budget."""


def as_allocation(bundles: Mapping[AgentId, Bundle]) -> Allocation:
    """Build a complete immutable allocation at one boundary."""

    return Allocation(dict(bundles))


def evaluate(
    instance: CoordinationInstance,
    allocation: Allocation,
    ledger: EvaluationLedger | None = None,
) -> float:
    """Evaluate with the exact objective used by the project evaluator."""

    if ledger is not None:
        ledger.record_objective()
    return system_cost(
        allocation,
        instance.graph,
        instance.delays,
        instance.game_config.gamma,
    )


def close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-9)
