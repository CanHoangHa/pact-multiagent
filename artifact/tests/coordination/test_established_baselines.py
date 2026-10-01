from __future__ import annotations

import importlib.util
import json
import random
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

from pact_artifact.coordination import AllocationRunner, adapt_legacy, run_coordination
from pact_artifact.coordination.baselines.alns import ALNSState
from pact_artifact.coordination.baselines.alns import ALNSConfig
from pact_artifact.coordination.baselines.alns.operators import (
    conflict_hotspot_removal,
    congestion_hotspot_removal,
    greedy_insertion,
    _insertion_marginal,
    _removal_contribution,
    random_removal,
    regret_2_insertion,
    removal_count,
)
from pact_artifact.coordination.baselines.common import EvaluationLedger
from pact_artifact.coordination.baselines.mgm2 import MGM2Config, MGM2Solver, PairwiseFactorization
from pact_artifact.coordination.baselines.mgm2.solver import _Group, MGM2Solver as _SolverImpl
from pact_artifact.coordination.contracts import CoordinationResult, RunBudget, TerminationReason
from pact_artifact.coordination.extension_contract import (
    build_established_baseline_extension_contract,
)
from pact_artifact.coordination.methods import EXTENSION_METHODS, IndependentChoice
from pact_artifact.coordination.methods.mgm2 import MGM2Method
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH, load_parameters
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.trace import RunIdentity, read_trace
from pact_artifact.coordination.trace.schema import TRACE_SCHEMA_VERSION
from pact_artifact.game import Allocation, CandidateSet, system_cost

from .test_methods import make_manifest


requires_posix_batch_lock = pytest.mark.skipif(
    sys.platform == "win32",
    reason="extension batch locking requires the pinned POSIX runtime",
)


@pytest.fixture
def parameters():
    return load_parameters(DEFAULT_PARAMETERS_PATH)


@pytest.fixture
def episode(parameters):
    return adapt_legacy(make_manifest(task_count=5, workspaces=2, workers=3), parameters)


def test_extension_registry_is_additive_and_frozen_registry_is_unchanged():
    assert tuple(EXTENSION_METHODS) == ("alns", "dgls")
    assert IndependentChoice().name == "independent_choice"


def test_factorization_identity_random_allocations(episode):
    instance = episode.instance
    factor = PairwiseFactorization(instance)
    rng = random.Random(20260927)
    for _ in range(50):
        allocation = Allocation(
            {
                agent: rng.choice(instance.candidates[agent].bundles)
                for agent in sorted(instance.candidates)
            }
        )
        expected = system_cost(
            allocation, instance.graph, instance.delays, instance.game_config.gamma
        )
        assert factor.factorized_system_cost(allocation) == pytest.approx(expected, abs=1e-9)


def test_mgm2_rejects_non_affine_registered_delays(episode):
    class NonAffineDelays:
        def delay(self, resource, occupancy):
            return float(occupancy * occupancy + 1)

    with pytest.raises(ValueError, match="affine"):
        PairwiseFactorization(replace(episode.instance, delays=NonAffineDelays()))


def test_unilateral_and_bilateral_gains_match_full_objective(episode):
    instance = episode.instance
    factor = PairwiseFactorization(instance)
    rng = random.Random(17)
    for _ in range(25):
        allocation = Allocation(
            {
                agent: rng.choice(instance.candidates[agent].bundles)
                for agent in sorted(instance.candidates)
            }
        )
        old = system_cost(allocation, instance.graph, instance.delays, instance.game_config.gamma)
        agent = rng.choice(sorted(instance.candidates))
        candidate = rng.choice(instance.candidates[agent].bundles)
        expected = old - system_cost(
            allocation.with_bundle(agent, candidate),
            instance.graph,
            instance.delays,
            instance.game_config.gamma,
        )
        assert factor.unilateral_gain(allocation, agent, candidate) == pytest.approx(expected, abs=1e-9)

        left, right = sorted(instance.candidates)[:2]
        left_candidate = rng.choice(instance.candidates[left].bundles)
        right_candidate = rng.choice(instance.candidates[right].bundles)
        joint = allocation.with_bundle(left, left_candidate).with_bundle(right, right_candidate)
        expected_joint = old - system_cost(
            joint, instance.graph, instance.delays, instance.game_config.gamma
        )
        assert factor.joint_gain(
            allocation, left, left_candidate, right, right_candidate
        ) == pytest.approx(expected_joint, abs=1e-9)
        assert factor.joint_gain_from_unilateral(
            allocation,
            left,
            left_candidate,
            right,
            right_candidate,
            factor.unilateral_gain(allocation, left, left_candidate),
            factor.unilateral_gain(allocation, right, right_candidate),
        ) == pytest.approx(expected_joint, abs=1e-9)


