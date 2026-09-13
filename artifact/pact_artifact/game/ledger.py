from __future__ import annotations

from dataclasses import dataclass, field
from threading import Condition, Lock
from types import MappingProxyType
from typing import Iterable, Mapping

from .contracts import DelayProvider, InteractionGraph
from .cost import occupancy
from .pricing import (
    _graph_neighbors,
    _priced_bundle_cost_breakdown_from_other_loads,
)
from .types import AgentId, Allocation, Bundle, CandidateSet, ResourceId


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
    _ledger_token: object | None = field(repr=False, compare=False)

    def __init__(
        self,
        agent: AgentId,
        current_bundle: Bundle,
        occupancies: Mapping[ResourceId, int],
        versions: Mapping[ResourceId, int],
        _ledger_token: object | None = None,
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
        object.__setattr__(self, "_ledger_token", _ledger_token)

    @property
    def resources(self) -> tuple[ResourceId, ...]:
        return tuple(self.occupancies)

    def occupancy_of(self, resource: ResourceId) -> int:
        return self.occupancies[resource]

    def version_of(self, resource: ResourceId) -> int:
        return self.versions[resource]


class OccupancyLedger:
    """Serializes bundle transitions over versioned per-resource occupancy."""

    def __init__(self, allocation: Allocation) -> None:
        self._bundles = dict(allocation.items())
        self._occupancies = occupancy(allocation)
        self._versions: dict[ResourceId, int] = {}
        self._token = object()
        self._lock = Lock()
        self._tickets = Condition(self._lock)
        self._next_ticket: dict[ResourceId, int] = {}
        self._serving_ticket: dict[ResourceId, int] = {}

    def snapshot(
        self, agent: AgentId, resources: Iterable[ResourceId]
    ) -> LedgerSnapshot:
        requested = frozenset(resources)
        if not all(isinstance(resource, ResourceId) for resource in requested):
            raise TypeError("snapshot resources must be ResourceId values")
        with self._lock:
            current_bundle = self._bundles[agent]
            occupancies = {
                resource: self._occupancies.get(resource, 0)
                for resource in requested
            }
            versions = {
                resource: self._versions.get(resource, 0) for resource in requested
            }
        return LedgerSnapshot(
            agent,
            current_bundle,
            occupancies,
            versions,
            self._token,
        )

    def snapshot_for_candidates(
        self,
        agent: AgentId,
        candidates: CandidateSet,
        graph: InteractionGraph,
    ) -> LedgerSnapshot:
        snapshot = self.snapshot(agent, candidate_read_set(candidates, graph))
        if snapshot.current_bundle not in candidates:
            raise ValueError("the agent's current bundle must belong to its CandidateSet")
        return snapshot

    def allocation(self) -> Allocation:
        with self._lock:
            return Allocation(self._bundles)

    def try_commit(self, snapshot: LedgerSnapshot, new_bundle: Bundle) -> bool:
        """Atomically commit iff the current action and every read version still match."""

        self._validate_commit_request(snapshot, new_bundle)

        with self._lock:
            if any(
                self._next_ticket.get(resource, 0)
                != self._serving_ticket.get(resource, 0)
                for resource in snapshot.resources
            ):
                return False
            current_bundle = self._bundles[snapshot.agent]
            if current_bundle != snapshot.current_bundle:
                return False
            if any(
                self._versions.get(resource, 0) != version
                for resource, version in snapshot.versions.items()
            ):
                return False

            self._apply_bundle_change(snapshot.agent, new_bundle)
            return True

    def commit_with_ticket(
        self, snapshot: LedgerSnapshot, new_bundle: Bundle
    ) -> Bundle:
        """Commit in per-resource ticket order without stale-version validation."""

        self._validate_commit_request(snapshot, new_bundle)
        resources = snapshot.resources
        with self._tickets:
            assigned = {
                resource: self._next_ticket.get(resource, 0)
                for resource in resources
            }
            for resource, ticket in assigned.items():
                self._next_ticket[resource] = ticket + 1

        # Atomic ticket assignment gives overlapping read sets one consistent
        # order, avoiding cycles between multi-resource fallback requests.
        with self._tickets:
            while any(
                self._serving_ticket.get(resource, 0) != ticket
                for resource, ticket in assigned.items()
            ):
                self._tickets.wait()

            try:
                current_bundle = self._bundles[snapshot.agent]
                if not (
                    current_bundle.resources | new_bundle.resources
                ).issubset(snapshot.occupancies):
                    raise ValueError("ticket does not cover the committed bundles")
                self._apply_bundle_change(snapshot.agent, new_bundle)
            finally:
                for resource, ticket in assigned.items():
                    self._serving_ticket[resource] = ticket + 1
                self._tickets.notify_all()
            return current_bundle

    def _validate_commit_request(
        self, snapshot: LedgerSnapshot, new_bundle: Bundle
    ) -> None:
        if not isinstance(snapshot, LedgerSnapshot):
            raise TypeError("snapshot must be a LedgerSnapshot")
        if not isinstance(new_bundle, Bundle):
            raise TypeError("new_bundle must be a Bundle")
        if snapshot._ledger_token is not self._token:
            raise ValueError("snapshot was not produced by this ledger")
        if not (snapshot.current_bundle.resources | new_bundle.resources).issubset(
            snapshot.occupancies
        ):
            raise ValueError("snapshot does not cover the committed bundles")

    def _apply_bundle_change(self, agent: AgentId, new_bundle: Bundle) -> None:
        current_bundle = self._bundles[agent]
        removed = current_bundle.resources - new_bundle.resources
        added = new_bundle.resources - current_bundle.resources
        for resource in removed:
            load = self._occupancies[resource] - 1
            if load:
                self._occupancies[resource] = load
            else:
                del self._occupancies[resource]
        for resource in added:
            self._occupancies[resource] = self._occupancies.get(resource, 0) + 1

        self._bundles[agent] = new_bundle
        for resource in removed | added:
            self._versions[resource] = self._versions.get(resource, 0) + 1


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
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> tuple[tuple[float, Bundle], ...]:
    """Score ``A_i`` from aggregate local occupancies in ``O(K B Delta_R)`` time."""

    if snapshot.current_bundle not in candidates:
        raise ValueError("the agent's current bundle must belong to its CandidateSet")
    required = candidate_read_set(candidates, graph)
    if not required.issubset(snapshot.occupancies):
        raise ValueError("snapshot does not cover the candidate read set")

    other_loads = {
        resource: _other_occupancy(snapshot, resource) for resource in required
    }
    return tuple(
        (
            _priced_bundle_cost_breakdown_from_other_loads(
                candidate,
                other_loads,
                graph,
                delays,
                gamma,
                congestion_price_enabled=congestion_price_enabled,
                conflict_price_enabled=conflict_price_enabled,
            ).total,
            candidate,
        )
        for candidate in candidates
    )
