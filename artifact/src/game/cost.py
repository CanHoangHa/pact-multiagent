"""Pure cost and untolled-potential calculations for the PACT game."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from .contracts import DelayProvider, InteractionGraph
from .types import AgentId, Allocation, Bundle, ResourceId


@dataclass(frozen=True)
class CostBreakdown:
    delay: float
    conflict: float

    @property
    def total(self) -> float:
        return self.delay + self.conflict


def _validate_nonnegative_finite(value: float, label: str) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{label} must be numeric") from exc
    if not math.isfinite(numeric) or numeric < 0:
        raise ValueError(f"{label} must be finite and non-negative")
    return numeric


def _validate_gamma(gamma: float) -> float:
    return _validate_nonnegative_finite(gamma, "gamma")


def _delay_value(delays: DelayProvider, resource: ResourceId, load: int) -> float:
    if not isinstance(load, int) or isinstance(load, bool):
        raise TypeError("occupancy must be an integer")
    if load < 0:
        raise ValueError("occupancy must be non-negative")
    return _validate_nonnegative_finite(
        delays.delay(resource, load), f"delay for {resource.value} at occupancy {load}"
    )


def occupancy(allocation: Allocation) -> dict[ResourceId, int]:
    """Compute occupancy ``n_r(a)`` for every resource in the allocation."""

    counts: Counter[ResourceId] = Counter()
    for _, bundle in allocation.items():
        counts.update(bundle.resources)
    return dict(sorted(counts.items()))


def interaction_weight(
    left: ResourceId, right: ResourceId, graph: InteractionGraph
) -> float:
    """Evaluate ``h(left, right)`` and enforce the pairwise model's symmetry."""

    if left == right:
        return _validate_nonnegative_finite(
            graph.collision_weight(left), f"collision weight for {left.value}"
        )
    forward = _validate_nonnegative_finite(
        graph.weight(left, right), f"graph weight {left.value}, {right.value}"
    )
    reverse = _validate_nonnegative_finite(
        graph.weight(right, left), f"graph weight {right.value}, {left.value}"
    )
    if not math.isclose(forward, reverse, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError("interaction graph weights must be symmetric")
    return forward


def pair_conflict(
    bundle_i: Bundle, bundle_j: Bundle, graph: InteractionGraph
) -> float:
    """Compute Eq. 1, ``c_ij = sum_{r in a_i, s in a_j} h(r, s)``."""

    return math.fsum(
        interaction_weight(left, right, graph)
        for left in bundle_i
        for right in bundle_j
    )


def private_cost_breakdown(
    agent: AgentId,
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> CostBreakdown:
    gamma = _validate_gamma(gamma)
    loads = occupancy(allocation)
    bundle = allocation.bundle_of(agent)
    delay_cost = math.fsum(_delay_value(delays, resource, loads[resource]) for resource in bundle)
    conflict_cost = gamma * math.fsum(
        pair_conflict(bundle, allocation.bundle_of(other), graph)
        for other in allocation.agents
        if other != agent
    )
    return CostBreakdown(delay=delay_cost, conflict=conflict_cost)


def private_cost(
    agent: AgentId,
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> float:
    """Eq. 2: ``c_i = sum_r d_r(n_r) + gamma sum_{j!=i} c_ij``."""

    return private_cost_breakdown(agent, allocation, graph, delays, gamma).total


def _total_pair_conflict(allocation: Allocation, graph: InteractionGraph) -> float:
    return math.fsum(
        pair_conflict(allocation.bundle_of(left), allocation.bundle_of(right), graph)
        for left, right in combinations(allocation.agents, 2)
    )


def system_cost(
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> float:
    """``Cost(a) = sum_r n_r d_r(n_r) + 2 gamma sum_{i<j} c_ij``."""

    gamma = _validate_gamma(gamma)
    loads = occupancy(allocation)
    congestion = math.fsum(
        load * _delay_value(delays, resource, load) for resource, load in loads.items()
    )
    return congestion + 2.0 * gamma * _total_pair_conflict(allocation, graph)


def untolled_potential(
    allocation: Allocation,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> float:
    """Untolled Rosenthal potential with one conflict term per unordered pair."""

    gamma = _validate_gamma(gamma)
    loads = occupancy(allocation)
    congestion = math.fsum(
        _delay_value(delays, resource, load)
        for resource, maximum in loads.items()
        for load in range(1, maximum + 1)
    )
    return congestion + gamma * _total_pair_conflict(allocation, graph)