def test_indexed_pair_table_matches_reference_gain_on_random_moves(episode):
    instance = episode.instance
    factor = PairwiseFactorization(instance)
    rng = random.Random(20260927)
    for _ in range(50):
        allocation = Allocation(
            {
                agent: rng.choice(instance.candidates[agent].bundles)
                for agent in sorted(instance.candidates)
            }
        )
        left, right = sorted(instance.candidates)[:2]
        left_candidate = rng.choice(instance.candidates[left].bundles)
        right_candidate = rng.choice(instance.candidates[right].bundles)
        left_gain = factor.unilateral_gain(allocation, left, left_candidate)
        right_gain = factor.unilateral_gain(allocation, right, right_candidate)
        reference = factor.joint_gain(
            allocation, left, left_candidate, right, right_candidate
        )
        indexed = factor.joint_gain_from_table(
            allocation,
            left,
            left_candidate,
            right,
            right_candidate,
            left_gain,
            right_gain,
        )
        assert indexed == pytest.approx(reference, abs=1e-9)


def test_dense_index_order_is_candidate_set_order(episode):
    factor = PairwiseFactorization(episode.instance)
    for agent in sorted(episode.instance.candidates):
        bundles = episode.instance.candidates[agent].bundles
        assert [factor.candidate_index(agent, bundle) for bundle in bundles] == list(
            range(len(bundles))
        )


def test_bilateral_gain_counts_the_direct_pair_factor_once(parameters):
    episode = adapt_legacy(make_manifest(task_count=2, workspaces=2, workers=3), parameters)
    instance = episode.instance
    factor = PairwiseFactorization(instance)
    left, right = sorted(instance.candidates)
    old = instance.initial_allocation
    left_candidate = instance.candidates[left].bundles[-1]
    right_candidate = instance.candidates[right].bundles[-1]
    expected = (
        factor.unary_cost(left, old.bundle_of(left))
        - factor.unary_cost(left, left_candidate)
        + factor.unary_cost(right, old.bundle_of(right))
        - factor.unary_cost(right, right_candidate)
        + factor.pair_cost(left, old.bundle_of(left), right, old.bundle_of(right))
        - factor.pair_cost(left, left_candidate, right, right_candidate)
    )
    assert factor.joint_gain(
        old, left, left_candidate, right, right_candidate
    ) == pytest.approx(expected, abs=1e-9)


def test_mgm2_is_deterministic_and_does_not_increase_common_cost(episode):
    instance = episode.instance
    budget = RunBudget(seed=20260927, max_decisions=4000)
    first = run_coordination(MGM2Method(MGM2Config(max_cycles=12)), instance, budget)
    second = run_coordination(MGM2Method(MGM2Config(max_cycles=12)), instance, budget)
    assert first.final_allocation == second.final_allocation
    for key, value in first.diagnostics.items():
        if key != "runtime_ms":
            assert second.diagnostics[key] == value
    initial = system_cost(
        instance.initial_allocation, instance.graph, instance.delays, instance.game_config.gamma
    )
    final = system_cost(
        first.final_allocation, instance.graph, instance.delays, instance.game_config.gamma
    )
    assert final <= initial + 1e-9
    assert first.diagnostics["logical_messages"] >= first.diagnostics["rounds"]


@pytest.mark.parametrize(
    "destroy",
    [random_removal, congestion_hotspot_removal, conflict_hotspot_removal],
)
@pytest.mark.parametrize("repair", [greedy_insertion, regret_2_insertion])
def test_alns_destroy_repair_restores_complete_feasible_state(episode, destroy, repair):
    instance = episode.instance
    state = ALNSState(
        instance=instance,
        bundles=dict(instance.initial_allocation.items()),
        ledger=EvaluationLedger(),
    )
    destroyed = destroy(state, random.Random(11), fraction=0.4)
    repaired = repair(destroyed, random.Random(11))
    assert not repaired.removed
    assert set(repaired.bundles) == set(instance.candidates)
    assert all(repaired.bundles[agent] in instance.candidates[agent] for agent in instance.candidates)


