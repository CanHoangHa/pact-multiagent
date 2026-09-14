from __future__ import annotations

import unittest

from .fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    ResourceId,
    occupancy,
    pair_conflict,
    private_cost_breakdown,
    system_cost,
    untolled_potential,
)


class OccupancyTests(unittest.TestCase):
    def test_counts_each_agent_once_per_bundle_resource(self) -> None:
        a, b, c = ResourceId("A"), ResourceId("B"), ResourceId("C")
        allocation = Allocation({
            AgentId("1"): Bundle([a, b]),
            AgentId("2"): Bundle([b, c]),
        })
        self.assertEqual(occupancy(allocation), {a: 1, b: 2, c: 1})


class ConflictTests(unittest.TestCase):
    def test_missing_edge_is_zero(self) -> None:
        graph = InMemoryInteractionGraph()
        self.assertEqual(
            pair_conflict(Bundle([ResourceId("a")]), Bundle([ResourceId("b")]), graph),
            0,
        )

    def test_same_resource_uses_collision_weight(self) -> None:
        shared = ResourceId("shared")
        graph = InMemoryInteractionGraph(collisions={shared: 2.5})
        self.assertEqual(pair_conflict(Bundle([shared]), Bundle([shared]), graph), 2.5)

    def test_cross_edge_and_multi_resource_sum(self) -> None:
        a, b, c = ResourceId("a"), ResourceId("b"), ResourceId("c")
        graph = InMemoryInteractionGraph(edges={
            (a, c): 1.5, (c, a): 1.5,
            (b, c): 2.0, (c, b): 2.0,
        })
        self.assertEqual(pair_conflict(Bundle([a, b]), Bundle([c]), graph), 3.5)

    def test_asymmetric_or_invalid_weights_fail_fast(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        asymmetric = InMemoryInteractionGraph(edges={(a, b): 1.0, (b, a): 2.0})
        with self.assertRaises(ValueError):
            pair_conflict(Bundle([a]), Bundle([b]), asymmetric)
        negative = InMemoryInteractionGraph(edges={(a, b): -1.0, (b, a): -1.0})
        with self.assertRaises(ValueError):
            pair_conflict(Bundle([a]), Bundle([b]), negative)

        invalid_collision = InMemoryInteractionGraph(collisions={a: float("inf")})
        with self.assertRaises(ValueError):
            pair_conflict(Bundle([a]), Bundle([a]), invalid_collision)


class CostTests(unittest.TestCase):
    def test_invalid_delay_value_fails_fast(self) -> None:
        resource, agent = ResourceId("r"), AgentId("1")
        allocation = Allocation({agent: Bundle([resource])})
        graph = InMemoryInteractionGraph()
        for delay in (-1.0, float("nan"), float("inf")):
            with self.subTest(delay=delay):
                with self.assertRaises(ValueError):
                    system_cost(
                        allocation,
                        graph,
                        LinearDelayProvider(0.0, delay),
                        gamma=0,
                    )
        with self.assertRaises(TypeError):
            system_cost(
                allocation,
                graph,
                TableDelayProvider({resource: (0.0, True)}),
                gamma=0,
            )

    def test_private_and_system_cost_have_expected_pair_counting(self) -> None:
        shared = ResourceId("shared")
        agents = AgentId("1"), AgentId("2")
        allocation = Allocation({agent: Bundle([shared]) for agent in agents})
        graph = InMemoryInteractionGraph(collisions={shared: 4.0})
        delays = LinearDelayProvider(3.0)
        private = private_cost_breakdown(agents[0], allocation, graph, delays, gamma=0.5)
        self.assertEqual(private.delay, 6.0)
        self.assertEqual(private.conflict, 2.0)
        self.assertEqual(system_cost(allocation, graph, delays, gamma=0.5), 16.0)

    def test_untolled_potential_uses_rosenthal_delay_sum(self) -> None:
        shared = ResourceId("shared")
        allocation = Allocation({
            AgentId("1"): Bundle([shared]),
            AgentId("2"): Bundle([shared]),
        })
        self.assertEqual(
            untolled_potential(
                allocation, InMemoryInteractionGraph(), LinearDelayProvider(3.0), gamma=0
            ),
            3.0 + 6.0,
        )


if __name__ == "__main__":
    unittest.main()
