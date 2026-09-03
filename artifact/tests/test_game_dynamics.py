from __future__ import annotations

import itertools
import math
import unittest

from game_fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from src.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    ResourceId,
    best_response,
    priced_cost,
    priced_potential,
    private_cost,
    system_cost,
)


class BestResponseTests(unittest.TestCase):
    def test_selects_minimum_priced_cost_without_mutating_allocation(self) -> None:
        shared, private = ResourceId("shared"), ResourceId("private")
        agent, other = AgentId("agent"), AgentId("other")
        shared_bundle, private_bundle = Bundle([shared]), Bundle([private])
        allocation = Allocation({agent: shared_bundle, other: shared_bundle})
        before = tuple(allocation.items())
        candidates = CandidateSet([private_bundle, shared_bundle])
        delays = TableDelayProvider({
            shared: (0.0, 1.0, 2.0),
            private: (0.0, 2.5),
        })
        graph = InMemoryInteractionGraph()

        decision = best_response(agent, allocation, candidates, graph, delays, gamma=0.0)

        self.assertEqual(decision.current_bundle, shared_bundle)
        self.assertEqual(decision.best_bundle, private_bundle)
        self.assertEqual(decision.current_cost, 3.0)
        self.assertEqual(decision.best_cost, 2.5)
        self.assertEqual(decision.improvement, 0.5)
        self.assertTrue(decision.should_move)
        self.assertEqual(tuple(allocation.items()), before)
        self.assertLess(
            private_cost(agent, allocation, graph, delays, gamma=0.0),
            private_cost(
                agent,
                allocation.with_bundle(agent, private_bundle),
                graph,
                delays,
                gamma=0.0,
            ),
        )

    def test_epsilon_filter_is_strict_at_the_boundary(self) -> None:
        expensive, cheap = ResourceId("expensive"), ResourceId("cheap")
        agent = AgentId("agent")
        current, replacement = Bundle([expensive]), Bundle([cheap])
        allocation = Allocation({agent: current})
        candidates = CandidateSet([current, replacement])
        delays = TableDelayProvider({
            expensive: (0.0, 3.0),
            cheap: (0.0, 2.0),
        })
        graph = InMemoryInteractionGraph()

        boundary = best_response(
            agent, allocation, candidates, graph, delays, gamma=0.0, epsilon=1.0
        )
        below = best_response(
            agent, allocation, candidates, graph, delays, gamma=0.0, epsilon=0.999
        )

        self.assertEqual(boundary.improvement, 1.0)
        self.assertFalse(boundary.should_move)
        self.assertTrue(below.should_move)

    def test_equal_cost_tie_break_is_deterministic(self) -> None:
        first, second = ResourceId("a"), ResourceId("b")
        agent = AgentId("agent")
        first_bundle, second_bundle = Bundle([first]), Bundle([second])
        allocation = Allocation({agent: second_bundle})
        candidates = CandidateSet([second_bundle, first_bundle])
        delays = LinearDelayProvider(0.0, intercept=1.0)

        decision = best_response(
            agent,
            allocation,
            candidates,
            InMemoryInteractionGraph(),
            delays,
            gamma=0.0,
        )

        self.assertEqual(decision.best_bundle, first_bundle)
        self.assertFalse(decision.should_move)

    def test_rejects_invalid_epsilon_and_infeasible_current_bundle(self) -> None:
        resource, other = ResourceId("r"), ResourceId("other")
        agent = AgentId("agent")
        allocation = Allocation({agent: Bundle([resource])})
        graph = InMemoryInteractionGraph()
        delays = LinearDelayProvider(1.0)

        for epsilon in (-1.0, math.inf, math.nan):
            with self.subTest(epsilon=epsilon), self.assertRaises(ValueError):
                best_response(
                    agent,
                    allocation,
                    CandidateSet([Bundle([resource])]),
                    graph,
                    delays,
                    gamma=0.0,
                    epsilon=epsilon,
                )

        with self.assertRaises(ValueError):
            best_response(
                agent,
                allocation,
                CandidateSet([Bundle([other])]),
                graph,
                delays,
                gamma=0.0,
            )