def test_alns_solver_reproducible_when_optional_framework_is_installed(episode):
    pytest.importorskip("alns")
    from pact_artifact.coordination.methods.alns import ALNSMethod

    budget = RunBudget(seed=17, max_decisions=4)
    first = run_coordination(ALNSMethod(), episode.instance, budget)
    second = run_coordination(ALNSMethod(), episode.instance, budget)
    assert first.final_allocation == second.final_allocation
    for key, value in first.diagnostics.items():
        if key != "runtime_ms":
            assert second.diagnostics[key] == value
    assert first.diagnostics["best_cost"] <= first.diagnostics["initial_cost"] + 1e-9
    assert first.diagnostics["iterations"] == budget.max_decisions
    assert first.decisions == budget.max_decisions
    assert first.diagnostics["candidate_evaluations"] > first.diagnostics["full_objective_evaluations"]


def test_alns_completes_64_iterations_when_budget_allows(episode):
    pytest.importorskip("alns")
    from pact_artifact.coordination.methods.alns import ALNSMethod

    result = ALNSMethod().run(episode.instance, RunBudget(seed=17, max_decisions=64))
    assert result.decisions == 64
    assert result.diagnostics["iterations"] == 64
    assert result.termination is TerminationReason.COMPLETED
    assert result.diagnostics["decision_unit"] == "completed_iterations"
    assert result.diagnostics["full_objective_evaluations"] > 0


def test_alns_initialization_is_the_canonical_instance_allocation(episode):
    state = ALNSState(
        instance=episode.instance,
        bundles=dict(episode.instance.initial_allocation.items()),
        ledger=EvaluationLedger(),
    )
    assert state.to_allocation() == episode.instance.initial_allocation


def test_alns_insertion_marginal_depends_only_on_assigned_tasks(episode):
    """Unassigned candidate order cannot affect an insertion marginal."""

    state = ALNSState(
        instance=episode.instance,
        bundles=dict(episode.instance.initial_allocation.items()),
        ledger=EvaluationLedger(),
    )
    destroyed = random_removal(state, random.Random(1), fraction=0.4)
    target = destroyed.removed[0]
    partial = dict(destroyed.bundles)
    candidates = tuple(episode.instance.candidates[target])
    scores = [
        _insertion_marginal(destroyed, partial, target, candidate)
        for candidate in candidates
    ]
    assert len(set(scores)) > 1

    unresolved = destroyed.removed[1]
    reordered = object.__new__(CandidateSet)
    object.__setattr__(
        reordered,
        "bundles",
        tuple(reversed(tuple(episode.instance.candidates[unresolved]))),
    )
    candidates_by_agent = dict(destroyed.instance.candidates)
    candidates_by_agent[unresolved] = reordered
    reordered_instance = replace(destroyed.instance, candidates=candidates_by_agent)
    reordered_state = ALNSState(
        reordered_instance,
        dict(destroyed.bundles),
        EvaluationLedger(),
        removed=destroyed.removed,
        destroy_operator=destroyed.destroy_operator,
        factorization=destroyed.factorization,
    )
    reordered_scores = [
        _insertion_marginal(reordered_state, partial, target, candidate)
        for candidate in candidates
    ]
    assert reordered_scores == pytest.approx(scores)


def test_mgm2_receiver_selects_the_best_of_multiple_offers(episode):
    """A receiver must compare incoming offers by joint gain, not task-id alone."""

    result = MGM2Solver(
        MGM2Config(max_cycles=1, no_change_cycles=None)
    ).run(episode.instance, RunBudget(seed=0, max_decisions=10000))
    committed = {
        record.task_id
        for record in result.transcript
        if record.kind.value == "committed"
    }

    # With seed 0, task-1 receives offers from task-2 and task-3.  The latter has the
    # larger positive joint gain under the canonical objective and must be selected.
    assert {"task-1", "task-3"}.issubset(committed)
    assert "task-2" not in committed


def test_mgm2_offer_payload_excludes_offerers_without_local_improvement(episode):
    result = MGM2Solver(MGM2Config(max_cycles=1, no_change_cycles=None)).run(
        episode.instance, RunBudget(seed=0, max_decisions=10000)
    )
    offer_records = [
        record for record in result.transcript if str(record.detail.get("phase", "")).startswith("offer")
    ]
    assert offer_records
    assert all(record.detail.get("offerer_gain", 0.0) > 1e-12 for record in offer_records)
    assert any(record.detail.get("joint_gain", 0.0) > 0.0 for record in offer_records)


def test_mgm2_no_change_limit_is_not_convergence(episode):
    result = MGM2Solver(
        MGM2Config(offer_probability=0.0, max_cycles=30, no_change_cycles=1)
    ).run(episode.instance, RunBudget(seed=17, max_decisions=10000))

    assert result.termination is not TerminationReason.CONVERGED
    assert any(
        record.detail.get("unilateral_gain", 0.0) > 1e-12
        for record in result.transcript
        if record.detail.get("phase") == "gain"
    )


