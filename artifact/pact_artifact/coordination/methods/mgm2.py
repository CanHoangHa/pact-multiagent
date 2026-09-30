"""Coordination contract adapter for the MGM-2 secondary baseline."""

from __future__ import annotations

from ..baselines.mgm2 import MGM2Config, MGM2Solver, PairwiseFactorization
from ..contracts import CoordinationInstance, CoordinationResult, RunBudget


class MGM2Method:
    def __init__(self, config: MGM2Config | None = None) -> None:
        self.config = config or MGM2Config()
        self.solver = MGM2Solver(self.config)

    @property
    def name(self) -> str:
        return "mgm2"

    def run(self, instance: CoordinationInstance, budget: RunBudget) -> CoordinationResult:
        return self.solver.run(instance, budget)


__all__ = ["MGM2Config", "MGM2Method", "PairwiseFactorization"]