class BestResponseInvariantTests(unittest.TestCase):
    def setUp(self) -> None:
        a, b, c = ResourceId("a"), ResourceId("b"), ResourceId("c")
        self.agents = AgentId("1"), AgentId("2"), AgentId("3")
        self.candidates = {
            self.agents[0]: CandidateSet([Bundle([a]), Bundle([b]), Bundle([a, c])]),
            self.agents[1]: CandidateSet([Bundle([a]), Bundle([c])]),
            self.agents[2]: CandidateSet([Bundle([b]), Bundle([b, c])]),
        }
        self.graph = InMemoryInteractionGraph(
            edges={(a, b): 1.25, (b, a): 1.25, (b, c): 0.75, (c, b): 0.75},
            collisions={a: 2.0, b: 1.5, c: 0.5},
        )
        self.delays = LinearDelayProvider(2.0, 1.0)
        self.gamma = 0.4

    def allocations(self) -> list[Allocation]:
        return [
            Allocation(dict(zip(self.agents, actions, strict=True)))
            for actions in itertools.product(
                *(self.candidates[agent].bundles for agent in self.agents)
            )
        ]

    def test_every_accepted_move_decreases_priced_cost_potential_and_system_cost(self) -> None:
        epsilon = 0.1
        for allocation in self.allocations():
            for agent in self.agents:
                decision = best_response(
                    agent,
                    allocation,
                    self.candidates[agent],
                    self.graph,
                    self.delays,
                    self.gamma,
                    epsilon,
                )
                if not decision.should_move:
                    continue
                updated = allocation.with_bundle(agent, decision.best_bundle)
                delta_agent = (
                    priced_cost(agent, updated, self.graph, self.delays, self.gamma)
                    - priced_cost(agent, allocation, self.graph, self.delays, self.gamma)
                )
                delta_potential = (
                    priced_potential(updated, self.graph, self.delays, self.gamma)
                    - priced_potential(allocation, self.graph, self.delays, self.gamma)
                )
                delta_system = (
                    system_cost(updated, self.graph, self.delays, self.gamma)
                    - system_cost(allocation, self.graph, self.delays, self.gamma)
                )
                with self.subTest(allocation=tuple(allocation.items()), agent=agent):
                    self.assertLess(delta_agent, -epsilon)
                    self.assertAlmostEqual(delta_agent, delta_potential)
                    self.assertAlmostEqual(delta_potential, delta_system)

    def test_fair_serialized_activation_reaches_epsilon_equilibrium(self) -> None:
        allocation = self.allocations()[-1]
        potential_trace = [
            priced_potential(allocation, self.graph, self.delays, self.gamma)
        ]

        for _ in range(100):
            moved = False
            for agent in self.agents:
                decision = best_response(
                    agent,
                    allocation,
                    self.candidates[agent],
                    self.graph,
                    self.delays,
                    self.gamma,
                    epsilon=0.0,
                )
                if decision.should_move:
                    allocation = allocation.with_bundle(agent, decision.best_bundle)
                    potential_trace.append(
                        priced_potential(allocation, self.graph, self.delays, self.gamma)
                    )
                    moved = True
            if not moved:
                break
        else:
            self.fail("serialized best response did not settle")

        self.assertGreater(len(potential_trace), 1)
        self.assertTrue(
            all(after < before for before, after in itertools.pairwise(potential_trace))
        )
        for agent in self.agents:
            self.assertFalse(
                best_response(
                    agent,
                    allocation,
                    self.candidates[agent],
                    self.graph,
                    self.delays,
                    self.gamma,
                ).should_move
            )


if __name__ == "__main__":
    unittest.main()