def test_alns_insertion_marginals_match_partial_objective_oracle(episode):
    state = ALNSState(
        instance=episode.instance,
        bundles=dict(episode.instance.initial_allocation.items()),
        ledger=EvaluationLedger(),
    )
    destroyed = random_removal(state, random.Random(4), fraction=0.4)
    partial = dict(destroyed.bundles)
    before = system_cost(
        Allocation(partial), episode.instance.graph, episode.instance.delays,
        episode.instance.game_config.gamma,
    )
    for target in destroyed.removed:
        for candidate in episode.instance.candidates[target]:
            trial = dict(partial)
            trial[target] = candidate
            expected = system_cost(
                Allocation(trial), episode.instance.graph, episode.instance.delays,
                episode.instance.game_config.gamma,
            )
            assert _insertion_marginal(destroyed, partial, target, candidate) == pytest.approx(expected - before)


def test_alns_regret_recomputes_after_each_insertion(episode):
    state = ALNSState(
        instance=episode.instance,
        bundles=dict(episode.instance.initial_allocation.items()),
        ledger=EvaluationLedger(),
    )
    destroyed = random_removal(state, random.Random(4), fraction=0.4)
    repaired = regret_2_insertion(destroyed, random.Random(0))
    # Independent sequential oracle: score each remaining candidate against the
    # current partial assignment on every insertion, not just once at destruction.
    current = dict(destroyed.bundles)
    remaining = list(destroyed.removed)
    while remaining:
        options = {}
        for agent in remaining:
            values = []
            for candidate in episode.instance.candidates[agent]:
                trial = dict(current)
                trial[agent] = candidate
                values.append((system_cost(Allocation(trial), episode.instance.graph, episode.instance.delays, episode.instance.game_config.gamma) - system_cost(Allocation(current), episode.instance.graph, episode.instance.delays, episode.instance.game_config.gamma), candidate))
            values.sort(key=lambda item: (item[0], item[1].sort_key))
            options[agent] = values
        chosen = min(
            remaining,
            key=lambda agent: (
                -(options[agent][1][0] - options[agent][0][0]) if len(options[agent]) > 1 else float("-inf"),
                options[agent][0][0], agent.value,
            ),
        )
        current[chosen] = options[chosen][0][1]
        remaining.remove(chosen)
    assert repaired.bundles == current


def test_alns_destroy_rounding_is_explicit_and_n1_safe(episode):
    state = ALNSState(episode.instance, dict(episode.instance.initial_allocation.items()), EvaluationLedger())
    assert removal_count(state, 0.01) == 1
    assert removal_count(state, 0.5) == 3  # ceil(2.5), not banker-rounding to 2
    assert removal_count(state, 1.0) == len(episode.instance.candidates)


def test_congestion_hotspot_is_current_removal_contribution(episode):
    state = ALNSState(episode.instance, dict(episode.instance.initial_allocation.items()), EvaluationLedger())
    allocation = state.to_allocation()
    from pact_artifact.game import occupancy

    loads = {resource.value: count for resource, count in occupancy(allocation).items()}
    agent = sorted(state.bundles)[0]
    bundle = state.bundles[agent]
    expected = 0.0
    for resource in bundle:
        n = loads[resource.value]
        expected += n * episode.instance.delays.delay(resource, n)
        if n > 1:
            expected -= (n - 1) * episode.instance.delays.delay(resource, n - 1)
    assert _removal_contribution(episode.instance, bundle, loads) == pytest.approx(expected)


def test_alns_budget_interruption_returns_coherent_best_state(episode):
    pytest.importorskip("alns")
    from pact_artifact.coordination.methods.alns import ALNSMethod

    result = ALNSMethod().run(episode.instance, RunBudget(seed=0, max_decisions=10))
    actual = system_cost(result.final_allocation, episode.instance.graph, episode.instance.delays, episode.instance.game_config.gamma)
    assert result.termination is TerminationReason.BUDGET_EXHAUSTED
    assert result.decisions == 10
    assert result.diagnostics["decision_unit"] == "completed_iterations"
    assert result.diagnostics["best_cost"] < result.diagnostics["initial_cost"]
    assert actual == pytest.approx(result.diagnostics["best_cost"])


def test_alns_one_task_and_one_candidate_repair(parameters):
    episode = adapt_legacy(make_manifest(task_count=1, workspaces=1, workers=1), parameters)
    state = ALNSState(episode.instance, dict(episode.instance.initial_allocation.items()), EvaluationLedger())
    destroyed = random_removal(state, random.Random(1), fraction=0.01)
    repaired = greedy_insertion(destroyed, random.Random(1))
    assert not repaired.removed
    assert set(repaired.bundles) == set(episode.instance.candidates)


