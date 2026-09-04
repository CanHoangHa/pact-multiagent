from __future__ import annotations

import itertools
import random
import unittest
from typing import cast

from game_fakes import InMemoryInteractionGraph, LinearDelayProvider
from src.game import (
    AgentId,
    Allocation,
    Bundle,
    CandidateSet,
    LedgerSnapshot,
    OccupancyLedger,
    ResourceId,
    best_response,
    best_response_from_snapshot,
    candidate_read_set,
    log_linear_distribution,
    log_linear_distribution_from_snapshot,
    log_linear_response,
    log_linear_response_from_snapshot,
    priced_cost,
    snapshot_priced_candidate_costs,
)


class LedgerSnapshotTests(unittest.TestCase):
    def test_snapshot_contains_requested_occupancies_and_zero_versions(self) -> None:
        a, b, missing = ResourceId("a"), ResourceId("b"), ResourceId("missing")
        first, second = AgentId("first"), AgentId("second")
        allocation = Allocation({first: Bundle([a, b]), second: Bundle([a])})

        snapshot = OccupancyLedger(allocation).snapshot(first, [missing, b, a])

        self.assertEqual(snapshot.resources, (a, b, missing))
        self.assertEqual(snapshot.current_bundle, Bundle([a, b]))
        self.assertEqual(snapshot.occupancy_of(a), 2)
        self.assertEqual(snapshot.occupancy_of(b), 1)
        self.assertEqual(snapshot.occupancy_of(missing), 0)
        self.assertTrue(all(snapshot.version_of(resource) == 0 for resource in snapshot.resources))

    def test_snapshot_mappings_are_copied_and_immutable(self) -> None:
        resource = ResourceId("r")
        agent = AgentId("agent")
        occupancies = {resource: 1}
        versions = {resource: 0}
        snapshot = LedgerSnapshot(agent, Bundle([resource]), occupancies, versions)
        occupancies[resource] = 10
        versions[resource] = 10

        self.assertEqual(snapshot.occupancy_of(resource), 1)
        self.assertEqual(snapshot.version_of(resource), 0)
        mutable_view = cast(dict[ResourceId, int], snapshot.occupancies)
        with self.assertRaises(TypeError):
            mutable_view[resource] = 2
        with self.assertRaises(KeyError):
            snapshot.occupancy_of(ResourceId("outside-read-set"))

    def test_candidate_read_set_contains_only_candidates_and_graph_neighbors(self) -> None:
        a, b, c, d, unrelated = (
            ResourceId(value) for value in ("a", "b", "c", "d", "unrelated")
        )
        candidates = CandidateSet([Bundle([a]), Bundle([c])])
        graph = InMemoryInteractionGraph(
            edges={
                (a, b): 1.0,
                (b, a): 1.0,
                (b, unrelated): 3.0,
                (unrelated, b): 3.0,
                (c, d): 2.0,
                (d, c): 2.0,
            }
        )

        read_set = candidate_read_set(candidates, graph)

        self.assertEqual(read_set, frozenset({a, b, c, d}))
        self.assertNotIn(unrelated, read_set)

    def test_candidate_snapshot_does_not_expose_unrelated_resources(self) -> None:
        candidate, neighbor, unrelated = (
            ResourceId(value) for value in ("candidate", "neighbor", "unrelated")
        )
        agent, other = AgentId("agent"), AgentId("other")
        allocation = Allocation({agent: Bundle([candidate]), other: Bundle([unrelated])})
        candidates = CandidateSet([Bundle([candidate])])
        graph = InMemoryInteractionGraph(
            edges={(candidate, neighbor): 1.0, (neighbor, candidate): 1.0}
        )

        snapshot = OccupancyLedger(allocation).snapshot_for_candidates(
            agent, candidates, graph
        )

        self.assertEqual(snapshot.resources, (candidate, neighbor))
        self.assertNotIn(unrelated, snapshot.occupancies)


