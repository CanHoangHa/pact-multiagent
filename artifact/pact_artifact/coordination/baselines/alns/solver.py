"""ALNS framework adapter and method-neutral result construction."""

from __future__ import annotations

import time

from ....game import Allocation
from ...contracts import (
    CoordinationInstance,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    TerminationReason,
)
from ...workload.demand import action_id_for_resources
from ..common import EvaluationLedger, close, evaluate
from .config import ALNSConfig
from .operators import (
    DESTROY_OPERATORS,
    REPAIR_OPERATORS,
)
from .state import ALNSState


class ALNSSolver:
    """Run the published ``alns`` framework with PACT-specific operators."""

    def __init__(self, config: ALNSConfig | None = None) -> None:
        self.config = config or ALNSConfig()

    def run(
        self, instance: CoordinationInstance, budget: RunBudget
    ) -> CoordinationResult:
        try:
            import numpy as np
            from alns import ALNS
            from alns.accept import SimulatedAnnealing
            from alns.select import RouletteWheel
            from alns.stop import MaxIterations
        except ImportError:
            initial = instance.initial_allocation
            return CoordinationResult(
                final_allocation=initial,
                decisions=0,
                termination=TerminationReason.UNAVAILABLE,
                diagnostics={
                    "method_config_hash": self.config.config_hash,
                    "decision_unit": "completed_iterations",
                    "iterations": 0,
                    "candidate_evaluations": 0,
                    "full_objective_evaluations": 0,
                    "unavailable_reason": "install the optional 'baselines' extra (alns==7.0.0)"
                },
            )

        started = time.perf_counter()
        if budget.max_decisions == 0:
            return CoordinationResult(
                final_allocation=instance.initial_allocation,
                decisions=0,
                termination=TerminationReason.BUDGET_EXHAUSTED,
                diagnostics={
                    "method_config_hash": self.config.config_hash,
                    "decision_unit": "completed_iterations",
                    "objective_evaluations": 0,
                    "full_objective_evaluations": 0,
                    "candidate_evaluations": 0,
                    "evaluation_count": 0,
                    "iterations": 0,
                    "runtime_ms": (time.perf_counter() - started) * 1000.0,
                },
            )
        # Candidate scoring is incremental and must not consume the iteration
        # budget.  The canonical evaluator remains the acceptance/final-cost
        # authority and is counted separately by the ledger.
        ledger = EvaluationLedger()
        initial = ALNSState(
            instance=instance,
            bundles=dict(instance.initial_allocation.items()),
            ledger=ledger,
        )
        initial_cost = initial.objective()
        records: list[DecisionRecord] = []
        counts = {"accepted_worsening": 0, "accepted_improving": 0, "rejected": 0, "best": 0}
        best_cost = initial_cost
        # Keep the incumbent allocation and its scalar cost together.  The
        # framework owns the iteration loop, while this adapter keeps the
        # incumbent coherent for the independent canonical-cost check below.
        best_state = initial.copy()
        completed_iterations = 0

        config = self.config
        alns = ALNS(np.random.default_rng(budget.seed))
        destroy_operators = tuple(
            operator for operator in DESTROY_OPERATORS
            if operator.__name__ in config.destroy_operators
        )
        repair_operators = tuple(
            operator for operator in REPAIR_OPERATORS
            if operator.__name__ in config.repair_operators
        )
        unknown_destroy = set(config.destroy_operators) - {op.__name__ for op in DESTROY_OPERATORS}
        unknown_repair = set(config.repair_operators) - {op.__name__ for op in REPAIR_OPERATORS}
        if unknown_destroy or unknown_repair:
            raise ValueError(f"unknown ALNS operators: {sorted(unknown_destroy | unknown_repair)}")
        for operator in destroy_operators:
            alns.add_destroy_operator(operator, name=operator.__name__)
        for operator in repair_operators:
            alns.add_repair_operator(operator, name=operator.__name__)

        _record_state(
            records,
            initial,
            initial_cost,
            "initial",
            evaluation_count=ledger.objective_evaluations,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )
        select = RouletteWheel(
            list(config.operator_scores),
            config.roulette_decay,
            len(destroy_operators),
            len(repair_operators),
        )
        accept = SimulatedAnnealing(
            config.start_temperature,
            config.end_temperature,
            config.cooling,
            method="exponential",
        )
        target_iterations = min(config.max_iterations, budget.max_decisions)
        stop = MaxIterations(target_iterations)

        def record_best(state: ALNSState, rng, **kwargs) -> None:
            del rng, kwargs
            nonlocal best_cost, best_state, completed_iterations
            value = state.objective()
            if value < best_cost:
                best_cost = value
                best_state = state.copy()
            counts["best"] += 1
            completed_iterations = max(completed_iterations, state.iteration)
            _record_state(
                records,
                state,
                value,
                "best",
                evaluation_count=ledger.objective_evaluations,
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
            )

        def record_better(state: ALNSState, rng, **kwargs) -> None:
            nonlocal completed_iterations
            del rng, kwargs
            counts["accepted_improving"] += 1
            completed_iterations = max(completed_iterations, state.iteration)

        def record_accept(state: ALNSState, rng, **kwargs) -> None:
            nonlocal completed_iterations
            del rng, kwargs
            counts["accepted_worsening"] += 1
            completed_iterations = max(completed_iterations, state.iteration)

        def record_reject(state: ALNSState, rng, **kwargs) -> None:
            nonlocal completed_iterations
            del rng, kwargs
            counts["rejected"] += 1
            completed_iterations = max(completed_iterations, state.iteration)

        alns.on_best(record_best)
        alns.on_better(record_better)
        alns.on_accept(record_accept)
        alns.on_reject(record_reject)
        result = alns.iterate(
            initial,
            select,
            accept,
            stop,
            fraction=config.destroy_fraction,
        )
        # ``result.best_state`` is a framework-owned state.  Copy it so a
        # later framework mutation cannot invalidate the returned incumbent.
        best_state = result.best_state.copy()
        best_cost = best_state.objective()
        final = best_state.to_allocation()
        # Recompute the returned incumbent independently.  This deliberately
        # calls the canonical evaluator instead of trusting the framework's
        # cached objective value.
        final_cost = evaluate(instance, final, ledger)
        if not close(final_cost, best_cost):
            raise AssertionError(
                "ALNS canonical final cost disagrees with the framework incumbent"
            )
        iterations = max(
            completed_iterations,
            len(result.statistics.objectives) - 1,
        )
        termination = (
            TerminationReason.BUDGET_EXHAUSTED
            if target_iterations < config.max_iterations
            else TerminationReason.COMPLETED
        )
        diagnostics = {
            "method_config_hash": config.config_hash,
            "decision_unit": "completed_iterations",
            "initial_cost": initial_cost,
            "final_cost": final_cost,
            "best_cost": best_cost,
            "objective_evaluations": ledger.objective_evaluations,
            "full_objective_evaluations": ledger.objective_evaluations,
            "candidate_evaluations": ledger.candidate_evaluations,
            "evaluation_count": ledger.objective_evaluations,
            "iterations": iterations,
            "destroy_fraction": config.destroy_fraction,
            "sa_start_temperature": config.start_temperature,
            "sa_end_temperature": config.end_temperature,
            "sa_cooling": config.cooling,
            "sa_temperature_after_horizon": max(
                config.end_temperature,
                config.start_temperature * config.cooling ** config.max_iterations,
            ),
            "roulette_decay": config.roulette_decay,
            "accepted_worsening_moves": counts["accepted_worsening"],
            "accepted_improving_moves": counts["accepted_improving"],
            "rejected_moves": counts["rejected"],
            "best_improvements": counts["best"],
            "runtime_ms": (time.perf_counter() - started) * 1000.0,
        }
        return CoordinationResult(
            final_allocation=final,
            decisions=iterations,
            termination=termination,
            diagnostics=diagnostics,
            transcript=tuple(records),
        )