def test_mgm2_tied_conflicting_groups_have_one_deterministic_winner():
    from pact_artifact.game import AgentId, Bundle

    a, b, c, d = (AgentId(value) for value in ("a", "b", "c", "d"))
    left = _Group(frozenset((a, b)), 1.0, "bilateral", ((a, Bundle()), (b, Bundle())))
    right = _Group(frozenset((c, d)), 1.0, "bilateral", ((c, Bundle()), (d, Bundle())))
    neighbors = {a: (c,), b: (c,), c: (a, b), d: ()}
    groups = [left, right]
    assert all(_SolverImpl._participant_permits(left, p, groups, neighbors) for p in left.participants)
    assert not all(_SolverImpl._participant_permits(right, p, groups, neighbors) for p in right.participants)


def test_mgm2_guard_rejection_does_not_count_commits(episode, monkeypatch):
    import pact_artifact.coordination.baselines.mgm2.solver as solver_module

    initial = episode.instance.initial_allocation

    def guarded_cost(instance, allocation, ledger=None):
        return 0.0 if allocation == initial else 1.0

    monkeypatch.setattr(solver_module, "evaluate", guarded_cost)
    result = MGM2Solver(MGM2Config(offer_probability=0.0, max_cycles=1, no_change_cycles=None)).run(
        episode.instance, RunBudget(seed=0, max_decisions=10)
    )
    assert result.final_allocation == initial
    assert result.diagnostics["committed_unilateral_moves"] == 0
    assert result.diagnostics["committed_bilateral_moves"] == 0


def test_mgm2_message_accounting_is_explicit_point_to_point(episode):
    result = MGM2Solver(MGM2Config(max_cycles=1, no_change_cycles=None)).run(
        episode.instance, RunBudget(seed=0, max_decisions=10000)
    )
    assert result.diagnostics["message_accounting"] == "point_to_point_logical_messages_v1"
    assert result.diagnostics["value_messages"] == 2 * result.diagnostics["graph_edges"]
    assert result.diagnostics["gain_messages"] == result.diagnostics["value_messages"]
    assert result.diagnostics["confirm_deconfirm_messages"] == 2 * result.diagnostics["accepted_pair_formations"]
    assert result.diagnostics["payload_accounting"] == "offer_value_pair_alternatives_v1"
    assert result.diagnostics["offer_payload_units"] >= result.diagnostics["offer_count"]


def test_extension_yaml_is_the_solver_configuration():
    root = __import__("pathlib").Path(__file__).parents[3]
    alns = ALNSConfig.from_yaml(root / "artifact" / "configs" / "methods" / "alns.yaml")
    mgm2 = MGM2Config.from_yaml(root / "artifact" / "configs" / "methods" / "mgm2.yaml")
    assert alns.cooling == pytest.approx(0.89817)
    assert mgm2.tie_tolerance == pytest.approx(1e-12)
    assert len(alns.config_hash) == 64
    assert len(mgm2.config_hash) == 64


def test_extension_trace_carries_config_hash_and_decision_unit(episode, tmp_path):
    pytest.importorskip("alns")
    from pact_artifact.coordination.methods.alns import ALNSMethod

    outcome = AllocationRunner(episode, run_id="alns-provenance").run(
        ALNSMethod(), tmp_path / "alns.jsonl"
    )
    terminal = [
        event for event in read_trace(outcome.trace_path)
        if event.event_type in {"method_converged", "method_terminated"}
    ][-1]
    assert terminal.metadata["method_config_hash"] == ALNSConfig().config_hash
    assert terminal.metadata["decision_unit"] == "completed_iterations"


def test_extension_trace_reconstructs_best_so_far_trajectory(episode, tmp_path):
    pytest.importorskip("alns")
    from pact_artifact.coordination.methods.alns import ALNSMethod

    outcome = AllocationRunner(episode, run_id="alns-trajectory").run(
        ALNSMethod(), tmp_path / "alns.jsonl"
    )
    checkpoints = [
        event
        for event in read_trace(outcome.trace_path)
        if event.event_type == "candidate_scored"
        and event.metadata.get("phase") == "best_so_far"
    ]
    assert checkpoints
    evaluation_indices = [event.metadata["evaluation_count"] for event in checkpoints]
    assert evaluation_indices == sorted(evaluation_indices)
    assert all("best_cost" in event.metadata for event in checkpoints)