class SnapshotScoringTests(unittest.TestCase):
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

    def test_local_candidate_costs_match_full_allocation_reference(self) -> None:
        for allocation in self.allocations():
            ledger = OccupancyLedger(allocation)
            for agent in self.agents:
                candidates = self.candidates[agent]
                snapshot = ledger.snapshot_for_candidates(agent, candidates, self.graph)
                local = snapshot_priced_candidate_costs(
                    snapshot, candidates, self.graph, self.delays, self.gamma
                )
                reference = {
                    candidate: priced_cost(
                        agent,
                        allocation.with_bundle(agent, candidate),
                        self.graph,
                        self.delays,
                        self.gamma,
                    )
                    for candidate in candidates
                }
                with self.subTest(allocation=tuple(allocation.items()), agent=agent):
                    for cost, candidate in local:
                        self.assertAlmostEqual(cost, reference[candidate])

    def test_snapshot_and_reference_response_rules_agree_exhaustively(self) -> None:
        for allocation in self.allocations():
            ledger = OccupancyLedger(allocation)
            for agent in self.agents:
                candidates = self.candidates[agent]
                snapshot = ledger.snapshot_for_candidates(agent, candidates, self.graph)
                reference_best = best_response(
                    agent,
                    allocation,
                    candidates,
                    self.graph,
                    self.delays,
                    self.gamma,
                    epsilon=0.1,
                )
                local_best = best_response_from_snapshot(
                    snapshot,
                    candidates,
                    self.graph,
                    self.delays,
                    self.gamma,
                    epsilon=0.1,
                )
                reference_distribution = log_linear_distribution(
                    agent,
                    allocation,
                    candidates,
                    self.graph,
                    self.delays,
                    self.gamma,
                    temperature=0.8,
                )
                local_distribution = log_linear_distribution_from_snapshot(
                    snapshot,
                    candidates,
                    self.graph,
                    self.delays,
                    self.gamma,
                    temperature=0.8,
                )
                with self.subTest(allocation=tuple(allocation.items()), agent=agent):
                    self.assertEqual(local_best.best_bundle, reference_best.best_bundle)
                    self.assertEqual(local_best.should_move, reference_best.should_move)
                    self.assertAlmostEqual(local_best.current_cost, reference_best.current_cost)
                    self.assertAlmostEqual(local_best.best_cost, reference_best.best_cost)
                    for local, reference in zip(
                        local_distribution, reference_distribution, strict=True
                    ):
                        self.assertEqual(local.bundle, reference.bundle)
                        self.assertAlmostEqual(local.cost, reference.cost)
                        self.assertAlmostEqual(local.probability, reference.probability)

    def test_snapshot_and_reference_sampling_use_the_same_distribution(self) -> None:
        allocation = self.allocations()[0]
        agent = self.agents[0]
        candidates = self.candidates[agent]
        snapshot = OccupancyLedger(allocation).snapshot_for_candidates(
            agent, candidates, self.graph
        )

        reference = log_linear_response(
            agent,
            allocation,
            candidates,
            self.graph,
            self.delays,
            self.gamma,
            temperature=1.2,
            rng=random.Random(23),
        )
        local = log_linear_response_from_snapshot(
            snapshot,
            candidates,
            self.graph,
            self.delays,
            self.gamma,
            temperature=1.2,
            rng=random.Random(23),
        )

        self.assertEqual(local.selected_bundle, reference.selected_bundle)
        self.assertAlmostEqual(local.selected_cost, reference.selected_cost)

    def test_scoring_rejects_a_snapshot_missing_a_neighbor(self) -> None:
        a, b = ResourceId("a"), ResourceId("b")
        agent = AgentId("agent")
        candidates = CandidateSet([Bundle([a])])
        graph = InMemoryInteractionGraph(edges={(a, b): 1.0, (b, a): 1.0})
        incomplete = LedgerSnapshot(agent, Bundle([a]), {a: 1}, {a: 0})

        with self.assertRaises(ValueError):
            snapshot_priced_candidate_costs(
                incomplete,
                candidates,
                graph,
                LinearDelayProvider(1.0),
                gamma=1.0,
            )


if __name__ == "__main__":
    unittest.main()
