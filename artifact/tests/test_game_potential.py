from __future__ import annotations

import itertools
import unittest

from game_fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from src.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    DelayProvider,
    ResourceId,
    congestion_only_potential,
    congestion_toll,
    pair_conflict,
    priced_cost,
    priced_potential,
    system_cost,
)


GameFixture = tuple[
    tuple[AgentId, ...],
    dict[AgentId, CandidateSet],
    InMemoryInteractionGraph,
    DelayProvider,
    float,
]


def toy_games() -> tuple[GameFixture, ...]:
    a, b, c = ResourceId("a"), ResourceId("b"), ResourceId("c")
    agents = AgentId("1"), AgentId("2"), AgentId("3")
    candidates = {
        agents[0]: CandidateSet([Bundle([a]), Bundle([b]), Bundle([a, c])]),
        agents[1]: CandidateSet([Bundle([a]), Bundle([c])]),
        agents[2]: CandidateSet([Bundle([b]), Bundle([b, c])]),
    }
    graph = InMemoryInteractionGraph(
        edges={(a, b): 1.25, (b, a): 1.25, (b, c): 0.75, (c, b): 0.75},
        collisions={a: 2.0, b: 1.5, c: 0.5},
    )

    w, x, y, z = (ResourceId(value) for value in ("w", "x", "y", "z"))
    other_agents = AgentId("left"), AgentId("right")
    other_candidates = {
        other_agents[0]: CandidateSet([Bundle([w, y]), Bundle([x])]),
        other_agents[1]: CandidateSet([Bundle([w]), Bundle([x, z])]),
    }
    other_graph = InMemoryInteractionGraph(
        edges={(w, x): 0.6, (x, w): 0.6, (y, z): 1.1, (z, y): 1.1},
        collisions={w: 2.0, x: 1.0, y: 0.3, z: 0.2},
    )
    other_delays = TableDelayProvider({
        w: (0.0, 1.0, 4.0),
        x: (0.0, 2.0, 5.0),
        y: (0.0, 0.5, 1.5),
        z: (0.0, 0.75, 2.0),
    })
    return (
        (agents, candidates, graph, LinearDelayProvider(2.0, 1.0), 0.4),
        (other_agents, other_candidates, other_graph, other_delays, 1.3),
    )


def all_allocations(
    agents: tuple[AgentId, ...], candidates: dict[AgentId, CandidateSet]
) -> list[Allocation]:
    return [
        Allocation(dict(zip(agents, actions, strict=True)))
        for actions in itertools.product(*(candidates[agent].bundles for agent in agents))
    ]


class ExhaustivePotentialTests(unittest.TestCase):
    def test_priced_potential_equals_system_cost_for_every_allocation(self) -> None:
        for game_index, (agents, candidates, graph, delays, gamma) in enumerate(toy_games()):
            for allocation in all_allocations(agents, candidates):
                with self.subTest(game=game_index, allocation=tuple(allocation.items())):
                    self.assertAlmostEqual(
                        priced_potential(allocation, graph, delays, gamma),
                        system_cost(allocation, graph, delays, gamma),
                    )

    def test_every_unilateral_deviation_aligns_agent_potential_and_system_deltas(self) -> None:
        for game_index, (agents, candidates, graph, delays, gamma) in enumerate(toy_games()):
            for before in all_allocations(agents, candidates):
                for agent in agents:
                    for replacement in candidates[agent]:
                        after = before.with_bundle(agent, replacement)
                        delta_agent = (
                            priced_cost(agent, after, graph, delays, gamma)
                            - priced_cost(agent, before, graph, delays, gamma)
                        )
                        delta_phi = (
                            priced_potential(after, graph, delays, gamma)
                            - priced_potential(before, graph, delays, gamma)
                        )
                        delta_system = (
                            system_cost(after, graph, delays, gamma)
                            - system_cost(before, graph, delays, gamma)
                        )
                        with self.subTest(
                            game=game_index,
                            agent=agent,
                            before=before,
                            replacement=replacement,
                        ):
                            self.assertAlmostEqual(delta_agent, delta_phi)
                            self.assertAlmostEqual(delta_phi, delta_system)

    def test_congestion_only_gap_is_exactly_unpriced_conflict_term(self) -> None:
        for game_index, (agents, candidates, graph, delays, gamma) in enumerate(toy_games()):
            for allocation in all_allocations(agents, candidates):
                unordered_conflict = sum(
                    pair_conflict(
                        allocation.bundle_of(left), allocation.bundle_of(right), graph
                    )
                    for left, right in itertools.combinations(agents, 2)
                )
                gap = system_cost(allocation, graph, delays, gamma) - congestion_only_potential(
                    allocation, graph, delays, gamma
                )
                with self.subTest(game=game_index, allocation=tuple(allocation.items())):
                    self.assertAlmostEqual(gap, gamma * unordered_conflict)


class FigureOneRegressionTests(unittest.TestCase):
    def test_three_agent_worked_example(self) -> None:
        # Figure 1's exact arithmetic isolates congestion under d(k)=3k.
        auth, ci_1 = ResourceId("auth.py"), ResourceId("ci-1")
        test_auth, ci_2 = ResourceId("test_auth.py"), ResourceId("ci-2")
        nav, fix, test = AgentId("Nav"), AgentId("Fix"), AgentId("Test")
        crowded = Bundle([auth, ci_1])
        rerouted = Bundle([test_auth, ci_2])
        initial = Allocation({nav: crowded, fix: crowded, test: crowded})
        final = initial.with_bundle(test, rerouted)
        graph = InMemoryInteractionGraph()
        delays = LinearDelayProvider(3.0)
        gamma = 0.0

        self.assertEqual(congestion_toll(auth, 3, delays), 6.0)
        self.assertEqual(system_cost(initial, graph, delays, gamma), 54.0)
        self.assertEqual(system_cost(final, graph, delays, gamma), 30.0)
        self.assertEqual(
            system_cost(final, graph, delays, gamma)
            - system_cost(initial, graph, delays, gamma),
            -24.0,
        )
        self.assertEqual(
            priced_potential(final, graph, delays, gamma)
            - priced_potential(initial, graph, delays, gamma),
            -24.0,
        )
        self.assertEqual(
            priced_cost(test, final, graph, delays, gamma)
            - priced_cost(test, initial, graph, delays, gamma),
            -24.0,
        )


if __name__ == "__main__":
    unittest.main()
