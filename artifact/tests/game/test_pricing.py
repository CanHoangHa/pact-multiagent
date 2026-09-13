from __future__ import annotations

import unittest

from .fakes import InMemoryInteractionGraph, LinearDelayProvider, TableDelayProvider
from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    ResourceId,
    conflict_price,
    congestion_toll,
    priced_cost_breakdown,
)


class CongestionTollTests(unittest.TestCase):
    def test_boundary_values_do_not_require_delay_at_zero(self) -> None:
        resource = ResourceId("r")

        class PositiveOnlyDelay:
            def delay(self, resource: ResourceId, occupancy: int) -> float:
                if occupancy == 0:
                    raise AssertionError("d(0) must not be queried for tau(0) or tau(1)")
                return float(occupancy)

        self.assertEqual(congestion_toll(resource, 0, PositiveOnlyDelay()), 0.0)
        self.assertEqual(congestion_toll(resource, 1, PositiveOnlyDelay()), 0.0)

    def test_linear_delay_fixture_has_tau_three_equal_six(self) -> None:
        self.assertEqual(
            congestion_toll(ResourceId("r"), 3, LinearDelayProvider(3.0)),
            6.0,
        )

    def test_invalid_load_and_decreasing_delay_are_rejected(self) -> None:
        resource = ResourceId("r")
        with self.assertRaises(ValueError):
            congestion_toll(resource, -1, LinearDelayProvider(1.0))
        with self.assertRaises(ValueError):
            congestion_toll(resource, 2, TableDelayProvider({resource: (0.0, 2.0, 1.0)}))


class ConflictPriceTests(unittest.TestCase):
    def test_conflict_toll_duplicates_the_private_conflict_component(self) -> None:
        shared = ResourceId("shared")
        first, second = AgentId("1"), AgentId("2")
        allocation = Allocation({first: Bundle([shared]), second: Bundle([shared])})
        graph = InMemoryInteractionGraph(collisions={shared: 5.0})
        delays = LinearDelayProvider(1.0)
        self.assertEqual(conflict_price(first, allocation, graph, gamma=2.0), 10.0)
        breakdown = priced_cost_breakdown(first, allocation, graph, delays, gamma=2.0)
        self.assertEqual(breakdown.private_conflict, 10.0)
        self.assertEqual(breakdown.conflict_toll, 10.0)
        self.assertEqual(breakdown.total, 23.0)


if __name__ == "__main__":
    unittest.main()
