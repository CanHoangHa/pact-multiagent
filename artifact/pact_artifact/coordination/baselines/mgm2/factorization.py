"""Exact pairwise DCOP view of the affine PACT objective."""

from __future__ import annotations

import math
from array import array
from itertools import combinations
from types import MappingProxyType
from typing import Mapping

from ....game import AgentId, Allocation, Bundle, ResourceId, interaction_weight, system_cost
from ...contracts import CoordinationInstance


class PairwiseFactorization:
    """Unary + pair factors whose sum equals ``game.cost.system_cost``.

    For ``d_r(k) = alpha_r*k + beta_r`` the unary factor is ``alpha+beta``
    per resource occurrence and the pair factor contributes ``2*alpha`` for
    a shared resource, plus the evaluator's ``2*gamma*c_ij`` interaction.
    """

    def __init__(self, instance: CoordinationInstance) -> None:
        self.instance = instance
        self.agents = tuple(sorted(instance.candidates))
        self._coefficients = self._infer_affine_coefficients()
        resources = sorted(
            {
                resource
                for candidates in instance.candidates.values()
                for bundle in candidates
                for resource in bundle
            }
        )
        self._resources = tuple(resources)
        self._resource_weights = {
            (left, right): interaction_weight(left, right, instance.graph)
            for left in resources
            for right in resources
        }
        self._unary: dict[tuple[AgentId, Bundle], float] = {
            (agent, bundle): math.fsum(
                self._coefficients[resource][0] + self._coefficients[resource][1]
                for resource in bundle
            )
            for agent in self.agents
            for bundle in instance.candidates[agent]
        }
        # Dense indexes preserve CandidateSet ordering while keeping the hot
        # pair search independent of Bundle/resource object traversal.
        self._candidates = {
            agent: tuple(instance.candidates[agent].bundles) for agent in self.agents
        }
        self._candidate_index = {
            agent: {bundle: index for index, bundle in enumerate(bundles)}
            for agent, bundles in self._candidates.items()
        }
        self._bundle_resources = {
            bundle: tuple(bundle)
            for bundles in self._candidates.values()
            for bundle in bundles
        }
        self._resource_index = {resource: index for index, resource in enumerate(resources)}
        self._bundle_resource_indices = {
            bundle: tuple(self._resource_index[resource] for resource in bundle_resources)
            for bundle, bundle_resources in self._bundle_resources.items()
        }
        self._bundle_resource_sets = {
            bundle: frozenset(indices)
            for bundle, indices in self._bundle_resource_indices.items()
        }
        self._weight_matrix = tuple(
            tuple(
                self._resource_weights[(left, right)]
                for right in resources
            )
            for left in resources
        )
        self._pair_tables: dict[tuple[AgentId, AgentId], array] = {}
        self._conflict_tables: dict[tuple[AgentId, AgentId], array] = {}
        self._lazy_pair_tables: dict[tuple[AgentId, AgentId], array] = {}
        self._lazy_conflict_tables: dict[tuple[AgentId, AgentId], array] = {}
        self._materialized_pair_tables: set[tuple[AgentId, AgentId]] = set()
        self._reference_pair_cache: dict[
            tuple[AgentId, Bundle, AgentId, Bundle], float
        ] = {}
        self._neighbors = self._build_neighbors()

    def _build_neighbors(self) -> dict[AgentId, tuple[AgentId, ...]]:
        found: dict[AgentId, tuple[AgentId, ...]] = {}
        for task in self.agents:
            left_resources = {
                resource
                for bundle in self._candidates[task]
                for resource in self._bundle_resources[bundle]
            }
            task_neighbors = []
            for other in self.agents:
                if other == task:
                    continue
                right_resources = {
                    resource
                    for bundle in self._candidates[other]
                    for resource in self._bundle_resources[bundle]
                }
                if any(
                    abs(self._coefficients[resource][0]) > 1e-12
                    for resource in left_resources & right_resources
                ) or any(
                    abs(self._resource_weights[(left, right)]) > 1e-12
                    for left in left_resources
                    for right in right_resources
                ):
                    task_neighbors.append(other)
            found[task] = tuple(task_neighbors)
        return found

    def _build_pair_tables(
        self, left_task: AgentId, right_task: AgentId
    ) -> tuple[array, array]:
        left_bundles = self._candidates[left_task]
        right_bundles = self._candidates[right_task]
        factors = array("d", [0.0]) * (len(left_bundles) * len(right_bundles))
        conflicts = array("d", [0.0]) * (len(left_bundles) * len(right_bundles))
        for left_index, left_bundle in enumerate(left_bundles):
            left_resources = self._bundle_resources[left_bundle]
            for right_index, right_bundle in enumerate(right_bundles):
                right_resources = self._bundle_resources[right_bundle]
                shared = math.fsum(
                    2.0 * self._coefficients[resource][0]
                    for resource in left_resources
                    if resource in right_bundle
                )
                conflict = math.fsum(
                    self._resource_weights[(left, right)]
                    for left in left_resources
                    for right in right_resources
                )
                offset = left_index * len(right_bundles) + right_index
                conflicts[offset] = conflict
                factors[offset] = (
                    shared + 2.0 * self.instance.game_config.gamma * conflict
                )
        return factors, conflicts

    def _tables(
        self, left_task: AgentId, right_task: AgentId
    ) -> tuple[array, array]:
        if right_task < left_task:
            left_task, right_task = right_task, left_task
        key = (left_task, right_task)
        if key not in self._pair_tables:
            factors, conflicts = self._build_pair_tables(*key)
            self._pair_tables[key] = factors
            self._conflict_tables[key] = conflicts
        return self._pair_tables[key], self._conflict_tables[key]

    def _lazy_tables(
        self, left_task: AgentId, right_task: AgentId
    ) -> tuple[array, array]:
        if right_task < left_task:
            left_task, right_task = right_task, left_task
        key = (left_task, right_task)
        if key not in self._lazy_pair_tables:
            size = len(self._candidates[left_task]) * len(self._candidates[right_task])
            self._lazy_pair_tables[key] = array("d", [math.nan]) * size
            self._lazy_conflict_tables[key] = array("d", [math.nan]) * size
        return self._lazy_pair_tables[key], self._lazy_conflict_tables[key]

    def _factor_at(
        self,
        left_task: AgentId,
        left: Bundle,
        right_task: AgentId,
        right: Bundle,
    ) -> tuple[float, float]:
        if right_task < left_task:
            left_task, right_task, left, right = right_task, left_task, right, left
        factors, conflicts = self._lazy_tables(left_task, right_task)
        offset = (
            self._candidate_index[left_task][left] * len(self._candidates[right_task])
            + self._candidate_index[right_task][right]
        )
        if math.isnan(factors[offset]):
            left_indices = self._bundle_resource_indices[left]
            right_indices = self._bundle_resource_indices[right]
            shared = math.fsum(
                2.0 * self._coefficients[self._resources[index]][0]
                for index in left_indices
                if index in self._bundle_resource_sets[right]
            )
            conflict = math.fsum(
                self._weight_matrix[left_index][right_index]
                for left_index in left_indices
                for right_index in right_indices
            )
            conflicts[offset] = conflict
            factors[offset] = (
                shared + 2.0 * self.instance.game_config.gamma * conflict
            )
        return factors[offset], conflicts[offset]

    def pair_table(
        self, left_task: AgentId, right_task: AgentId
    ) -> tuple[array, int, int]:
        """Materialize one exact edge table in deterministic candidate order."""

        if right_task < left_task:
            left_task, right_task = right_task, left_task
        factors, _ = self._lazy_tables(left_task, right_task)
        key = (left_task, right_task)
        if key not in self._materialized_pair_tables:
            for left_index, left in enumerate(self._candidates[left_task]):
                for right_index, right in enumerate(self._candidates[right_task]):
                    offset = left_index * len(self._candidates[right_task]) + right_index
                    if math.isnan(factors[offset]):
                        self._factor_at(left_task, left, right_task, right)
            self._materialized_pair_tables.add(key)
        return factors, len(self._candidates[left_task]), len(self._candidates[right_task])

    def pair_table_lookup(
        self,
        left_task: AgentId,
        left: Bundle,
        right_task: AgentId,
        right: Bundle,
    ) -> float:
        if right_task < left_task:
            left_task, right_task, left, right = right_task, left_task, right, left
        factors, _, right_size = self.pair_table(left_task, right_task)
        return factors[
            self._candidate_index[left_task][left] * right_size
            + self._candidate_index[right_task][right]
        ]

    def candidate_index(self, task: AgentId, candidate: Bundle) -> int:
        return self._candidate_index[task][candidate]

    def joint_gain_from_table(
        self,
        allocation: Allocation,
        left_task: AgentId,
        left: Bundle,
        right_task: AgentId,
        right: Bundle,
        left_unilateral_gain: float,
        right_unilateral_gain: float,
    ) -> float:
        old_left = allocation.bundle_of(left_task)
        old_right = allocation.bundle_of(right_task)
        direct_old = self.pair_table_lookup(left_task, old_left, right_task, old_right)
        direct_left = self.pair_table_lookup(left_task, left, right_task, old_right)
        direct_right = self.pair_table_lookup(left_task, old_left, right_task, right)
        direct_new = self.pair_table_lookup(left_task, left, right_task, right)
        return (
            left_unilateral_gain
            + right_unilateral_gain
            - direct_old
            + direct_left
            + direct_right
            - direct_new
        )

    def _infer_affine_coefficients(self) -> Mapping[ResourceId, tuple[float, float]]:
        resources = sorted(
            {
                resource
                for candidates in self.instance.candidates.values()
                for bundle in candidates
                for resource in bundle
            }
        )
        inferred: dict[ResourceId, tuple[float, float]] = {}
        task_count = len(self.agents)
        for resource in resources:
            beta = float(self.instance.delays.delay(resource, 0))
            alpha = float(self.instance.delays.delay(resource, 1)) - beta
            for load in range(task_count + 1):
                actual = float(self.instance.delays.delay(resource, load))
                expected = alpha * load + beta
                if not math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10):
                    raise ValueError(
                        "MGM-2 requires affine delay functions; "
                        f"{resource.value} is non-affine at occupancy {load}"
                    )
            inferred[resource] = (alpha, beta)
        return MappingProxyType(inferred)

    def unary_cost(self, task: AgentId, candidate: Bundle) -> float:
        return self._unary[(task, candidate)]

    def pair_cost(
        self,
        task_i: AgentId,
        candidate_i: Bundle,
        task_j: AgentId,
        candidate_j: Bundle,
    ) -> float:
        if task_i == task_j:
            raise ValueError("pair_cost requires distinct tasks")
        left_task, left, right_task, right = task_i, candidate_i, task_j, candidate_j
        if right_task < left_task:
            left_task, right_task, left, right = right_task, left_task, right, left
        key = (left_task, left, right_task, right)
        if key not in self._reference_pair_cache:
            shared = math.fsum(
                2.0 * self._coefficients[resource][0]
                for resource in left
                if resource in right
            )
            conflict = 2.0 * self.instance.game_config.gamma * math.fsum(
                self._resource_weights[(left_resource, right_resource)]
                for left_resource in left
                for right_resource in right
            )
            self._reference_pair_cache[key] = shared + conflict
        return self._reference_pair_cache[key]

    def neighbors(self, task: AgentId) -> tuple[AgentId, ...]:
        return self._neighbors[task]

        found = []
        for other in self.agents:
            if other == task:
                continue
            # Detect a possible non-zero factor from resource supports rather
            # than materialising every D_i x D_j pair in the cache.  The exact
            # pair factor is still evaluated by ``pair_cost`` when a gain is
            # requested.
            left_resources = {resource for bundle in self.instance.candidates[task] for resource in bundle}
            right_resources = {resource for bundle in self.instance.candidates[other] for resource in bundle}
            if any(
                abs(self._coefficients[resource][0]) > 1e-12
                for resource in left_resources & right_resources
            ) or any(
                abs(self._resource_weights[(left, right)]) > 1e-12
                for left in left_resources
                for right in right_resources
            ):
                found.append(other)
        return tuple(found)

    def conflict_cost(
        self,
        task_i: AgentId,
        candidate_i: Bundle,
        task_j: AgentId,
        candidate_j: Bundle,
    ) -> float:
        left_task, right_task = task_i, task_j
        left, right = candidate_i, candidate_j
        if right_task < left_task:
            left_task, right_task, left, right = right_task, left_task, right, left
        return math.fsum(
            self._resource_weights[(left_resource, right_resource)]
            for left_resource in left
            for right_resource in right
        )

    def local_gain_from_state(
        self,
        current: Mapping[AgentId, Bundle],
        loads: Mapping[ResourceId, int],
        task: AgentId,
        candidate: Bundle,
    ) -> float:
        """Exact private-cost gain using a prepared occupancy state."""

        old = current[task]
        if old == candidate:
            return 0.0
        old_delay = math.fsum(
            float(self.instance.delays.delay(resource, loads[resource]))
            for resource in self._bundle_resources[old]
        )
        updated_loads = dict(loads)
        for resource in self._bundle_resources[old]:
            updated_loads[resource] = updated_loads[resource] - 1
        for resource in self._bundle_resources[candidate]:
            updated_loads[resource] = updated_loads.get(resource, 0) + 1
        new_delay = math.fsum(
            float(self.instance.delays.delay(resource, updated_loads[resource]))
            for resource in self._bundle_resources[candidate]
        )
        old_conflict = math.fsum(
            self.conflict_cost(task, old, other, current[other])
            for other in self.agents
            if other != task
        )
        new_conflict = math.fsum(
            self.conflict_cost(task, candidate, other, current[other])
            for other in self.agents
            if other != task
        )
        gamma = self.instance.game_config.gamma
        return (old_delay + gamma * old_conflict) - (new_delay + gamma * new_conflict)

    def factorized_system_cost(self, allocation: Allocation) -> float:
        unary = math.fsum(
            self.unary_cost(agent, allocation.bundle_of(agent)) for agent in self.agents
        )
        pair = math.fsum(
            self.pair_cost(
                left,
                allocation.bundle_of(left),
                right,
                allocation.bundle_of(right),
            )
            for left, right in combinations(self.agents, 2)
        )
        return unary + pair

    def unilateral_gain(
        self, allocation: Allocation, task: AgentId, candidate: Bundle
    ) -> float:
        old = allocation.bundle_of(task)
        if old == candidate:
            return 0.0
        delta = self.unary_cost(task, old) - self.unary_cost(task, candidate)
        for other in self.agents:
            if other == task:
                continue
            current = allocation.bundle_of(other)
            delta += self.pair_cost(task, old, other, current)
            delta -= self.pair_cost(task, candidate, other, current)
        return delta

    def joint_gain(
        self,
        allocation: Allocation,
        left: AgentId,
        left_candidate: Bundle,
        right: AgentId,
        right_candidate: Bundle,
    ) -> float:
        if left == right:
            raise ValueError("joint_gain requires distinct tasks")
        old_left, old_right = allocation.bundle_of(left), allocation.bundle_of(right)
        gain = self.unary_cost(left, old_left) - self.unary_cost(left, left_candidate)
        gain += self.unary_cost(right, old_right) - self.unary_cost(right, right_candidate)
        gain += self.pair_cost(left, old_left, right, old_right)
        gain -= self.pair_cost(left, left_candidate, right, right_candidate)
        for other in self.agents:
            if other in {left, right}:
                continue
            current = allocation.bundle_of(other)
            gain += self.pair_cost(left, old_left, other, current)
            gain -= self.pair_cost(left, left_candidate, other, current)
            gain += self.pair_cost(right, old_right, other, current)
            gain -= self.pair_cost(right, right_candidate, other, current)
        return gain

    def joint_gain_from_unilateral(
        self,
        allocation: Allocation,
        left: AgentId,
        left_candidate: Bundle,
        right: AgentId,
        right_candidate: Bundle,
        left_unilateral_gain: float,
        right_unilateral_gain: float,
    ) -> float:
        """Evaluate a joint gain using cached unilateral gains.

        The correction replaces the two direct-edge terms that are present in
        each unilateral gain, preserving the exact factorized arithmetic while
        avoiding an O(N) external-neighbour scan for every D_i x D_j pair.
        """

        old_left = allocation.bundle_of(left)
        old_right = allocation.bundle_of(right)
        correction = (
            -self.pair_cost(left, old_left, right, old_right)
            + self.pair_cost(left, left_candidate, right, old_right)
            + self.pair_cost(left, old_left, right, right_candidate)
            - self.pair_cost(left, left_candidate, right, right_candidate)
        )
        return left_unilateral_gain + right_unilateral_gain + correction

    def validate_identity(self, allocation: Allocation, tolerance: float = 1e-9) -> None:
        expected = system_cost(
            allocation,
            self.instance.graph,
            self.instance.delays,
            self.instance.game_config.gamma,
        )
        actual = self.factorized_system_cost(allocation)
        if not math.isclose(expected, actual, rel_tol=1e-10, abs_tol=tolerance):
            raise AssertionError(f"factorization mismatch: {expected} != {actual}")
