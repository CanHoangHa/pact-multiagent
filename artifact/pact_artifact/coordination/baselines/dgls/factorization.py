"""Immutable DGLS view over the validated PACT pair factorization."""

from __future__ import annotations

import hashlib
import json
import math
from array import array
from dataclasses import dataclass
from typing import Mapping

from ....game import AgentId, Bundle
from ...contracts import CoordinationInstance
from ..mgm2.factorization import PairwiseFactorization


@dataclass(frozen=True)
class DGLSEdge:
    left: AgentId
    right: AgentId
    table: array
    left_size: int
    right_size: int
    minimum: float
    maximum: float


@dataclass(frozen=True)
class DGLSStaticFactors:
    """All immutable arrays shared by independent seeded DGLS runs."""

    factorization: PairwiseFactorization
    agents: tuple[AgentId, ...]
    candidates: Mapping[AgentId, tuple[Bundle, ...]]
    candidate_indices: Mapping[AgentId, Mapping[Bundle, int]]
    unary: Mapping[AgentId, tuple[float, ...]]
    edges: Mapping[tuple[AgentId, AgentId], DGLSEdge]
    neighbors: Mapping[AgentId, tuple[AgentId, ...]]
    cache_key: str

    @classmethod
    def build(cls, instance: CoordinationInstance) -> "DGLSStaticFactors":
        factor = PairwiseFactorization(instance)
        agents = tuple(sorted(instance.candidates))
        candidates = {agent: tuple(instance.candidates[agent].bundles) for agent in agents}
        candidate_indices = {
            agent: {bundle: index for index, bundle in enumerate(candidates[agent])}
            for agent in agents
        }
        unary = {
            agent: tuple(float(factor.unary_cost(agent, candidate)) for candidate in candidates[agent])
            for agent in agents
        }
        edges: dict[tuple[AgentId, AgentId], DGLSEdge] = {}
        neighbor_sets = {agent: set() for agent in agents}
        for left in agents:
            for right in factor.neighbors(left):
                if left >= right:
                    continue
                table, left_size, right_size = factor.pair_table(left, right)
                minimum = min(table) if table else 0.0
                maximum = max(table) if table else 0.0
                # Keep only non-constant edges. A constant non-zero factor is
                # already represented by the objective but cannot affect a move.
                # It is intentionally omitted from the coordination graph.
                if math.isclose(minimum, maximum, rel_tol=0.0, abs_tol=1e-15):
                    continue
                edge = DGLSEdge(left, right, table, left_size, right_size, minimum, maximum)
                edges[(left, right)] = edge
                neighbor_sets[left].add(right)
                neighbor_sets[right].add(left)
        neighbors = {agent: tuple(sorted(neighbor_sets[agent])) for agent in agents}
        key = _cache_key(instance, factor, candidates)
        return cls(factor, agents, candidates, candidate_indices, unary, edges, neighbors, key)

    def edge(self, left: AgentId, right: AgentId) -> DGLSEdge:
        if right < left:
            left, right = right, left
        return self.edges[(left, right)]

    def table_value(self, left: AgentId, left_index: int, right: AgentId, right_index: int) -> float:
        edge = self.edge(left, right)
        if edge.left == left:
            return edge.table[left_index * edge.right_size + right_index]
        return edge.table[right_index * edge.right_size + left_index]

    def validate_identity(self, allocation) -> None:
        self.factorization.validate_identity(allocation)


_STATIC_CACHE: dict[str, DGLSStaticFactors] = {}


def clear_static_cache() -> None:
    """Release immutable per-manifest factors (used by worker lifecycle/tests)."""

    _STATIC_CACHE.clear()


def static_factors(instance: CoordinationInstance) -> DGLSStaticFactors:
    # The key is structural, not object identity, so separate cells of one
    # manifest share tables while mutable state remains per-run.
    probe = _cache_key_without_factor(instance)
    cached = _STATIC_CACHE.get(probe)
    if cached is not None:
        return cached
    built = DGLSStaticFactors.build(instance)
    _STATIC_CACHE[probe] = built
    return built


def _cache_key_without_factor(instance: CoordinationInstance) -> str:
    payload = {
        "cache_schema": "dgls-static-factors-v1",
        "factorization_revision": "mgm2-pairwise-factorization-v1",
        "candidate_construction_revision": "manifest-candidate-order-v1",
        "gamma": float(instance.game_config.gamma),
        "agents": [
            {
                "id": agent.value,
                "bundles": [[resource.value for resource in bundle] for bundle in instance.candidates[agent]],
            }
            for agent in sorted(instance.candidates)
        ],
        "delays": {
            resource.value: [float(instance.delays.delay(resource, load)) for load in range(len(instance.candidates) + 1)]
            for resource in sorted({resource for values in instance.candidates.values() for bundle in values for resource in bundle})
        },
    }
    # Resource interaction weights are part of the factorization identity.
    resources = sorted({resource for values in instance.candidates.values() for bundle in values for resource in bundle})
    payload["weights"] = [[float(instance.graph.weight(left, right)) for right in resources] for left in resources]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _cache_key(instance: CoordinationInstance, factor: PairwiseFactorization, candidates) -> str:
    del factor, candidates
    return _cache_key_without_factor(instance)