def test_extension_output_root_rejects_frozen_results(tmp_path):
    from pact_artifact.coordination.extension import validate_extension_output_root

    repo_root = __import__("pathlib").Path(__file__).parents[3]
    with pytest.raises(ValueError, match="protected"):
        validate_extension_output_root(repo_root / "artifact" / "results" / "extensions", repo_root=repo_root)
    assert validate_extension_output_root(tmp_path / "extensions", repo_root=repo_root) == (tmp_path / "extensions").resolve()


def test_unavailable_extension_is_not_written_as_completed(episode, tmp_path):
    class MissingALNS:
        name = "alns"

        def run(self, instance, budget):
            return CoordinationResult(
                final_allocation=instance.initial_allocation,
                decisions=0,
                termination=TerminationReason.UNAVAILABLE,
                diagnostics={"unavailable_reason": "test missing backend"},
            )

    destination = tmp_path / "missing.jsonl"
    with pytest.raises(RuntimeError, match="required extension method"):
        AllocationRunner(episode, run_id="missing-alns").run(MissingALNS(), destination)
    assert not destination.exists()


def test_confirmatory_extension_requires_exact_ordered_method_tuple():
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_method_gate", root / "artifact" / "scripts" / "run_extension_baselines.py"
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    for names in (
        ("pact", "alns"),
        ("pact", "dgls"),
        ("pact", "alns", "dgls", "mgm2"),
        ("pact", "alns", "alns", "dgls"),
        ("dgls", "alns", "pact"),
    ):
        with pytest.raises(SystemExit):
            script._validate_method_selection(names, confirmatory=True)
    script._validate_method_selection(
        ("pact", "alns", "dgls"), confirmatory=True
    )


def test_exploratory_extension_fails_closed_against_release_contract(monkeypatch):
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_contract_gate",
        root / "artifact" / "scripts" / "run_extension_baselines.py",
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    registries = {"alns": "a" * 64, "dgls": "d" * 64}
    contract = build_established_baseline_extension_contract(
        manifest_count=243,
        gamma=protocol.primary_gamma,
        method_registry_sha256=registries,
    )
    lock = {
        "cell_plan": {
            "cell_plan_family": "established_baseline_exploratory",
            "provenance": {"extension_contract": contract},
        }
    }
    monkeypatch.setattr(
        script,
        "extension_method_registry_checksum",
        lambda _, *, bound_method_id, **__: registries[bound_method_id],
    )

    assert script._validate_locked_extension_contract(
        lock,
        protocol=protocol,
        names=("pact", "alns", "dgls"),
        config_hashes={"alns": "x", "dgls": "y"},
        manifest_count=243,
    ) == contract
    with pytest.raises(SystemExit, match="do not match"):
        script._validate_locked_extension_contract(
            lock,
            protocol=protocol,
            names=("pact", "alns"),
            config_hashes={"alns": "x", "dgls": "y"},
            manifest_count=243,
        )


def test_extension_release_metadata_uses_validated_release_family():
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_release_metadata",
        root / "artifact" / "scripts" / "run_extension_baselines.py",
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    release_binding = SimpleNamespace(
        release_path=root / "release.json",
        release=SimpleNamespace(
            payload={
                "release_id": "release-1",
                "cell_plan_family": "established_baseline_exploratory",
            },
            checksum="a" * 64,
        ),
    )
    execution_evidence = SimpleNamespace(
        plan_checksum="b" * 64,
        inference_class="exploratory_sensitivity",
        selection_identity_sha256="c" * 64,
        selection_lock_checksum="d" * 64,
    )

    metadata = script._release_metadata(release_binding, execution_evidence)

    assert metadata is not None
    assert metadata["cell_plan_family"] == "established_baseline_exploratory"
    assert metadata["inference_class"] == "exploratory_sensitivity"
    assert metadata["selection_identity_sha256"] == "c" * 64


def test_established_baseline_trace_and_runner_accept_selector_identity(episode):
    selection_environment = {
        "selection_identity_sha256": "8" * 64,
        "selection_lock_checksum": "9" * 64,
    }
    runner = AllocationRunner(
        episode,
        run_id="selection-bound-extension",
        environment_identity=selection_environment,
    )
    assert runner.environment_identity == selection_environment

    identity = RunIdentity(
        run_id="selection-bound-extension",
        episode_id="episode-1",
        method="pact",
        seed=1,
        manifest_checksum="0" * 64,
        parameters_checksum="1" * 64,
        seed_namespace="confirmatory-v6",
        seed_slot=0,
        activation_order_checksum="2" * 64,
        runtime_protocol_version="runtime-confirmatory-v5",
        protocol_checksum="3" * 64,
        repetition_index=0,
        construction_seed=1,
        construction_activation_order_checksum="4" * 64,
        trace_schema_version=TRACE_SCHEMA_VERSION,
        method_registry_checksum="5" * 64,
        cell_plan_id="established-baseline-exploratory-r1",
        cell_plan_family="established_baseline_exploratory",
        cell_plan_checksum="6" * 64,
        bundle_checksum="7" * 64,
        manifest_list_checksum="a" * 64,
        bundle_generation_revision="revision-1",
        execution_revision="b" * 40,
        repo_tree_checksum="c" * 64,
        analysis_revision="revision-1",
        execution_image="sha256:" + "d" * 64,
        package_lock_checksum="e" * 64,
        package_set_checksum="f" * 64,
        python_implementation="CPython",
        python_version="3.12.14",
        solver_identity_checksum="0" * 64,
        inference_class="exploratory_sensitivity",
        **selection_environment,
    )
    assert identity.selection_identity_sha256 == "8" * 64


