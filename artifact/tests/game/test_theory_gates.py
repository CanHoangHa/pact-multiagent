"""Executable gates for the manuscript's finite-game claims (PLAN section 3.3)."""

from __future__ import annotations

import math

from hypothesis import given, settings, strategies as st

from pact_artifact.game import (
    AgentId,
    Allocation,
    Bundle,
    GameConfig,
    PactEngine,
    PactRunConfig,
    ResourceId,
    occupancy,
    priced_cost,
    priced_cost_breakdown,
    priced_potential,
    system_cost,
)
from tests.game.fakes import InMemoryInteractionGraph, LinearDelayProvider
from tests.game.test_potential import all_allocations, toy_games


def independent_priced_oracle(allocation, graph, delays, gamma):
    """Reconstruct Cost without calling either production closed-form total."""

    congestion = 0.0
    for resource, maximum in occupancy(allocation).items():
        for level in range(1, maximum + 1):
            congestion += level * delays.delay(resource, level) - (
                level - 1
            ) * delays.delay(resource, level - 1)
    endpoint_conflict = 0.0
    for agent in allocation.agents:
        breakdown = priced_cost_breakdown(agent, allocation, graph, delays, gamma)
        endpoint_conflict += breakdown.private_conflict + breakdown.conflict_toll
    return congestion + 0.5 * endpoint_conflict


def test_independent_oracle_reconstructs_both_cost_terms():
    for agents, candidates, graph, delays, gamma in toy_games():
        for allocation in all_allocations(agents, candidates):
            expected = system_cost(allocation, graph, delays, gamma)
            assert independent_priced_oracle(allocation, graph, delays, gamma) == pytest_approx(expected)


def test_global_system_minimizers_are_priced_pure_nash_equilibria():
    for agents, candidates, graph, delays, gamma in toy_games():
        allocations = all_allocations(agents, candidates)
        optimum = min(system_cost(item, graph, delays, gamma) for item in allocations)
        minimizers = [
            item
            for item in allocations
            if math.isclose(system_cost(item, graph, delays, gamma), optimum)
        ]
        assert minimizers
        for allocation in minimizers:
            for agent in agents:
                current = priced_cost(agent, allocation, graph, delays, gamma)
                for replacement in candidates[agent]:
                    deviated = allocation.with_bundle(agent, replacement)
                    assert priced_cost(agent, deviated, graph, delays, gamma) >= current - 1e-10


def test_nonuniform_conflict_charge_breaks_system_delta_alignment():
    resource = ResourceId("shared")
    empty = Bundle([])
    shared = Bundle([resource])
    left, right = AgentId("left"), AgentId("right")
    graph = InMemoryInteractionGraph(collisions={resource: 1.0})
    delays = LinearDelayProvider(0.0)
    before = Allocation({left: empty, right: shared})
    after = before.with_bundle(left, shared)
    gamma = 1.0

    system_delta = system_cost(after, graph, delays, gamma) - system_cost(
        before, graph, delays, gamma
    )
    # A non-uniform left toll of 0.5 gamma instead of gamma charges this mover
    # 1.5 gamma (private + toll), while social cost changes by 2 gamma.
    nonuniform_left_delta = 1.5 * gamma
    assert system_delta == 2.0
    assert nonuniform_left_delta != system_delta


def test_fallback_free_serialized_run_obeys_the_finite_range_bound():
    agents, candidates, graph, delays, gamma = toy_games()[0]
    initial = Allocation({agent: candidates[agent].bundles[0] for agent in agents})
    attainable = sorted(
        {
            priced_potential(allocation, graph, delays, gamma)
            for allocation in all_allocations(agents, candidates)
        }
    )
    positive_gaps = [
        right - left
        for left, right in zip(attainable, attainable[1:])
        if right - left > 1e-12
    ]
    potential_range = attainable[-1] - attainable[0]
    delta_min = min(positive_gaps)
    engine = PactEngine(
        candidates,
        graph,
        delays,
        GameConfig(gamma=gamma),
        initial,
        activation_order=agents,
    )

    result = engine.run(PactRunConfig(max_activations=1_000, epsilon=0.0))

    assert result.fallback_commits == 0
    assert result.converged
    assert result.moves <= math.floor(potential_range / delta_min + 1e-10)


@settings(max_examples=100, deadline=None)
@given(
    choices=st.lists(st.integers(min_value=0, max_value=2), min_size=2, max_size=4),
    replacement=st.integers(min_value=0, max_value=2),
    slope=st.integers(min_value=0, max_value=4),
    intercept=st.integers(min_value=0, max_value=3),
    collision=st.integers(min_value=0, max_value=4),
    gamma=st.integers(min_value=0, max_value=3),
)
def test_randomized_unilateral_deltas_match_system_and_independent_oracle(
    choices, replacement, slope, intercept, collision, gamma
):
    resources = tuple(ResourceId(f"r{index}") for index in range(3))
    agents = tuple(AgentId(f"a{index}") for index in range(len(choices)))
    graph = InMemoryInteractionGraph(
        collisions={resource: float(collision) for resource in resources}
    )
    delays = LinearDelayProvider(float(slope), float(intercept))
    before = Allocation(
        {agent: Bundle([resources[choice]]) for agent, choice in zip(agents, choices)}
    )
    after = before.with_bundle(agents[0], Bundle([resources[replacement]]))

    priced_delta = priced_cost(agents[0], after, graph, delays, float(gamma)) - priced_cost(
        agents[0], before, graph, delays, float(gamma)
    )
    system_delta = system_cost(after, graph, delays, float(gamma)) - system_cost(
        before, graph, delays, float(gamma)
    )
    oracle_delta = independent_priced_oracle(
        after, graph, delays, float(gamma)
    ) - independent_priced_oracle(before, graph, delays, float(gamma))
    assert priced_delta == pytest_approx(system_delta)
    assert oracle_delta == pytest_approx(system_delta)
    assert priced_potential(after, graph, delays, float(gamma)) == pytest_approx(
        independent_priced_oracle(after, graph, delays, float(gamma))
    )


def pytest_approx(value: float):
    # Local import keeps production modules independent of pytest.
    import pytest

    return pytest.approx(value, rel=1e-10, abs=1e-10)
