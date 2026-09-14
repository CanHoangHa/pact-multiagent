from __future__ import annotations

import math
import random
from dataclasses import dataclass

from ._validation import _validate_nonnegative_finite
from .contracts import DelayProvider, InteractionGraph
from .ledger import LedgerSnapshot, snapshot_priced_candidate_costs
from .pricing import priced_cost
from .types import AgentId, Allocation, Bundle, CandidateSet


@dataclass(frozen=True)
class BestResponseDecision:
    """Result of Algorithm 1's filtered best-response step."""

    agent: AgentId
    current_bundle: Bundle
    best_bundle: Bundle
    current_cost: float
    best_cost: float
    epsilon: float

    @property
    def improvement(self) -> float:
        return self.current_cost - self.best_cost

    @property
    def should_move(self) -> bool:
        return self.best_cost < self.current_cost - self.epsilon


@dataclass(frozen=True)
class CandidateProbability:
    bundle: Bundle
    cost: float
    probability: float


@dataclass(frozen=True)
class LogLinearDecision:
    """An unfiltered log-linear draw, which need not improve the current cost."""

    agent: AgentId
    current_bundle: Bundle
    selected_bundle: Bundle
    current_cost: float
    selected_cost: float
    temperature: float
    distribution: tuple[CandidateProbability, ...]


def _priced_candidate_costs(
    agent: AgentId,
    allocation: Allocation,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
) -> tuple[tuple[float, Bundle], ...]:
    return tuple(
        (
            _validate_nonnegative_finite(
                priced_cost(
                    agent,
                    allocation.with_bundle(agent, candidate),
                    graph,
                    delays,
                    gamma,
                ),
                "priced candidate cost",
            ),
            candidate,
        )
        for candidate in candidates
    )


def _best_response_from_scored(
    agent: AgentId,
    current_bundle: Bundle,
    scored: tuple[tuple[float, Bundle], ...],
    epsilon: float,
) -> BestResponseDecision:
    best_cost, best_bundle = min(scored, key=lambda item: (item[0], item[1].sort_key))
    current_cost = next(cost for cost, candidate in scored if candidate == current_bundle)
    return BestResponseDecision(
        agent=agent,
        current_bundle=current_bundle,
        best_bundle=best_bundle,
        current_cost=current_cost,
        best_cost=best_cost,
        epsilon=epsilon,
    )


def best_response(
    agent: AgentId,
    allocation: Allocation,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    epsilon: float = 0.0,
) -> BestResponseDecision:
    """Evaluate Algorithm 1 lines 5-10 against one immutable allocation."""

    epsilon = _validate_nonnegative_finite(epsilon, "epsilon")
    current_bundle = allocation.bundle_of(agent)
    if current_bundle not in candidates:
        raise ValueError("the agent's current bundle must belong to its CandidateSet")

    scored = _priced_candidate_costs(agent, allocation, candidates, graph, delays, gamma)
    return _best_response_from_scored(agent, current_bundle, scored, epsilon)


def best_response_from_snapshot(
    snapshot: LedgerSnapshot,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    epsilon: float = 0.0,
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> BestResponseDecision:
    """Evaluate a best response without reading the joint allocation."""

    epsilon = _validate_nonnegative_finite(epsilon, "epsilon")
    scored = snapshot_priced_candidate_costs(
        snapshot,
        candidates,
        graph,
        delays,
        gamma,
        congestion_price_enabled=congestion_price_enabled,
        conflict_price_enabled=conflict_price_enabled,
    )
    return _best_response_from_scored(
        snapshot.agent,
        snapshot.current_bundle,
        scored,
        epsilon,
    )


def _log_linear_distribution_from_scored(
    scored: tuple[tuple[float, Bundle], ...], temperature: float
) -> tuple[CandidateProbability, ...]:
    minimum_cost = min(cost for cost, _ in scored)
    weights = tuple(math.exp(-(cost - minimum_cost) / temperature) for cost, _ in scored)
    total_weight = math.fsum(weights)
    return tuple(
        CandidateProbability(bundle=candidate, cost=cost, probability=weight / total_weight)
        for (cost, candidate), weight in zip(scored, weights, strict=True)
    )


def log_linear_distribution(
    agent: AgentId,
    allocation: Allocation,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    temperature: float,
) -> tuple[CandidateProbability, ...]:
    """Return the Gibbs distribution from Algorithm 1's ``T > 0`` branch."""

    temperature = _validate_nonnegative_finite(temperature, "temperature")
    if temperature == 0:
        raise ValueError("temperature must be positive for log-linear response")
    current_bundle = allocation.bundle_of(agent)
    if current_bundle not in candidates:
        raise ValueError("the agent's current bundle must belong to its CandidateSet")

    scored = _priced_candidate_costs(agent, allocation, candidates, graph, delays, gamma)
    return _log_linear_distribution_from_scored(scored, temperature)


def log_linear_distribution_from_snapshot(
    snapshot: LedgerSnapshot,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    temperature: float,
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> tuple[CandidateProbability, ...]:
    """Return a Gibbs distribution scored only from the snapshot read set."""

    temperature = _validate_nonnegative_finite(temperature, "temperature")
    if temperature == 0:
        raise ValueError("temperature must be positive for log-linear response")
    scored = snapshot_priced_candidate_costs(
        snapshot,
        candidates,
        graph,
        delays,
        gamma,
        congestion_price_enabled=congestion_price_enabled,
        conflict_price_enabled=conflict_price_enabled,
    )
    return _log_linear_distribution_from_scored(scored, temperature)


def _sample_log_linear_response(
    agent: AgentId,
    current_bundle: Bundle,
    distribution: tuple[CandidateProbability, ...],
    temperature: float,
    rng: random.Random,
) -> LogLinearDecision:
    draw = rng.random()
    cumulative = 0.0
    selected = distribution[-1]
    for candidate in distribution:
        cumulative += candidate.probability
        if draw < cumulative:
            selected = candidate
            break

    current_cost = next(
        candidate.cost for candidate in distribution if candidate.bundle == current_bundle
    )
    return LogLinearDecision(
        agent=agent,
        current_bundle=current_bundle,
        selected_bundle=selected.bundle,
        current_cost=current_cost,
        selected_cost=selected.cost,
        temperature=temperature,
        distribution=distribution,
    )


def log_linear_response(
    agent: AgentId,
    allocation: Allocation,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    temperature: float,
    rng: random.Random,
) -> LogLinearDecision:
    """Sample an unfiltered response using caller-owned randomness."""

    distribution = log_linear_distribution(
        agent,
        allocation,
        candidates,
        graph,
        delays,
        gamma,
        temperature,
    )
    current_bundle = allocation.bundle_of(agent)
    return _sample_log_linear_response(
        agent,
        current_bundle,
        distribution,
        temperature,
        rng,
    )


def log_linear_response_from_snapshot(
    snapshot: LedgerSnapshot,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    temperature: float,
    rng: random.Random,
    *,
    congestion_price_enabled: bool = True,
    conflict_price_enabled: bool = True,
) -> LogLinearDecision:
    """Sample an unfiltered response without reading the joint allocation."""

    distribution = log_linear_distribution_from_snapshot(
        snapshot,
        candidates,
        graph,
        delays,
        gamma,
        temperature,
        congestion_price_enabled=congestion_price_enabled,
        conflict_price_enabled=conflict_price_enabled,
    )
    return _sample_log_linear_response(
        snapshot.agent,
        snapshot.current_bundle,
        distribution,
        temperature,
        rng,
    )
