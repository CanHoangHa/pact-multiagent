"""Externality prices and priced-game cost functions."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from ._validation import _validate_nonnegative_finite
from .contracts import DelayProvider, InteractionGraph
from .cost import (
    _delay_value,
    _total_pair_conflict,
    _validate_gamma,
    interaction_weight,
    occupancy,
)
from .types import AgentId, Allocation, Bundle, ResourceId


@dataclass(frozen=True)
class PricedCostBreakdown:
    base_delay: float
    congestion_toll: float
    private_conflict: float
    conflict_toll: float

    @property
    def total(self) -> float:
        return (
            self.base_delay
            + self.congestion_toll
            + self.private_conflict
            + self.conflict_toll
        )


def _graph_neighbors(
    resource: ResourceId, graph: InteractionGraph
) -> tuple[ResourceId, ...]:
    neighbors = set(graph.neighbors(resource))
    if not all(isinstance(neighbor, ResourceId) for neighbor in neighbors):
        raise TypeError("graph neighbors must be ResourceId values")
    if resource in neighbors:
        raise ValueError("graph neighbors must contain only cross-resource edges")
    return tuple(sorted(neighbors))


def _other_load(
    other_loads: Mapping[ResourceId, int], resource: ResourceId
) -> int:
    load = other_loads.get(resource, 0)
    if not isinstance(load, int) or isinstance(load, bool):
        raise TypeError("other-agent occupancies must be integers")
    if load < 0:
        raise ValueError("other-agent occupancies must be non-negative")
    return load


def _bundle_conflict_from_other_loads(
    bundle: Bundle,
    other_loads: Mapping[ResourceId, int],
    graph: InteractionGraph,
) -> float:
    return math.fsum(
        interaction_weight(resource, resource, graph)
        * _other_load(other_loads, resource)
        + math.fsum(
            interaction_weight(resource, neighbor, graph)
            * _other_load(other_loads, neighbor)
            for neighbor in _graph_neighbors(resource, graph)
        )
        for resource in bundle
    )


def _priced_bundle_cost_breakdown_from_other_loads(
    bundle: Bundle,
    other_loads: Mapping[ResourceId, int],
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> PricedCostBreakdown:
    gamma = _validate_gamma(gamma)
    candidate_loads = {
        resource: _other_load(other_loads, resource) + 1 for resource in bundle
    }
    base_delay = math.fsum(
        _delay_value(delays, resource, candidate_loads[resource])
        for resource in bundle
    )
    toll = (
        math.fsum(
            congestion_toll(resource, candidate_loads[resource], delays)
            for resource in bundle
        )
        if congestion_price_enabled
        else 0.0
    )
    private_conflict = _validate_nonnegative_finite(
        gamma * _bundle_conflict_from_other_loads(bundle, other_loads, graph),
        "private conflict cost",
    )
    return PricedCostBreakdown(
        base_delay=base_delay,
        congestion_toll=toll,
        private_conflict=private_conflict,
        conflict_toll=private_conflict if conflict_price_enabled else 0.0,
    )


def _allocation_other_loads(
    agent: AgentId, allocation: Allocation
) -> tuple[Bundle, dict[ResourceId, int]]:
    bundle = allocation.bundle_of(agent)
    loads = occupancy(allocation)
    return bundle, {
        resource: load - int(resource in bundle) for resource, load in loads.items()
    }


def congestion_toll(
    resource: ResourceId, load: int, delays: DelayProvider
) -> float:
    """Eq. 3: ``tau_r(n)=(n-1)[d_r(n)-d_r(n-1)]``; zero for n <= 1."""

    if not isinstance(load, int) or isinstance(load, bool):
        raise TypeError("occupancy must be an integer")
    if load < 0:
        raise ValueError("occupancy must be non-negative")
    if load <= 1:
        return 0.0
    current = _delay_value(delays, resource, load)
    previous = _delay_value(delays, resource, load - 1)
    if current < previous and not math.isclose(current, previous, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError("delay must be nondecreasing with occupancy")
    return (load - 1) * (current - previous)


def conflict_price(
    agent: AgentId,
    allocation: Allocation,
    graph: InteractionGraph,
    gamma: float,
) -> float:
    """Conflict externality ``sigma_i(a) = gamma sum_{j!=i} c_ij``."""

    gamma = _validate_gamma(gamma)
    bundle, other_loads = _allocation_other_loads(agent, allocation)
    return _validate_nonnegative_finite(
        gamma * _bundle_conflict_from_other_loads(bundle, other_loads, graph),
        "conflict price",
    )


def priced_cost_breakdown(
    agent: AgentId,
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> PricedCostBreakdown:
    bundle, other_loads = _allocation_other_loads(agent, allocation)
    return _priced_bundle_cost_breakdown_from_other_loads(
        bundle,
        other_loads,
        graph,
        delays,
        gamma,
        congestion_price_enabled=congestion_price_enabled,
        conflict_price_enabled=conflict_price_enabled,
    )


def priced_cost(
    agent: AgentId,
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> float:
    """Eq. 6 priced cost; both private and external conflict terms are charged."""

    return priced_cost_breakdown(
        agent,
        allocation,
        graph,
        delays,
        gamma,
        congestion_price_enabled=congestion_price_enabled,
        conflict_price_enabled=conflict_price_enabled,
    ).total


def congestion_only_potential(
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> float:
    """Ablation potential: price congestion but leave conflict externality unpriced."""

    gamma = _validate_gamma(gamma)
    loads = occupancy(allocation)
    congestion = math.fsum(
        load * _delay_value(delays, resource, load) for resource, load in loads.items()
    )
    return congestion + gamma * _total_pair_conflict(allocation, graph)


def priced_potential(
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> float:
    """Priced potential ``Phi^pi``; Proposition 4.4 gives ``Phi^pi = Cost``."""

    gamma = _validate_gamma(gamma)
    loads = occupancy(allocation)
    congestion = math.fsum(
        load * _delay_value(delays, resource, load) for resource, load in loads.items()
    )
    return congestion + 2.0 * gamma * _total_pair_conflict(allocation, graph)
