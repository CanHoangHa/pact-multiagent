from __future__ import annotations

import random
from dataclasses import dataclass

from ..game import ActivationPolicy, PactEngine, PactRunConfig
from ..game.instrumentation import ActivationEvent, CommitMode
from .workload.demand import action_id_for_resources

from .contracts import (
    CoordinationInstance,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    TerminationReason,
)


class _TranscriptSink:
    """Turns engine activations into contract ``DecisionRecord`` values.

    PACT is the one method whose *trajectory* is evidence: the convergence claim is
    about how many improving commits happen, and the information-boundary claim is about
    what an activation reads.  A scalar count cannot support either, so every activation
    becomes an activation record plus, where one occurred, a commit or a rejection.

    CAS aborts and ticket fallbacks are recorded with their structured codes rather than
    summarized, because the plan treats the fallback as a guarantee-weakening event and
    a reader must be able to count them.
    """

    def __init__(self) -> None:
        self.records: list[DecisionRecord] = []

    def record(self, event: ActivationEvent) -> None:
        index = len(self.records)
        task_id = event.agent.value
        self.records.append(
            DecisionRecord(
                index=index,
                kind=DecisionKind.ACTIVATION,
                task_id=task_id,
                detail={
                    "activation": event.activation,
                    "temperature": event.temperature,
                    "cas_failures": event.cas_failures,
                },
            )
        )
        index += 1

        for abort in event.cas_aborts:
            resources = tuple(resource.value for resource in abort.selected_bundle)
            action = action_id_for_resources(resources)
            self.records.append(
                DecisionRecord(
                    index=index,
                    kind=DecisionKind.CANDIDATE_SCORED,
                    task_id=task_id,
                    action_id=action,
                    resources=resources,
                    cost=abort.selected_cost,
                    detail={"selected": True, "cas_attempt": abort.attempt},
                )
            )
            index += 1
            self.records.append(
                DecisionRecord(
                    index=index,
                    kind=DecisionKind.REJECTED,
                    task_id=task_id,
                    action_id=action,
                    resources=resources,
                    cost=abort.selected_cost,
                    failure_code="cas_version_conflict",
                    detail={"cas_attempt": abort.attempt},
                )
            )
            index += 1

        selected = tuple(resource.value for resource in event.selected_bundle)
        action = action_id_for_resources(selected)
        self.records.append(
            DecisionRecord(
                index=index,
                kind=DecisionKind.CANDIDATE_SCORED,
                task_id=task_id,
                action_id=action,
                resources=selected,
                cost=event.scored_selected_cost,
                detail={"selected": True},
            )
        )
        index += 1

        if event.commit_mode is CommitMode.NONE:
            # An activation that scored its candidates and stayed put: the engine found
            # no epsilon-improving move.  Recorded as a rejection so the trace shows the
            # activation was spent, which is what the convergence bound counts.
            self.records.append(
                DecisionRecord(
                    index=index,
                    kind=DecisionKind.REJECTED,
                    task_id=task_id,
                    action_id=action,
                    cost=event.scored_selected_cost,
                    detail={
                        "reason": "no_improving_move",
                        "scored_current_cost": event.scored_current_cost,
                    },
                )
            )
            return

        detail = {
            "commit_mode": event.commit_mode.value,
            "cas_failures": event.cas_failures,
            "moved": event.moved,
        }
        if event.potential_delta is not None:
            detail["potential_delta"] = event.potential_delta
        self.records.append(
            DecisionRecord(
                index=index,
                kind=DecisionKind.COMMITTED,
                task_id=task_id,
                action_id=action,
                resources=selected,
                cost=event.scored_selected_cost,
                detail=detail,
            )
        )


@dataclass(frozen=True)
class PactMethodConfig:
    epsilon: float = 0.0
    temperature: float = 0.0
    max_cas_attempts: int = 3
    activation_policy: ActivationPolicy = ActivationPolicy.ROUND_ROBIN
    congestion_price_enabled: bool = True
    conflict_price_enabled: bool = True

    def __post_init__(self) -> None:
        self._run_config(0)

    def _run_config(self, max_decisions: int) -> PactRunConfig:
        return PactRunConfig(
            max_activations=max_decisions,
            epsilon=self.epsilon,
            temperature=self.temperature,
            max_cas_attempts=self.max_cas_attempts,
            activation_policy=self.activation_policy,
            congestion_price_enabled=self.congestion_price_enabled,
            conflict_price_enabled=self.conflict_price_enabled,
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
            activation_order=instance.activation_order,
        )
        sink = _TranscriptSink()
        result = engine.run(
            self._config._run_config(budget.max_decisions),
            random.Random(budget.seed),
            event_sink=sink,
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
                "activations": result.activations,
            },
            transcript=tuple(sink.records),
        )


class PactNoPrices(PactMethod):
    """RQ3 ablation: private costs only, with neither externality price."""

    def __init__(self) -> None:
        super().__init__(
            PactMethodConfig(
                congestion_price_enabled=False,
                conflict_price_enabled=False,
            )
        )

    @property
    def name(self) -> str:
        return "pact_no_prices"


class PactCongestionOnly(PactMethod):
    """RQ3 ablation: congestion externality price, no conflict toll."""

    def __init__(self) -> None:
        super().__init__(PactMethodConfig(conflict_price_enabled=False))

    @property
    def name(self) -> str:
        return "pact_congestion_only"


class PactConflictOnly(PactMethod):
    """RQ3 ablation: conflict externality price, no congestion toll."""

    def __init__(self) -> None:
        super().__init__(PactMethodConfig(congestion_price_enabled=False))

    @property
    def name(self) -> str:
        return "pact_conflict_only"


class PactLogLinear(PactMethod):
    """RQ3 ablation: both prices with the pre-declared log-linear temperature."""

    TEMPERATURE = 1.0

    def __init__(self) -> None:
        super().__init__(PactMethodConfig(temperature=self.TEMPERATURE))

    @property
    def name(self) -> str:
        return "pact_log_linear"