def _record_state(
    records: list[DecisionRecord],
    state: ALNSState,
    cost: float,
    outcome: str,
    *,
    evaluation_count: int,
    elapsed_ms: float,
) -> None:
    """Record sparse best-so-far checkpoints using the existing event vocabulary."""

    agent = sorted(state.bundles)[0]
    bundle = state.bundles[agent]
    action = _action_id(bundle)
    records.append(
        DecisionRecord(
            index=len(records),
            kind=DecisionKind.ACTIVATION,
            task_id=agent.value,
            detail={
                "algorithm": "alns",
                "phase": "iteration",
                "iteration": state.iteration,
                "destroy_operator": state.destroy_operator,
                "repair_operator": state.repair_operator,
                "outcome": outcome,
                "best_cost": cost,
                "evaluation_count": evaluation_count,
                "elapsed_ms": elapsed_ms,
            },
        )
    )
    records.append(
        DecisionRecord(
            index=len(records),
            kind=DecisionKind.CANDIDATE_SCORED,
            task_id=agent.value,
            action_id=action,
            resources=tuple(resource.value for resource in bundle),
            cost=cost,
            detail={
                "algorithm": "alns",
                "phase": "best_so_far",
                "iteration": state.iteration,
                "best_cost": cost,
                "evaluation_count": evaluation_count,
                "elapsed_ms": elapsed_ms,
            },
        )
    )


def _action_id(bundle) -> str:
    return action_id_for_resources(resource.value for resource in bundle)
