from __future__ import annotations

import math
import unittest
from typing import cast

from tests.game.fakes import InMemoryInteractionGraph, LinearDelayProvider
from pact_artifact.coordination import (
    CoordinationInstance,
    CoordinationMethod,
    CoordinationResult,
    RunBudget,
    TerminationReason,
    run_coordination,
)
from pact_artifact.game import AgentId, Allocation, Bundle, CandidateSet, GameConfig, ResourceId


def instance_fixture() -> CoordinationInstance:
    resource = ResourceId("r")
    agent = AgentId("agent")
    bundle = Bundle([resource])
    return CoordinationInstance(
        candidates={agent: CandidateSet([bundle])},
        initial_allocation=Allocation({agent: bundle}),
        graph=InMemoryInteractionGraph(),
        delays=LinearDelayProvider(1.0),
        game_config=GameConfig(),
    )


class StaticMethod:
    @property
    def name(self) -> str:
        return "static"

    def run(
        self,
        instance: CoordinationInstance,
        budget: RunBudget,
    ) -> CoordinationResult:
        return CoordinationResult(
            final_allocation=instance.initial_allocation,
            decisions=0,
            termination=TerminationReason.COMPLETED,
            diagnostics={"seed": budget.seed},
        )


class ContractTests(unittest.TestCase):
    def test_instance_copies_candidates_and_requires_feasible_initial_state(
        self,
    ) -> None:
        resource = ResourceId("r")
        agent = AgentId("agent")
        bundle = Bundle([resource])
        candidates = {agent: CandidateSet([bundle])}
        instance = CoordinationInstance(
            candidates,
            Allocation({agent: bundle}),
            InMemoryInteractionGraph(),
            LinearDelayProvider(1.0),
            GameConfig(),
        )
        candidates.clear()

        self.assertEqual(tuple(instance.candidates), (agent,))
        mutable_view = cast(dict[AgentId, CandidateSet], instance.candidates)
        with self.assertRaises(TypeError):
            mutable_view[agent] = CandidateSet([bundle])
        with self.assertRaises(ValueError):
            CoordinationInstance(
                {agent: CandidateSet([bundle])},
                Allocation({agent: Bundle([ResourceId("other")])}),
                InMemoryInteractionGraph(),
                LinearDelayProvider(1.0),
                GameConfig(),
            )

    def test_run_budget_rejects_invalid_values(self) -> None:
        self.assertEqual(RunBudget(seed=-7, max_decisions=0).seed, -7)
        for seed in (True, 1.5, "1"):
            with self.subTest(seed=seed), self.assertRaises(TypeError):
                RunBudget(seed=seed, max_decisions=1)  # type: ignore[arg-type]
        for decisions in (True, 1.5):
            with self.subTest(decisions=decisions), self.assertRaises(TypeError):
                RunBudget(seed=1, max_decisions=decisions)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            RunBudget(seed=1, max_decisions=-1)

    def test_result_copies_scalar_diagnostics(self) -> None:
        instance = instance_fixture()
        diagnostics = {"score": 1.5}
        result = CoordinationResult(
            instance.initial_allocation,
            decisions=0,
            termination=TerminationReason.COMPLETED,
            diagnostics=diagnostics,
        )
        diagnostics["score"] = 9.0

        self.assertEqual(result.diagnostics["score"], 1.5)
        mutable_view = cast(dict[str, object], result.diagnostics)
        with self.assertRaises(TypeError):
            mutable_view["score"] = 2.0
        with self.assertRaises(ValueError):
            CoordinationResult(
                instance.initial_allocation,
                0,
                TerminationReason.COMPLETED,
                {"score": math.inf},
            )

    def test_runner_accepts_a_conforming_method(self) -> None:
        instance = instance_fixture()
        method = StaticMethod()

        self.assertIsInstance(method, CoordinationMethod)
        result = run_coordination(method, instance, RunBudget(7, 1))

        self.assertEqual(result.final_allocation, instance.initial_allocation)
        self.assertEqual(result.diagnostics["seed"], 7)

    def test_runner_rejects_infeasible_and_over_budget_results(self) -> None:
        instance = instance_fixture()
        agent = instance.initial_allocation.agents[0]

        class InfeasibleMethod:
            name = "infeasible"

            def run(
                self,
                instance: CoordinationInstance,
                budget: RunBudget,
            ) -> CoordinationResult:
                return CoordinationResult(
                    Allocation({agent: Bundle([ResourceId("outside")])}),
                    decisions=0,
                    termination=TerminationReason.COMPLETED,
                )

        with self.assertRaises(ValueError):
            run_coordination(InfeasibleMethod(), instance, RunBudget(1, 1))

        class OverBudgetMethod:
            name = "over-budget"

            def run(
                self,
                instance: CoordinationInstance,
                budget: RunBudget,
            ) -> CoordinationResult:
                return CoordinationResult(
                    instance.initial_allocation,
                    decisions=budget.max_decisions + 1,
                    termination=TerminationReason.BUDGET_EXHAUSTED,
                )

        with self.assertRaises(ValueError):
            run_coordination(OverBudgetMethod(), instance, RunBudget(1, 1))


if __name__ == "__main__":
    unittest.main()
