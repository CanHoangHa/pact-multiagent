from __future__ import annotations

from array import array
from dataclasses import replace

import pytest

from pact_artifact.coordination import adapt_legacy, load_parameters, run_coordination
from pact_artifact.coordination.baselines.dgls import (
    DGLSConfig,
    DGLSSolver,
    clear_static_cache,
    static_factors,
)
from pact_artifact.coordination.contracts import RunBudget
from pact_artifact.coordination.methods.dgls import DGLSMethod
from pact_artifact.game import Allocation, system_cost

from .test_methods import make_manifest


@pytest.fixture
def episode():
    return adapt_legacy(make_manifest(task_count=4, workspaces=2, workers=3), load_parameters("artifact/configs/parameters.yaml"))


def test_frozen_config_and_yaml_hash():
    config = DGLSConfig.from_yaml("artifact/configs/methods/dgls.yaml")
    assert config == DGLSConfig()
    assert len(config.config_hash) == 64
    assert replace(config, max_rounds=63).config_hash != config.config_hash


def test_static_factorization_matches_common_objective(episode):
    static = static_factors(episode.instance)
    for allocation in [episode.instance.initial_allocation]:
        assert static.factorization.factorized_system_cost(allocation) == pytest.approx(
            system_cost(allocation, episode.instance.graph, episode.instance.delays, episode.instance.game_config.gamma),
            abs=1e-9,
        )
    assert static.cache_key == static_factors(episode.instance).cache_key


def test_dgls_deterministic_and_best_original_cost(episode):
    budget = RunBudget(seed=29, max_decisions=64)
    clear_static_cache()
    first = run_coordination(DGLSMethod(), episode.instance, budget)
    # Rebuild all immutable factors before the second run: this is the actual
    # cold-vs-cached equivalence check, not merely two calls sharing a cache.
    clear_static_cache()
    second = run_coordination(DGLSMethod(), episode.instance, budget)
    assert first.final_allocation == second.final_allocation
    assert first.diagnostics["trace_hash"] == second.diagnostics["trace_hash"]
    assert first.diagnostics["best_cost"] <= first.diagnostics["initial_cost"] + 1e-9
    assert first.diagnostics["termination_reason"] == "ROUND_LIMIT"


def test_dgls_candidate_count_and_logical_message_accounting(episode):
    result = run_coordination(DGLSMethod(), episode.instance, RunBudget(seed=1, max_decisions=3))
    expected_candidates = sum(len(values) for values in episode.instance.candidates.values()) * 3
    assert result.diagnostics["candidate_evaluations"] == expected_candidates
    assert result.diagnostics["logical_messages"] == (
        result.diagnostics["value_messages"]
        + result.diagnostics["gain_messages"]
        + result.diagnostics["sync_messages"]
    )


def test_dgls_unary_only_updates_are_local_messages(episode):
    unary_only = adapt_legacy(
        make_manifest(task_count=1, workspaces=2, workers=1),
        load_parameters("artifact/configs/parameters.yaml"),
    )
    result = run_coordination(
        DGLSMethod(), unary_only.instance, RunBudget(seed=1, max_decisions=4)
    )
    assert result.diagnostics["graph_edges"] == 0
    assert result.diagnostics["sync_messages"] == 0
    assert result.diagnostics["logical_messages"] == (
        result.diagnostics["value_messages"]
        + result.diagnostics["gain_messages"]
    )


def test_dgls_cache_is_mutable_state_isolated(episode):
    clear_static_cache()
    first = run_coordination(DGLSMethod(), episode.instance, RunBudget(seed=1, max_decisions=8))
    second = run_coordination(DGLSMethod(), episode.instance, RunBudget(seed=2, max_decisions=8))
    repeat = run_coordination(DGLSMethod(), episode.instance, RunBudget(seed=1, max_decisions=8))
    assert first.diagnostics["static_cache_key"] == second.diagnostics["static_cache_key"]
    assert first.final_allocation == repeat.final_allocation
    assert first.diagnostics["trace_hash"] == repeat.diagnostics["trace_hash"]


