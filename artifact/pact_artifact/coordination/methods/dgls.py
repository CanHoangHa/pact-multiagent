from __future__ import annotations

from ..baselines.dgls import DGLSConfig, DGLSSolver
from ..contracts import CoordinationInstance, CoordinationResult, RunBudget


class DGLSMethod:
    def __init__(self, config: DGLSConfig | None = None) -> None:
        self.config = config or DGLSConfig()
        self.solver = DGLSSolver(self.config)

    @property
    def name(self) -> str:
        return "dgls"

    def run(self, instance: CoordinationInstance, budget: RunBudget) -> CoordinationResult:
        return self.solver.run(instance, budget)


__all__ = ["DGLSConfig", "DGLSMethod"]
