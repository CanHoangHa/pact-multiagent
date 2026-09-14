from __future__ import annotations

import unittest

from tests.game.fakes import InMemoryInteractionGraph, LinearDelayProvider
from pact_artifact.coordination import (
    CoordinationInstance,
    CoordinationMethod,
    PactMethod,
    PactMethodConfig,
    RunBudget,
    TerminationReason,
    run_coordination,
)
from pact_artifact.game import (
    ActivationPolicy,
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    GameConfig,
    ResourceId,
)


def congestion_fixture() -> CoordinationInstance:
    a, b = ResourceId("a"), ResourceId("b")
    first, second = AgentId("first"), AgentId("second")
    bundle_a, bundle_b = Bundle([a]), Bundle([b])
    candidates = CandidateSet([bundle_a, bundle_b])
    return CoordinationInstance(
        candidates={first: candidates, second: candidates},
        initial_allocation=Allocation({first: bundle_a, second: bundle_a}),
        graph=InMemoryInteractionGraph(),
        delays=LinearDelayProvider(1.0),
        game_config=GameConfig(gamma=0.0),
    )


class PactMethodTests(unittest.TestCase):
    def test_adapter_maps_convergence_and_diagnostics(self) -> None:
        instance = congestion_fixture()
        method = PactMethod()

        self.assertIsInstance(method, CoordinationMethod)
        result = run_coordination(method, instance, RunBudget(17, 20))

        self.assertEqual(result.termination, TerminationReason.CONVERGED)
        self.assertEqual(result.decisions, 3)
        self.assertEqual(result.diagnostics["moves"], 1)
        self.assertEqual(result.diagnostics["cas_failures"], 0)
        self.assertEqual(result.diagnostics["fallback_commits"], 0)
        final_bundles = {
            result.final_allocation.bundle_of(agent)
            for agent in result.final_allocation.agents
        }
        self.assertEqual(len(final_bundles), 2)

    def test_seeded_stochastic_adapter_runs_are_reproducible(self) -> None:
        instance = congestion_fixture()
        method = PactMethod(
            PactMethodConfig(
                temperature=0.8,
                activation_policy=ActivationPolicy.UNIFORM_RANDOM,
            )
        )
        budget = RunBudget(seed=2027, max_decisions=30)

        first = run_coordination(method, instance, budget)
        second = run_coordination(method, instance, budget)

        self.assertEqual(first, second)
        self.assertEqual(first.termination, TerminationReason.BUDGET_EXHAUSTED)
        self.assertEqual(first.decisions, budget.max_decisions)

    def test_method_config_uses_pact_validation(self) -> None:
        with self.assertRaises(TypeError):
            PactMethodConfig(temperature=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            PactMethodConfig(max_cas_attempts=0)


if __name__ == "__main__":
    unittest.main()
