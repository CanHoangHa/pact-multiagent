from __future__ import annotations

import math
from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Mapping

from .contracts import DelayProvider, InteractionGraph
from .cost import (
    _delay_value,
    _validate_gamma,
    _validate_nonnegative_finite,
    interaction_weight,
    occupancy,
)
from .pricing import congestion_toll
from .types import AgentId, Allocation, Bundle, CandidateSet, ResourceId


def _graph_neighbors(
    resource: ResourceId, graph: InteractionGraph
) -> tuple[ResourceId, ...]:
    neighbors = set(graph.neighbors(resource))
    if not all(isinstance(neighbor, ResourceId) for neighbor in neighbors):
        raise TypeError("graph neighbors must be ResourceId values")
    if resource in neighbors:
        raise ValueError("graph neighbors must contain only cross-resource edges")
    return tuple(sorted(neighbors))


def candidate_read_set(
    candidates: CandidateSet, graph: InteractionGraph
) -> frozenset[ResourceId]:
    """Resources whose occupancies can affect the score of any action in ``A_i``."""

    candidate_resources = frozenset(
        resource for bundle in candidates for resource in bundle
    )
    neighbors = {
        neighbor
        for resource in candidate_resources
        for neighbor in _graph_neighbors(resource, graph)
    }
    return candidate_resources | neighbors


@dataclass(frozen=True, init=False)
class LedgerSnapshot:
    """Immutable partial view; access outside its read set fails explicitly."""

    agent: AgentId
    current_bundle: Bundle
    occupancies: Mapping[ResourceId, int]
    versions: Mapping[ResourceId, int]

    def __init__(
        self,
        agent: AgentId,
        current_bundle: Bundle,
        occupancies: Mapping[ResourceId, int],
        versions: Mapping[ResourceId, int],
    ) -> None:
        copied_occupancies = dict(occupancies)
        copied_versions = dict(versions)
        if not isinstance(agent, AgentId):
            raise TypeError("snapshot agent must be an AgentId")
        if not isinstance(current_bundle, Bundle):
            raise TypeError("snapshot current_bundle must be a Bundle")
        if copied_occupancies.keys() != copied_versions.keys():
            raise ValueError("snapshot occupancy and version resources must match")
        if not all(isinstance(resource, ResourceId) for resource in copied_occupancies):
            raise TypeError("snapshot resources must be ResourceId values")
        for load in copied_occupancies.values():
            if not isinstance(load, int) or isinstance(load, bool):
                raise TypeError("snapshot occupancies must be integers")
            if load < 0:
                raise ValueError("snapshot occupancies must be non-negative")
        for version in copied_versions.values():
            if not isinstance(version, int) or isinstance(version, bool):
                raise TypeError("snapshot versions must be integers")
            if version < 0:
                raise ValueError("snapshot versions must be non-negative")
        object.__setattr__(self, "agent", agent)
        object.__setattr__(self, "current_bundle", current_bundle)
        object.__setattr__(
            self,
            "occupancies",
            MappingProxyType(dict(sorted(copied_occupancies.items()))),
        )
        object.__setattr__(
            self,
            "versions",
            MappingProxyType(dict(sorted(copied_versions.items()))),
        )

    @property
    def resources(self) -> tuple[ResourceId, ...]:
        return tuple(self.occupancies)

    def occupancy_of(self, resource: ResourceId) -> int:
        return self.occupancies[resource]

    def version_of(self, resource: ResourceId) -> int:
        return self.versions[resource]


class OccupancyLedger:
    def __init__(self, allocation: Allocation) -> None:
        self._bundles = dict(allocation.items())
        self._occupancies = occupancy(allocation)
        self._versions: dict[ResourceId, int] = {}

    def snapshot(
        self, agent: AgentId, resources: Iterable[ResourceId]
    ) -> LedgerSnapshot:
        requested = frozenset(resources)
        if not all(isinstance(resource, ResourceId) for resource in requested):
            raise TypeError("snapshot resources must be ResourceId values")
        current_bundle = self._bundles[agent]
        occupancies = {
            resource: self._occupancies.get(resource, 0) for resource in requested
        }
        versions = {resource: self._versions.get(resource, 0) for resource in requested}
        return LedgerSnapshot(agent, current_bundle, occupancies, versions)

    def snapshot_for_candidates(
        self,
        agent: AgentId,
        candidates: CandidateSet,
        graph: InteractionGraph,
    ) -> LedgerSnapshot:
        current_bundle = self._bundles[agent]
        if current_bundle not in candidates:
            raise ValueError("the agent's current bundle must belong to its CandidateSet")
        return self.snapshot(agent, candidate_read_set(candidates, graph))


def _other_occupancy(snapshot: LedgerSnapshot, resource: ResourceId) -> int:
    load = snapshot.occupancy_of(resource) - int(resource in snapshot.current_bundle)
    if load < 0:
        raise ValueError("snapshot occupancy is inconsistent with the agent's bundle")
    return load


def snapshot_priced_candidate_costs(
    snapshot: LedgerSnapshot,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> tuple[tuple[float, Bundle], ...]:
    """Score ``A_i`` from aggregate local occupancies in ``O(K B Delta_R)`` time."""

    gamma = _validate_gamma(gamma)
    if snapshot.current_bundle not in candidates:
        raise ValueError("the agent's current bundle must belong to its CandidateSet")
    required = candidate_read_set(candidates, graph)
    if not required.issubset(snapshot.occupancies):
        raise ValueError("snapshot does not cover the candidate read set")

    candidate_resources = frozenset(
        resource for bundle in candidates for resource in bundle
    )
    neighbors = {
        resource: _graph_neighbors(resource, graph) for resource in candidate_resources
    }
    other_loads = {
        resource: _other_occupancy(snapshot, resource) for resource in required
    }
    scored: list[tuple[float, Bundle]] = []
    for candidate in candidates:
        delay_cost = math.fsum(
            _delay_value(delays, resource, other_loads[resource] + 1)
            + congestion_toll(resource, other_loads[resource] + 1, delays)
            for resource in candidate
        )
        conflict = math.fsum(
            interaction_weight(resource, resource, graph) * other_loads[resource]
            + math.fsum(
                interaction_weight(resource, neighbor, graph) * other_loads[neighbor]
                for neighbor in neighbors[resource]
            )
            for resource in candidate
        )
        total = _validate_nonnegative_finite(
            delay_cost + 2.0 * gamma * conflict,
            "snapshot-priced candidate cost",
        )
        scored.append((total, candidate))
    return tuple(scored)