@requires_posix_batch_lock
def test_extension_batch_writes_failed_metadata_on_mid_batch_error(tmp_path, monkeypatch):
    root = __import__("pathlib").Path(__file__).parents[3]
    script_path = root / "artifact" / "scripts" / "run_extension_baselines.py"
    spec = importlib.util.spec_from_file_location("extension_runner_under_test", script_path)
    assert spec is not None and spec.loader is not None
    extension_runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extension_runner)

    manifest_path = tmp_path / "episode.json"
    make_manifest(task_count=2, workspaces=2, workers=2).to_path(manifest_path)
    manifest_list = tmp_path / "manifests.txt"
    manifest_list.write_text(f"{manifest_path}\n", encoding="utf-8")
    output_root = tmp_path / "extension-run"

    def crash(*args, **kwargs):
        raise RuntimeError("synthetic mid-batch failure")

    original_run = extension_runner.AllocationRunner.run
    monkeypatch.setattr(extension_runner.AllocationRunner, "run", crash)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_extension_baselines.py",
            "--manifest-list",
            str(manifest_list),
            "--output-root",
            str(output_root),
            "--methods",
            "pact",
        ],
    )
    with pytest.raises(RuntimeError, match="synthetic mid-batch failure"):
        extension_runner.main()
    metadata = json.loads((output_root / "extension-metadata.json").read_text())
    assert metadata["status"] == "failed"
    assert metadata["error"]["type"] == "RuntimeError"
    monkeypatch.setattr(extension_runner.AllocationRunner, "run", original_run)
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--resume"])
    assert extension_runner.main() == 0
    resumed = json.loads((output_root / "extension-metadata.json").read_text())
    assert resumed["status"] == "completed"
    assert resumed["completed_cells"] == 1


