from __future__ import annotations

import unittest
from dataclasses import FrozenInstanceError

from src.game import AgentId, Allocation, Bundle, CandidateSet, GameConfig, ResourceId, TaskId


class IdentifierTests(unittest.TestCase):
    def test_empty_identifiers_are_rejected(self) -> None:
        for identifier in (ResourceId, AgentId, TaskId):
            with self.subTest(identifier=identifier.__name__):
                with self.assertRaises(ValueError):
                    identifier("   ")

    def test_resource_id_is_opaque_immutable_and_hashable(self) -> None:
        resource = ResourceId("any:data:format/is-opaque")
        self.assertEqual({resource: "stored"}[resource], "stored")
        with self.assertRaises(FrozenInstanceError):
            resource.value = "changed"  # type: ignore[misc]


class BundleAndCandidateTests(unittest.TestCase):
    def test_bundle_collapses_duplicates_and_iterates_deterministically(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        bundle = Bundle([b, a, b])
        self.assertEqual(bundle, Bundle([a, b]))
        self.assertEqual(tuple(bundle), (a, b))
        self.assertEqual(len({bundle, Bundle([b, a])}), 1)

    def test_candidate_set_is_nonempty_deduplicated_and_ordered(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        first, second = Bundle([a]), Bundle([b])
        candidates = CandidateSet([second, first, second])
        self.assertEqual(tuple(candidates), (first, second))
        with self.assertRaises(ValueError):
            CandidateSet([])


class AllocationAndConfigTests(unittest.TestCase):
    def test_allocation_lookup_order_and_unilateral_copy(self) -> None:
        first, second = AgentId("a1"), AgentId("a2")
        old, new = Bundle([ResourceId("old")]), Bundle([ResourceId("new")])
        allocation = Allocation({second: old, first: old})
        changed = allocation.with_bundle(first, new)
        self.assertEqual(allocation.agents, (first, second))
        self.assertEqual(allocation.bundle_of(first), old)
        self.assertEqual(changed.bundle_of(first), new)
        self.assertEqual(changed.bundle_of(second), old)

    def test_gamma_must_be_finite_and_nonnegative(self) -> None:
        self.assertEqual(GameConfig(gamma=0).gamma, 0)
        for value in (-1.0, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    GameConfig(gamma=value)


if __name__ == "__main__":
    unittest.main()
