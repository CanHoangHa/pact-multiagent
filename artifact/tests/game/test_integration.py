from __future__ import annotations

import random
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from .fakes import InMemoryInteractionGraph, LinearDelayProvider
from .scenarios import interacting_game
from pact_artifact.game import (
    ActivationEvent,
    ActivationPolicy,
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
    best_response,
    priced_cost,
    priced_potential,
    system_cost,
)


class FirstEvaluationBarrierDelay:
    def __init__(self, parties: int) -> None:
        self._barrier = threading.Barrier(parties)
        self._remaining = parties
        self._lock = threading.Lock()

    def delay(self, resource: ResourceId, load: int) -> float:
        with self._lock:
            synchronize = self._remaining > 0
            if synchronize:
                self._remaining -= 1
        if synchronize:
            self._barrier.wait(timeout=5.0)
        return float(load)


class PactIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        (
            self.agents,
            self.candidates,
            self.graph,
            self.delays,
            gamma,
        ) = interacting_game()
        self.game_config = GameConfig(gamma=gamma)
        b, c = ResourceId("b"), ResourceId("c")
        self.initial = Allocation(
            {
                self.agents[0]: Bundle([b]),
                self.agents[1]: Bundle([c]),
                self.agents[2]: Bundle([b, c]),
            }
        )

    def new_engine(self) -> PactEngine:
        return PactEngine(
            self.candidates,
            self.graph,
            self.delays,
            self.game_config,
            self.initial,
        )

    def assert_trace_replays(
        self,
        events: tuple[ActivationEvent, ...],
        final: Allocation,
    ) -> None:
        replayed = self.initial
        for index, event in enumerate(events, start=1):
            self.assertEqual(event.activation, index)
            self.assertEqual(
                event.scored_current_bundle, replayed.bundle_of(event.agent)
            )
            self.assertEqual(
                event.committed_from_bundle, replayed.bundle_of(event.agent)
            )
            self.assertAlmostEqual(
                event.scored_current_cost,
                priced_cost(
                    event.agent,
                    replayed,
                    self.graph,
                    self.delays,
                    self.game_config.gamma,
                ),
            )
            self.assertAlmostEqual(
                event.scored_selected_cost,
                priced_cost(
                    event.agent,
                    replayed.with_bundle(event.agent, event.selected_bundle),
                    self.graph,
                    self.delays,
                    self.game_config.gamma,
                ),
            )
            before = system_cost(
                replayed, self.graph, self.delays, self.game_config.gamma
            )
            if event.committed:
                replayed = replayed.with_bundle(event.agent, event.selected_bundle)
            actual_delta = (
                system_cost(replayed, self.graph, self.delays, self.game_config.gamma)
                - before
            )
            self.assertAlmostEqual(event.potential_delta, actual_delta)
            self.assertAlmostEqual(event.system_cost_delta, actual_delta)

        self.assertEqual(tuple(replayed.items()), tuple(final.items()))

    def test_best_response_episode_reaches_equilibrium_with_a_replayable_trace(
        self,
    ) -> None:
        engine = self.new_engine()
        sink = InMemoryActivationSink()
        config = PactRunConfig(max_activations=100, epsilon=0.05)
        initial_cost = system_cost(
            self.initial, self.graph, self.delays, self.game_config.gamma
        )

        result = engine.run(config, event_sink=sink)

        self.assertTrue(result.converged)
        self.assertGreater(result.moves, 0)
        self.assertEqual(result.cas_failures, 0)
        self.assertEqual(result.fallback_commits, 0)
        self.assertEqual(len(sink.events), result.activations)
        self.assert_trace_replays(sink.events, result.allocation)
        self.assertLess(
            system_cost(
                result.allocation,
                self.graph,
                self.delays,
                self.game_config.gamma,
            ),
            initial_cost,
        )
        self.assertAlmostEqual(
            priced_potential(
                result.allocation,
                self.graph,
                self.delays,
                self.game_config.gamma,
            ),
            system_cost(
                result.allocation,
                self.graph,
                self.delays,
                self.game_config.gamma,
            ),
        )
        for agent in self.agents:
            self.assertFalse(
                best_response(
                    agent,
                    result.allocation,
                    self.candidates[agent],
                    self.graph,
                    self.delays,
                    self.game_config.gamma,
                    config.epsilon,
                ).should_move
            )

    def test_seeded_uniform_log_linear_runs_are_reproducible(self) -> None:
        config = PactRunConfig(
            max_activations=30,
            temperature=0.8,
            activation_policy=ActivationPolicy.UNIFORM_RANDOM,
        )
        first_engine, second_engine = self.new_engine(), self.new_engine()
        first_sink, second_sink = InMemoryActivationSink(), InMemoryActivationSink()

        first = first_engine.run(config, random.Random(2027), first_sink)
        second = second_engine.run(config, random.Random(2027), second_sink)

        self.assertEqual(first, second)
        self.assertEqual(first_sink.events, second_sink.events)
        self.assertEqual(first.activations, config.max_activations)
        self.assertFalse(first.converged)
        self.assertTrue(
            all(event.commit_mode is CommitMode.CAS for event in first_sink.events)
        )
        self.assert_trace_replays(first_sink.events, first.allocation)

    def test_uniform_best_response_uses_activation_budget_without_early_stop(
        self,
    ) -> None:
        resource = ResourceId("only")
        agents = tuple(AgentId(str(index)) for index in range(3))
        bundle = Bundle([resource])
        engine = PactEngine(
            {agent: CandidateSet([bundle]) for agent in agents},
            InMemoryInteractionGraph(),
            LinearDelayProvider(1.0),
            GameConfig(),
        )
        config = PactRunConfig(
            max_activations=12,
            activation_policy=ActivationPolicy.UNIFORM_RANDOM,
        )

        result = engine.run(config, random.Random(11))

        self.assertEqual(result.activations, config.max_activations)
        self.assertEqual(result.moves, 0)
        self.assertFalse(result.converged)

    def test_concurrent_contention_uses_ticket_fallback_without_ledger_drift(
        self,
    ) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        agents = tuple(AgentId(str(index)) for index in range(4))
        bundle_a, bundle_b = Bundle([a]), Bundle([b])
        candidates = CandidateSet([bundle_a, bundle_b])
        graph = InMemoryInteractionGraph()
        delays = FirstEvaluationBarrierDelay(len(agents))
        engine = PactEngine(
            {agent: candidates for agent in agents},
            graph,
            delays,
            GameConfig(gamma=0.0),
            Allocation({agent: bundle_a for agent in agents}),
        )
        config = PactRunConfig(max_activations=1, max_cas_attempts=1)

        with ThreadPoolExecutor(max_workers=len(agents)) as executor:
            results = tuple(
                executor.map(lambda agent: engine.activate(agent, config), agents)
            )

        self.assertEqual(
            sorted(result.commit_mode.value for result in results),
            ["cas", "ticket", "ticket", "ticket"],
        )
        self.assertEqual(sum(result.cas_failures for result in results), 3)
        self.assertTrue(all(result.selected_bundle == bundle_b for result in results))
        self.assertTrue(all(result.moved for result in results))
        allocation = engine.allocation
        self.assertTrue(
            all(allocation.bundle_of(agent) == bundle_b for agent in agents)
        )
        settled_config = PactRunConfig(max_activations=1, epsilon=100.0)
        for agent in agents:
            reference = best_response(
                agent,
                allocation,
                candidates,
                graph,
                delays,
                gamma=0.0,
                epsilon=settled_config.epsilon,
            )
            actual = engine.activate(agent, settled_config)
            self.assertEqual(actual.commit_mode, CommitMode.NONE)
            self.assertEqual(actual.decision, reference)


if __name__ == "__main__":
    unittest.main()
