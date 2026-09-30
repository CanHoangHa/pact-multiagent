"""Coordination contract adapter for the ALNS secondary baseline."""

from __future__ import annotations

from ..baselines.alns import ALNSConfig, ALNSSolver
from ..contracts import CoordinationInstance, CoordinationResult, RunBudget


class ALNSMethod:
    def __init__(self, config: ALNSConfig | None = None) -> None:
        self.config = config or ALNSConfig()
        self.solver = ALNSSolver(self.config)

    @property
    def name(self) -> str:
        return "alns"

    def run(self, instance: CoordinationInstance, budget: RunBudget) -> CoordinationResult:
        return self.solver.run(instance, budget)


__all__ = ["ALNSConfig", "ALNSMethod"]