@requires_posix_batch_lock
def test_extension_batch_resume_keeps_completed_trace_and_rejects_tampering(tmp_path, monkeypatch):
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_resume_under_test", root / "artifact" / "scripts" / "run_extension_baselines.py"
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    manifest_path = tmp_path / "episode.json"
    make_manifest(task_count=2, workspaces=2, workers=2).to_path(manifest_path)
    manifest_list = tmp_path / "manifests.txt"
    manifest_list.write_text(f"{manifest_path}\n", encoding="utf-8")
    output_root = tmp_path / "extension-run"
    argv = [
        "run_extension_baselines.py", "--manifest-list", str(manifest_list),
        "--output-root", str(output_root), "--methods", "pact",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert script.main() == 0
    metadata = json.loads((output_root / "extension-metadata.json").read_text())
    assert metadata["schema"] == "pact.established-baseline-extension/v4"
    assert metadata["completed_cells"] == metadata["expected_cells"] == 1
    journal = output_root / metadata["journal"]
    record = json.loads(journal.read_text())
    trace = output_root / record["trace"]
    original = trace.read_bytes()
    assert record["trace_sha256"] == script._sha256_file(trace)

    def should_not_run(*args, **kwargs):
        raise AssertionError("completed cell was rerun")

    monkeypatch.setattr(script.AllocationRunner, "run", should_not_run)
    monkeypatch.setattr(sys, "argv", [*argv, "--resume"])
    assert script.main() == 0
    assert trace.read_bytes() == original
    assert journal.read_text().count("\n") == 1

    # Simulate a crash after publishing the trace but before journaling it.
    journal.unlink()
    assert script.main() == 0
    assert journal.read_text().count("\n") == 1
    assert trace.read_bytes() == original

    trace.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        script.main()


@requires_posix_batch_lock
def test_extension_batch_uses_baked_revision_without_git(tmp_path, monkeypatch):
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_baked_under_test", root / "artifact" / "scripts" / "run_extension_baselines.py"
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setenv("PACT_BUILD_REVISION", "a" * 40)
    monkeypatch.setenv("PACT_BUILD_TREE_SHA256", "b" * 64)
    monkeypatch.setattr(
        "pact_artifact.coordination.source_identity.subprocess.run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("git unavailable")),
    )
    manifest_path = tmp_path / "episode.json"
    make_manifest(task_count=2, workspaces=2, workers=2).to_path(manifest_path)
    manifest_list = tmp_path / "manifests.txt"
    manifest_list.write_text(f"{manifest_path}\n", encoding="utf-8")
    output_root = tmp_path / "extension-run"
    monkeypatch.setattr(sys, "argv", [
        "run_extension_baselines.py", "--manifest-list", str(manifest_list),
        "--output-root", str(output_root), "--methods", "pact",
    ])
    assert script.main() == 0
    identity = json.loads((output_root / "extension-metadata.json").read_text())["run_identity"]
    assert identity["source_revision"] == "a" * 40
    assert identity["repo_tree_sha256"] == "b" * 64


@requires_posix_batch_lock
def test_extension_batch_rejects_a_concurrent_writer(tmp_path):
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_lock_under_test",
        root / "artifact" / "scripts" / "run_extension_baselines.py",
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    output_root = tmp_path / "extension-run"
    output_root.mkdir()
    with script._exclusive_batch_lock(output_root):
        with pytest.raises(SystemExit, match="active writer"):
            with script._exclusive_batch_lock(output_root):
                raise AssertionError("second writer acquired the batch lock")


def test_extension_batch_lock_fails_closed_without_posix_runtime(tmp_path):
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_non_posix_lock_under_test",
        root / "artifact" / "scripts" / "run_extension_baselines.py",
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    if script.fcntl is not None:
        pytest.skip("POSIX runtime exercises the real exclusive-lock tests")

    with pytest.raises(SystemExit, match="requires the pinned POSIX runtime"):
        with script._exclusive_batch_lock(tmp_path / "extension-run"):
            raise AssertionError("non-POSIX runtime acquired the batch lock")


@requires_posix_batch_lock
def test_extension_readiness_sample_resumes_into_the_same_batch(tmp_path, monkeypatch):
    root = __import__("pathlib").Path(__file__).parents[3]
    spec = importlib.util.spec_from_file_location(
        "extension_runner_sample_under_test",
        root / "artifact" / "scripts" / "run_extension_baselines.py",
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    manifest_paths = []
    for index in range(2):
        manifest_path = tmp_path / f"episode-{index}.json"
        manifest = replace(
            make_manifest(task_count=2, workspaces=2, workers=2),
            episode_id=f"sample-{index}",
        )
        manifest.to_path(manifest_path)
        manifest_paths.append(manifest_path)
    manifest_list = tmp_path / "manifests.txt"
    manifest_list.write_text(
        "".join(f"{path}\n" for path in manifest_paths), encoding="utf-8"
    )
    output_root = tmp_path / "extension-run"
    argv = [
        "run_extension_baselines.py",
        "--manifest-list", str(manifest_list),
        "--output-root", str(output_root),
        "--methods", "pact",
        "--stop-after-cells", "1",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert script.main() == 0
    sampled = json.loads((output_root / "extension-metadata.json").read_text())
    assert sampled["status"] == "readiness_sample_completed"
    assert sampled["completed_cells"] == 1
    assert sampled["expected_cells"] == 2
    readiness_path = output_root / "extension-readiness-sample.json"
    readiness = json.loads(readiness_path.read_text())
    assert readiness["completed_cells"] == 1
    assert readiness["journal_sha256"] == script._sha256_file(
        output_root / sampled["journal"]
    )

    original_run = script.AllocationRunner.run

    def should_not_run(*args, **kwargs):
        raise AssertionError("bounded sample validation executed another cell")

    monkeypatch.setattr(script.AllocationRunner, "run", should_not_run)
    monkeypatch.setattr(sys, "argv", [*argv, "--resume"])
    assert script.main() == 0
    assert (output_root / sampled["journal"]).read_text().count("\n") == 1

    monkeypatch.setattr(script.AllocationRunner, "run", original_run)
    monkeypatch.setattr(
        sys,
        "argv",
        [item for item in argv[:-2]] + ["--resume"],
    )
    assert script.main() == 0
    completed = json.loads((output_root / "extension-metadata.json").read_text())
    assert completed["status"] == "completed"
    assert completed["completed_cells"] == completed["expected_cells"] == 2
    journal = output_root / completed["journal"]
    assert journal.read_text().count("\n") == 2
    assert json.loads(readiness_path.read_text())["completed_cells"] == 1
