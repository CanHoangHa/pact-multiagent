"""Problem-specific destroy and repair operators for ALNS."""

from __future__ import annotations

import math
from typing import Iterable

from ....game import AgentId, Bundle, occupancy, pair_conflict
from ...contracts import CoordinationInstance
from .state import ALNSState


def removal_count(state: ALNSState, fraction: float) -> int:
    # ``round`` has language-level banker-rounding semantics (e.g. round(2.5)
    # is 2), which made the destroy neighbourhood depend on an accidental
    # Python detail.  A fraction describes a requested portion, so round up
    # deterministically while retaining at least one task.
    return max(
        1,
        min(
            len(state.instance.candidates),
            math.ceil(fraction * len(state.instance.candidates)),
        ),
    )


def _partial(state: ALNSState, selected: Iterable[AgentId], name: str) -> ALNSState:
    selected = tuple(sorted(selected))
    remaining = {agent: bundle for agent, bundle in state.bundles.items() if agent not in selected}
    return state.with_partial(remaining, selected, name)


def random_removal(state: ALNSState, rng, *, fraction: float) -> ALNSState:
    agents = tuple(sorted(state.bundles))
    count = removal_count(state, fraction)
    if hasattr(rng, "choice") and hasattr(rng, "integers"):
        chosen = tuple(rng.choice(agents, size=count, replace=False).tolist())
    else:
        chosen = tuple(rng.sample(list(agents), count))
    return _partial(state, chosen, "random_removal")


def congestion_hotspot_removal(state: ALNSState, rng, *, fraction: float) -> ALNSState:
    del rng
    instance = state.instance
    allocation = state.to_allocation()
    loads = {resource.value: count for resource, count in occupancy(allocation).items()}
    scores = {
        agent: math.fsum(
            _removal_contribution(instance, bundle, loads)
            for bundle in (state.bundles[agent],)
        )
        for agent in state.bundles
    }
    ordered = sorted(scores, key=lambda agent: (-scores[agent], agent.value))
    return _partial(state, ordered[: removal_count(state, fraction)], "congestion_hotspot_removal")


def _removal_contribution(
    instance: CoordinationInstance, bundle: Bundle, loads: dict[str, int]
) -> float:
    """Return the congestion cost removed by taking ``bundle`` out.

    The hotspot is intended to identify tasks whose removal reduces the current
    system congestion.  It therefore uses ``n*d(n) - (n-1)*d(n-1)`` at the
    current load, rather than the opposite, add-one marginal.
    """

    contributions = []
    for resource in bundle:
        current = loads.get(resource.value, 0)
        if current <= 0:
            continue
        before = current * instance.delays.delay(resource, current)
        after_load = current - 1
        after = (
            after_load * instance.delays.delay(resource, after_load)
            if after_load
            else 0.0
        )
        contributions.append(before - after)
    return math.fsum(contributions)


def conflict_hotspot_removal(state: ALNSState, rng, *, fraction: float) -> ALNSState:
    del rng
    instance = state.instance
    agents = tuple(sorted(state.bundles))
    scores = {
        agent: math.fsum(
            2.0 * instance.game_config.gamma * pair_conflict(
                state.bundles[agent], state.bundles[other], instance.graph
            )
            for other in agents
            if other != agent
        )
        for agent in agents
    }
    ordered = sorted(scores, key=lambda agent: (-scores[agent], agent.value))
    return _partial(state, ordered[: removal_count(state, fraction)], "conflict_hotspot_removal")


def _insertion_marginal(
    state: ALNSState,
    assignments: dict[AgentId, Bundle],
    agent: AgentId,
    candidate: Bundle,
) -> float:
    """Return the exact objective increment for one partial-state insertion.

    Only already assigned tasks participate in the marginal.  In particular,
    this function never completes unresolved tasks with an arbitrary candidate.
    """

    state.ledger.record_candidate()
    factorization = state.factorization
    assert factorization is not None
    return math.fsum(
        [
            factorization.unary_cost(agent, candidate),
            *(
                factorization.pair_cost(agent, candidate, other, bundle)
                for other, bundle in sorted(assignments.items())
                if other != agent
            ),
        ]
    )


def greedy_insertion(state: ALNSState, rng, **kwargs) -> ALNSState:
    del rng, kwargs
    current = dict(state.bundles)
    remaining = list(state.removed)
    while remaining:
        agent = min(remaining, key=lambda item: item.value)
        scored = [
            (candidate_cost, candidate)
            for candidate in state.instance.candidates[agent]
            for candidate_cost in (_insertion_marginal(state, current, agent, candidate),)
        ]
        _, chosen = min(scored, key=lambda item: (item[0], tuple(resource.value for resource in item[1])))
        current[agent] = chosen
        remaining.remove(agent)
    result = ALNSState(state.instance, current, state.ledger, iteration=state.iteration + 1, destroy_operator=state.destroy_operator, repair_operator="greedy_insertion")
    return result


def regret_2_insertion(state: ALNSState, rng, **kwargs) -> ALNSState:
    del rng, kwargs
    current = dict(state.bundles)
    remaining = list(state.removed)
    while remaining:
        options: dict[AgentId, list[tuple[float, Bundle]]] = {}
        for agent in remaining:
            options[agent] = sorted(
                [
                    (
                        _insertion_marginal(state, current, agent, candidate),
                        candidate,
                    )
                    for candidate in state.instance.candidates[agent]
                ],
                key=lambda item: (item[0], tuple(resource.value for resource in item[1])),
            )
        def priority(agent: AgentId) -> tuple[float, float, str]:
            values = options[agent]
            regret = values[1][0] - values[0][0] if len(values) > 1 else float("inf")
            return (-regret, values[0][0], agent.value)
        agent = min(remaining, key=priority)
        current[agent] = options[agent][0][1]
        remaining.remove(agent)
    return ALNSState(state.instance, current, state.ledger, iteration=state.iteration + 1, destroy_operator=state.destroy_operator, repair_operator="regret_2_insertion")


DESTROY_OPERATORS = (random_removal, congestion_hotspot_removal, conflict_hotspot_removal)
REPAIR_OPERATORS = (greedy_insertion, regret_2_insertion)