def test_dgls_no_joint_candidate_enumeration(episode):
    result = run_coordination(DGLSMethod(), episode.instance, RunBudget(seed=3, max_decisions=4))
    assert "joint_candidate_evaluations" not in result.diagnostics
    assert result.diagnostics["candidate_evaluations"] == 4 * sum(len(episode.instance.candidates[a]) for a in episode.instance.candidates)


def test_dgls_unpenalized_local_oracle_matches_pairwise_factorization(episode):
    import numpy as np

    static = static_factors(episode.instance)
    penalties = {
        key: np.zeros(edge.left_size * edge.right_size, dtype=np.float64)
        for key, edge in static.edges.items()
    }
    unary = {
        agent: np.zeros(len(static.candidates[agent]), dtype=np.float64)
        for agent in static.agents
    }
    current = dict(episode.instance.initial_allocation.items())
    for agent in static.agents:
        for candidate_index, candidate in enumerate(static.candidates[agent]):
            actual = DGLSSolver._local_effective_cost(
                static, penalties, unary, current, agent, candidate_index
            )
            expected = static.factorization.unary_cost(agent, candidate)
            for neighbor in static.neighbors[agent]:
                expected += static.factorization.pair_cost(
                    agent, candidate, neighbor, current[neighbor]
                )
            assert actual == pytest.approx(expected, abs=1e-9)


def test_dgls_multiplicative_guidance_is_not_headline_objective(episode):
    import numpy as np

    static = static_factors(episode.instance)
    edge_key, edge = next(iter(static.edges.items()))
    penalties = {
        key: np.zeros(value.left_size * value.right_size, dtype=np.float64)
        for key, value in static.edges.items()
    }
    unary = {
        agent: np.zeros(len(static.candidates[agent]), dtype=np.float64)
        for agent in static.agents
    }
    left, right = edge_key
    current = dict(episode.instance.initial_allocation.items())
    left_index = static.candidate_indices[left][current[left]]
    right_index = static.candidate_indices[right][current[right]]
    offset = left_index * edge.right_size + right_index
    penalties[edge_key][offset] = 0.5
    unary[left][left_index] = 0.25
    guided = DGLSSolver._local_effective_cost(
        static, penalties, unary, current, left, left_index
    )
    original = static.factorization.unary_cost(left, current[left])
    for neighbor in static.neighbors[left]:
        original += static.factorization.pair_cost(
            left, current[left], neighbor, current[neighbor]
        )
    assert guided != pytest.approx(original, abs=1e-12)
    assert static.factorization.factorized_system_cost(Allocation(current)) == pytest.approx(
        system_cost(
            Allocation(current),
            episode.instance.graph,
            episode.instance.delays,
            episode.instance.game_config.gamma,
        ),
        abs=1e-9,
    )


def test_column_modifier_update_is_synchronized_and_evaporates(episode):
    static = static_factors(episode.instance)
    edge_key, edge = next(iter(static.edges.items()))
    penalties = {
        key: array("d", [0.0]) * (value.left_size * value.right_size)
        for key, value in static.edges.items()
    }
    unary = {agent: array("d", [0.0]) * len(static.candidates[agent]) for agent in static.agents}
    current = dict(episode.instance.initial_allocation.items())
    ledger = {"modifier_updates": 0}
    left, right = edge_key
    DGLSSolver._update_modifiers(
        static, penalties, unary, current, {(left, right), (right, left)}, DGLSConfig(), ledger
    )
    left_index = static.candidate_indices[left][current[left]]
    right_index = static.candidate_indices[right][current[right]]
    values = penalties[edge_key]
    overlap = left_index * edge.right_size + right_index
    column_sum = sum(values[row * edge.right_size + right_index] for row in range(edge.left_size))
    row_sum = sum(values[left_index * edge.right_size + column] for column in range(edge.right_size))
    assert column_sum + row_sum - values[overlap] == pytest.approx(
        edge.left_size + edge.right_size - 1
    )
    DGLSSolver._update_modifiers(static, penalties, unary, current, set(), DGLSConfig(), ledger)
    assert values[overlap] == pytest.approx(0.5)
