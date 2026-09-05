from __future__ import annotations

import random
from dataclasses import dataclass

from ..game import ActivationPolicy, PactEngine, PactRunConfig

from .contracts import (
    CoordinationInstance,
    CoordinationResult,
    RunBudget,
    TerminationReason,
)


@dataclass(frozen=True)
class PactMethodConfig:
    epsilon: float = 0.0
    temperature: float = 0.0
    max_cas_attempts: int = 3
    activation_policy: ActivationPolicy = ActivationPolicy.ROUND_ROBIN

    def __post_init__(self) -> None:
        self._run_config(0)

    def _run_config(self, max_decisions: int) -> PactRunConfig:
        return PactRunConfig(
            max_activations=max_decisions,
            epsilon=self.epsilon,
            temperature=self.temperature,
            max_cas_attempts=self.max_cas_attempts,
            activation_policy=self.activation_policy,
        )


class PactMethod:
    """Adapts ``PactEngine`` to the method-neutral coordination contract."""

    def __init__(self, config: PactMethodConfig | None = None) -> None:
        if config is None:
            config = PactMethodConfig()
        if not isinstance(config, PactMethodConfig):
            raise TypeError("config must be a PactMethodConfig")
        self._config = config

    @property
    def name(self) -> str:
        return "pact"

    def run(
        self,
        instance: CoordinationInstance,
        budget: RunBudget,
    ) -> CoordinationResult:
        if not isinstance(instance, CoordinationInstance):
            raise TypeError("instance must be a CoordinationInstance")
        if not isinstance(budget, RunBudget):
            raise TypeError("budget must be a RunBudget")

        engine = PactEngine(
            instance.candidates,
            instance.graph,
            instance.delays,
            instance.game_config,
            instance.initial_allocation,
        )
        result = engine.run(
            self._config._run_config(budget.max_decisions),
            random.Random(budget.seed),
        )
        termination = (
            TerminationReason.CONVERGED
            if result.converged
            else TerminationReason.BUDGET_EXHAUSTED
        )
        return CoordinationResult(
            final_allocation=result.allocation,
            decisions=result.activations,
            termination=termination,
            diagnostics={
                "moves": result.moves,
                "cas_failures": result.cas_failures,
                "fallback_commits": result.fallback_commits,
            },
        )
