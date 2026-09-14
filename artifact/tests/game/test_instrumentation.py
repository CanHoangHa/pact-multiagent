from __future__ import annotations

import random
import unittest
from unittest.mock import patch

from .fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    CommitMode,
    GameConfig,
    InMemoryActivationSink,
    PactEngine,
    PactRunConfig,
    ResourceId,
)


class FixedRandom(random.Random):
    def __init__(self, draw: float) -> None:
        super().__init__(0)
        self._draw = draw

    def random(self) -> float:
        return self._draw


class InstrumentationTests(unittest.TestCase):
    def test_best_response_trace_records_aligned_commit_and_settled_round(self) -> None:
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
        sink = InMemoryActivationSink()

        result = engine.run(PactRunConfig(max_activations=20), event_sink=sink)

        self.assertTrue(result.converged)
        self.assertEqual(len(sink.events), result.activations)
        committed = [event for event in sink.events if event.committed]
        settled = [event for event in sink.events if not event.committed]
        self.assertEqual(len(committed), 1)
        self.assertEqual(committed[0].commit_mode, CommitMode.CAS)
        self.assertLess(committed[0].scored_cost_delta, 0.0)
        self.assertAlmostEqual(
            committed[0].potential_delta,
            committed[0].scored_cost_delta,
        )
        self.assertAlmostEqual(
            committed[0].system_cost_delta,
            committed[0].scored_cost_delta,
        )
        self.assertTrue(
            all(event.potential_delta == 0.0 for event in settled)
        )

    def test_ticket_event_marks_actual_deltas_as_unknown(self) -> None:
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
        sink = InMemoryActivationSink()

        with patch.object(engine._ledger, "try_commit", return_value=False):
            result = engine.run(
                PactRunConfig(max_activations=1, max_cas_attempts=2),
                event_sink=sink,
            )

        event = sink.events[0]
        self.assertEqual(result.fallback_commits, 1)
        self.assertEqual(event.commit_mode, CommitMode.TICKET)
        self.assertEqual(event.cas_failures, 2)
        self.assertIsNone(event.potential_delta)
        self.assertIsNone(event.system_cost_delta)

    def test_log_linear_event_records_an_uphill_cas_move(self) -> None:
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
        sink = InMemoryActivationSink()

        engine.run(
            PactRunConfig(max_activations=1, temperature=1.0),
            FixedRandom(0.99),
            sink,
        )

        event = sink.events[0]
        self.assertTrue(event.moved)
        self.assertGreater(event.scored_cost_delta, 0.0)
        self.assertAlmostEqual(event.potential_delta, event.scored_cost_delta)
        self.assertEqual(event.selected_bundle, expensive_bundle)


if __name__ == "__main__":
    unittest.main()
