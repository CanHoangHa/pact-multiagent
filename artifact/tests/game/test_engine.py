from __future__ import annotations

import random
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from .fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from pact_artifact.game import (
    ActivationPolicy,
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    CommitMode,
    GameConfig,
    PactEngine,
    PactRunConfig,
    ResourceId,
)


class FixedRandom:
    def __init__(self, draw: float) -> None:
        self._draw = draw

    def random(self) -> float:
        return self._draw


class SynchronizingDelayProvider:
    def __init__(self, parties: int) -> None:
        self._barrier = threading.Barrier(parties)
        self._local = threading.local()

    def delay(self, resource: ResourceId, occupancy: int) -> float:
        if not getattr(self._local, "synchronized", False):
            self._local.synchronized = True
            self._barrier.wait(timeout=2.0)
        return float(occupancy)


class PactEngineTests(unittest.TestCase):
    def test_rejects_invalid_candidate_and_initial_allocation_boundaries(
        self,
    ) -> None:
        resource, other = ResourceId("r"), ResourceId("other")
        agent, unexpected = AgentId("agent"), AgentId("unexpected")
        bundle = Bundle([resource])
        graph = InMemoryInteractionGraph()
        delays = LinearDelayProvider(1.0)
        game_config = GameConfig()

        with self.assertRaises(ValueError):
            PactEngine({}, graph, delays, game_config)
        with self.assertRaises(ValueError):
            PactEngine(
                {agent: CandidateSet([bundle])},
                graph,
                delays,
                game_config,
                Allocation({unexpected: bundle}),
            )
        with self.assertRaises(ValueError):
            PactEngine(
                {agent: CandidateSet([bundle])},
                graph,
                delays,
                game_config,
                Allocation({agent: Bundle([other])}),
            )

    def test_initializes_each_agent_with_the_smallest_deterministic_bundle(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        agent = AgentId("agent")
        engine = PactEngine(
            {
                agent: CandidateSet(
                    [Bundle([a, b]), Bundle([b]), Bundle([a])]
                )
            },
            InMemoryInteractionGraph(),
            LinearDelayProvider(1.0),
            GameConfig(),
        )

        self.assertEqual(engine.allocation.bundle_of(agent), Bundle([a]))

    def test_round_robin_best_response_stops_after_a_settled_full_round(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        first, second = AgentId("first"), AgentId("second")
        bundle_a, bundle_b = Bundle([a]), Bundle([b])
        candidates = {
            first: CandidateSet([bundle_a, bundle_b]),
            second: CandidateSet([bundle_a, bundle_b]),
        }
        engine = PactEngine(
            candidates,
            InMemoryInteractionGraph(),
            LinearDelayProvider(1.0),
            GameConfig(gamma=0.0),
            Allocation({first: bundle_a, second: bundle_a}),
        )

        result = engine.run(PactRunConfig(max_activations=20))

        self.assertTrue(result.converged)
        self.assertEqual(result.moves, 1)
        self.assertEqual(result.activations, 3)
        self.assertEqual(result.cas_failures, 0)
        self.assertEqual(result.fallback_commits, 0)
        self.assertEqual(
            {result.allocation.bundle_of(agent) for agent in (first, second)},
            {bundle_a, bundle_b},
        )

    def test_concurrent_activations_recompute_after_a_cas_failure(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        first, second = AgentId("first"), AgentId("second")
        bundle_a, bundle_b = Bundle([a]), Bundle([b])
        candidates = {
            first: CandidateSet([bundle_a, bundle_b]),
            second: CandidateSet([bundle_a, bundle_b]),
        }
        engine = PactEngine(
            candidates,
            InMemoryInteractionGraph(),
            SynchronizingDelayProvider(2),
            GameConfig(gamma=0.0),
            Allocation({first: bundle_a, second: bundle_a}),
        )
        config = PactRunConfig(max_activations=2, max_cas_attempts=2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = tuple(
                executor.map(
                    lambda agent: engine.activate(agent, config),
                    (first, second),
                )
            )

        self.assertEqual(sum(result.moved for result in results), 1)
        self.assertEqual(sum(result.cas_failures for result in results), 1)
        self.assertEqual(
            sorted(result.commit_mode.value for result in results),
            [CommitMode.CAS.value, CommitMode.NONE.value],
        )

    def test_exhausted_cas_attempts_use_ticket_fallback(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        first, second = AgentId("first"), AgentId("second")
        bundle_a, bundle_b = Bundle([a]), Bundle([b])
        candidates = CandidateSet([bundle_a, bundle_b])
        engine = PactEngine(
            {first: candidates, second: candidates},
            InMemoryInteractionGraph(),
            LinearDelayProvider(1.0),
            GameConfig(gamma=0.0),
            Allocation({first: bundle_a, second: bundle_a}),
        )
        config = PactRunConfig(max_activations=1, max_cas_attempts=2)

        with patch.object(engine._ledger, "try_commit", return_value=False):
            result = engine.activate(first, config)

        self.assertEqual(result.commit_mode, CommitMode.TICKET)
        self.assertEqual(result.cas_failures, 2)
        self.assertEqual([abort.attempt for abort in result.cas_aborts], [1, 2])
        self.assertTrue(all(abort.selected_bundle == bundle_b for abort in result.cas_aborts))
        self.assertTrue(result.moved)
        self.assertEqual(engine.allocation.bundle_of(first), bundle_b)

    def test_log_linear_branch_commits_without_an_improvement_filter(self) -> None:
        cheap, expensive = ResourceId("a-cheap"), ResourceId("b-expensive")
        agent = AgentId("agent")
        cheap_bundle, expensive_bundle = Bundle([cheap]), Bundle([expensive])
        engine = PactEngine(
            {agent: CandidateSet([cheap_bundle, expensive_bundle])},
            InMemoryInteractionGraph(),
            TableDelayProvider(
                {cheap: (0.0, 1.0), expensive: (0.0, 2.0)}
            ),
            GameConfig(gamma=0.0),
            Allocation({agent: cheap_bundle}),
        )
        config = PactRunConfig(max_activations=1, temperature=1.0)

        result = engine.activate(agent, config, FixedRandom(0.99))

        self.assertEqual(result.commit_mode, CommitMode.CAS)
        self.assertEqual(result.selected_bundle, expensive_bundle)
        self.assertTrue(result.moved)
        self.assertEqual(engine.allocation.bundle_of(agent), expensive_bundle)

    def test_uniform_random_or_log_linear_runs_require_an_rng(self) -> None:
        resource = ResourceId("r")
        agent = AgentId("agent")
        engine = PactEngine(
            {agent: CandidateSet([Bundle([resource])])},
            InMemoryInteractionGraph(),
            LinearDelayProvider(1.0),
            GameConfig(),
        )

        for config in (
            PactRunConfig(
                max_activations=1,
                activation_policy=ActivationPolicy.UNIFORM_RANDOM,
            ),
            PactRunConfig(max_activations=1, temperature=1.0),
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                engine.run(config)

        result = engine.run(
            PactRunConfig(max_activations=1, temperature=1.0),
            random.Random(7),
        )
        self.assertEqual(result.activations, 1)
        self.assertFalse(result.converged)


if __name__ == "__main__":
    unittest.main()
