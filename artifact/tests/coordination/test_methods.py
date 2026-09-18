"""Every confirmatory method, against one shared instance.

The contract tests live here rather than per method, because what matters is that six
implementations behave identically at the boundary: same instance in, valid transcript
out, no metric computed by the method, no file touched.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pact_artifact.coordination import (
    ABLATIONS,
    METHODS,
    AllocationRunner,
    CentralGreedy,
    ConflictAwareGreedy,
    FixedOrderGreedy,
    IlpMethod,
    IndependentChoice,
    PactMethod,
    PactConflictOnly,
    PactCongestionOnly,
    PactLogLinear,
    PactNoPrices,
    RunBudget,
    adapt_legacy as adapt,
    evaluate_trace,
    load_parameters,
    run_coordination,
)
from pact_artifact.coordination.methods.ilp import (
    SolverReport,
    SolverUnavailable,
    enumerate_optimum,
)
from pact_artifact.coordination.methods.greedy_common import congestion_of, conflict_of
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH
from pact_artifact.coordination.trace import read_trace
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from pact_artifact.coordination.workload.demand import action_id_for_resources
from pact_artifact.coordination.methods.pact import _TranscriptSink
from pact_artifact.game import (
    ActivationEvent,
    AgentId,
    Bundle,
    CasAbort,
    CommitMode,
    ResourceId,
    system_cost,
)

ALL_METHODS = [
    IndependentChoice,
    FixedOrderGreedy,
    ConflictAwareGreedy,
    CentralGreedy,
    IlpMethod,
    PactMethod,
]


@pytest.fixture
def parameters():
    return load_parameters(DEFAULT_PARAMETERS_PATH)


def make_manifest(task_count: int = 3, workspaces: int = 2, workers: int = 2):
    demands = [
        TaskDemand(
            task_id=f"task-{index}",
            granularity="file",
            repo_resources=(f"pkg/mod_{index}.py", "pkg/shared.py"),
            required_tests=(f"tests/test_{index}.py::case",),
        )
        for index in range(task_count)
    ]
    return build_manifest(
        episode_id=f"ep-{task_count}",
        repository="example/repo",
        revision="0" * 40,
        demands=demands,
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(
                workspace_replicas=workspaces, validation_workers=workers
            ),
        ),
        interaction=AbstractInteraction(
            edges={
                ("pkg/mod_0.py", "pkg/mod_1.py"): 0.5,
                ("pkg/mod_1.py", "pkg/mod_2.py"): 0.25,
            },
            collision={"pkg/shared.py": 2.0},
            default_collision=1.0,
        ),
        interaction_provenance="test",
        seed=17,
        notes={"evidence_class": "builder_smoke"},
    )


@pytest.fixture
def episode(parameters):
    return adapt(make_manifest(), parameters)


def cost_of(instance, allocation) -> float:
    return system_cost(
        allocation, instance.graph, instance.delays, instance.game_config.gamma
    )


class TestEveryMethodHonoursTheContract:
    def test_comparator_code_is_not_kept_in_legacy_compatibility_modules(self):
        methods_dir = Path(__file__).parents[2] / "pact_artifact" / "coordination" / "methods"
        coordination_dir = methods_dir.parent
        assert not (methods_dir / "greedy.py").exists()
        assert not (coordination_dir / "pact.py").exists()

    def test_registry_uses_one_owned_module_per_comparator(self):
        expected_modules = {
            "independent_choice": "pact_artifact.coordination.methods.independent_choice",
            "fixed_order_greedy": "pact_artifact.coordination.methods.fixed_order_greedy",
            "conflict_aware_greedy": "pact_artifact.coordination.methods.conflict_aware_greedy",
            "central_greedy": "pact_artifact.coordination.methods.central_greedy",
            "ilp": "pact_artifact.coordination.methods.ilp",
            "pact": "pact_artifact.coordination.methods.pact",
        }
        assert {
            method_id: METHODS[method_id].__module__
            for method_id in expected_modules
        } == expected_modules

    @pytest.mark.parametrize("factory", ALL_METHODS, ids=lambda f: f().name)
    def test_result_passes_contract_validation(self, episode, factory):
        instance = episode.instance
        budget = RunBudget(seed=17, max_decisions=256)
        result = run_coordination(factory(), instance, budget)
        assert set(result.final_allocation.agents) == set(instance.candidates)

    @pytest.mark.parametrize("factory", ALL_METHODS, ids=lambda f: f().name)
    def test_run_produces_a_readable_trace_and_row(self, tmp_path, episode, factory):
        method = factory()
        outcome = AllocationRunner(episode, run_id=f"run-{method.name}").run(
            method, tmp_path / f"{method.name}.jsonl"
        )
        events = list(read_trace(outcome.trace_path))
        assert events[0].event_type == "episode_started"
        assert events[-1].event_type == "episode_finished"
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.method == method.name
        assert row.cost_reference_discrepancy == pytest.approx(0.0, abs=1e-9)

    @pytest.mark.parametrize("factory", ALL_METHODS, ids=lambda f: f().name)
    def test_method_is_registered(self, factory):
        method = factory()
        assert METHODS[method.name] is factory

    @pytest.mark.parametrize("factory", ALL_METHODS, ids=lambda f: f().name)
    def test_running_twice_gives_the_same_allocation(self, episode, factory):
        budget = RunBudget(seed=17, max_decisions=256)
        first = run_coordination(factory(), episode.instance, budget)
        second = run_coordination(factory(), episode.instance, budget)
        assert [
            first.final_allocation.bundle_of(agent)
            for agent in first.final_allocation.agents
        ] == [
            second.final_allocation.bundle_of(agent)
            for agent in second.final_allocation.agents
        ]


class TestFrozenMethodSemantics:
    def test_independent_choice_ties_are_reproducible_and_task_local(self, episode):
        instance = episode.instance
        budget = RunBudget(seed=17, max_decisions=256)
        first = IndependentChoice().run(instance, budget).final_allocation
        second = IndependentChoice().run(instance, budget).final_allocation
        assert [first.bundle_of(agent) for agent in first.agents] == [
            second.bundle_of(agent) for agent in second.agents
        ]
        # Every candidate in this fixture has the same private cost.  A shared
        # lexicographic tie would put all tasks on one placement; independent local
        # draws must not recreate that artificial coordination for the frozen seed.
        actions = {
            action_id_for_resources(
                resource.value for resource in first.bundle_of(agent)
            )
            for agent in first.agents
        }
        assert len(actions) > 1

    @pytest.mark.parametrize("factory", [FixedOrderGreedy, ConflictAwareGreedy, PactMethod])
    def test_manifest_activation_order_is_respected(self, parameters, factory):
        manifest = make_manifest()
        reversed_order = tuple(reversed(manifest.activation_order))
        episode = adapt(replace(manifest, activation_order=reversed_order), parameters)
        result = run_coordination(
            factory(), episode.instance, RunBudget(seed=17, max_decisions=256)
        )
        activations = [
            record.task_id
            for record in result.transcript
            if record.kind.value == "activation"
        ]
        assert activations[: len(reversed_order)] == list(reversed_order)

    def test_congestion_helper_is_the_increment_of_n_times_delay(self, episode):
        instance = episode.instance
        agent = instance.activation_order[0]
        bundle = instance.candidates[agent].bundles[0]
        loads = {resource.value: 1 for resource in bundle}
        expected = sum(
            2 * instance.delays.delay(resource, 2)
            - instance.delays.delay(resource, 1)
            for resource in bundle
        )
        assert congestion_of(instance, bundle, loads) == pytest.approx(expected)

    def test_conflict_aware_step_uses_the_two_gamma_system_convention(self, episode):
        instance = episode.instance
        left, right = instance.activation_order[:2]
        placed = [instance.candidates[left].bundles[0]]
        candidate = instance.candidates[right].bundles[0]
        loads = {
            resource.value: 1
            for resource in instance.candidates[left].bundles[0]
        }
        congestion = congestion_of(instance, candidate, loads)
        conflict = conflict_of(instance, candidate, placed)
        scored = ConflictAwareGreedy().step_cost(
            instance, candidate, loads, placed
        )
        assert scored == pytest.approx(
            congestion + 2.0 * instance.game_config.gamma * conflict
        )

    def test_central_order_uses_task_pair_weights_not_resource_degree(self, episode):
        instance = episode.instance
        first, second, third = instance.activation_order
        tailored = replace(
            instance,
            task_interactions={
                (first, second): 1.0,
                (first, third): 1.0,
                (second, third): 10.0,
            },
        )
        order = CentralGreedy().order(tailored)
        assert order[:2] == tuple(sorted((second, third)))
        assert order[-1] == first


class TestGreedyFamily:
    def test_conflict_awareness_is_the_only_difference(self, episode):
        assert FixedOrderGreedy.prices_conflict is False
        assert ConflictAwareGreedy.prices_conflict is True
        assert ConflictAwareGreedy.step_cost is FixedOrderGreedy.step_cost

    def test_fixed_order_visits_the_manifest_order(self, episode):
        order = FixedOrderGreedy().order(episode.instance)
        assert order == episode.instance.initial_allocation.agents

    def test_central_greedy_reorders_by_interaction_weight(self, episode):
        order = CentralGreedy().order(episode.instance)
        assert set(order) == set(episode.instance.initial_allocation.agents)
        # task-1 carries both interaction edges, so it is the most constrained and is
        # placed first; a central allocator's only advantage is choosing that.
        assert order[0].value == "task-1"

    def test_conflict_aware_greedy_beats_independent_choice_on_exposure(
        self, tmp_path, episode
    ):
        rows = {}
        for factory in (IndependentChoice, ConflictAwareGreedy):
            method = factory()
            outcome = AllocationRunner(episode, run_id=f"cmp-{method.name}").run(
                method, tmp_path / f"{method.name}.jsonl"
            )
            rows[method.name] = evaluate_trace(outcome.trace_path, episode)
        assert (
            rows["conflict_aware_greedy"].normalized_realized_exposure
            < rows["independent_choice"].normalized_realized_exposure
        )

    def test_greedy_transcripts_score_every_candidate_they_considered(
        self, tmp_path, episode
    ):
        method = FixedOrderGreedy()
        outcome = AllocationRunner(episode, run_id="greedy-transcript").run(
            method, tmp_path / "events.jsonl"
        )
        scored = [
            event
            for event in read_trace(outcome.trace_path)
            if event.event_type == "candidate_scored"
        ]
        tasks = len(episode.manifest.tasks)
        candidates = len(episode.instance.candidates[episode.instance.initial_allocation.agents[0]])
        assert len(scored) == tasks * candidates
        assert all("candidate_cost" in event.metadata for event in scored)

    def test_greedy_placement_order_is_numeric_not_lexicographic(self, parameters):
        episode = adapt(
            make_manifest(task_count=1, workspaces=2, workers=16), parameters
        )
        result = run_coordination(
            FixedOrderGreedy(),
            episode.instance,
            RunBudget(seed=17, max_decisions=256),
        )
        scored_actions = [
            record.action_id
            for record in result.transcript
            if record.kind.value == "candidate_scored"
        ]
        assert scored_actions[:12] == [f"w0/v{worker}" for worker in range(12)]

    def test_budget_exhaustion_still_returns_a_complete_allocation(self, episode):
        result = run_coordination(
            FixedOrderGreedy(), episode.instance, RunBudget(seed=1, max_decisions=1)
        )
        assert result.termination.value == "budget_exhausted"
        assert set(result.final_allocation.agents) == set(episode.instance.candidates)


class TestIlp:
    def test_enumeration_finds_the_true_optimum(self, episode):
        instance = episode.instance
        found = enumerate_optimum(instance)
        assert found is not None
        allocation, cost = found
        assert cost == pytest.approx(cost_of(instance, allocation))
        # Nothing any other method produced may beat it.
        for factory in (IndependentChoice, FixedOrderGreedy, CentralGreedy, PactMethod):
            other = run_coordination(
                factory(), instance, RunBudget(seed=17, max_decisions=256)
            )
            assert cost <= cost_of(instance, other.final_allocation) + 1e-9

    def test_optimum_is_reported_as_exact_with_a_zero_gap(self, tmp_path, episode):
        outcome = AllocationRunner(episode, run_id="ilp-exact").run(
            IlpMethod(), tmp_path / "events.jsonl"
        )
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.solver_status == "optimal"
        assert row.solver_is_exact is True
        assert row.solver_gap == pytest.approx(0.0)
        assert row.modeled_social_cost == pytest.approx(row.solver_objective)

    def test_an_instance_too_large_to_enumerate_reports_unavailable(
        self, tmp_path, parameters
    ):
        episode = adapt(make_manifest(task_count=3), parameters)
        method = IlpMethod(enumeration_limit=1)
        outcome = AllocationRunner(episode, run_id="ilp-unavailable").run(
            method, tmp_path / "events.jsonl"
        )
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.solver_status == "unavailable"
        assert row.termination == "unavailable"
        # The row still carries a cost, because the trace carries an allocation; what
        # it must not carry is an objective claim.
        assert row.solver_objective == ""
        assert row.solver_is_exact is False

    def test_disabling_the_fallback_fails_loudly(self, parameters):
        episode = adapt(make_manifest(task_count=3), parameters)
        method = IlpMethod(enumeration_limit=1, allow_enumeration_fallback=False)
        with pytest.raises(SolverUnavailable, match="solver"):
            run_coordination(method, episode.instance, RunBudget(seed=1, max_decisions=8))

    def test_a_solver_report_cannot_claim_optimality_without_an_objective(self):
        with pytest.raises(ValueError, match="must carry its objective"):
            SolverReport(
                status="optimal",
                objective=None,
                best_bound=None,
                runtime_seconds=0.1,
                backend="cbc",
            )

    def test_an_unknown_status_is_refused(self):
        with pytest.raises(ValueError, match="not a recognized solver status"):
            SolverReport(
                status="probably_fine",
                objective=1.0,
                best_bound=1.0,
                runtime_seconds=0.1,
                backend="cbc",
            )

    def test_a_timeout_reports_no_gap_without_a_bound(self):
        report = SolverReport(
            status="timed_out",
            objective=12.5,
            best_bound=None,
            runtime_seconds=300.0,
            backend="cbc",
        )
        assert report.gap is None
        assert "solver_gap" not in report.diagnostics()
        assert report.diagnostics()["solver_is_exact"] is False


class TestPactTranscript:
    def test_pact_emits_a_trajectory(self, tmp_path, episode):
        outcome = AllocationRunner(episode, run_id="pact-trajectory").run(
            PactMethod(), tmp_path / "events.jsonl"
        )
        assert outcome.transcript_length > 0
        kinds = [event.event_type for event in read_trace(outcome.trace_path)]
        assert "activation_started" in kinds
        assert kinds.count("candidate_scored") == kinds.count("activation_started")
        assert kinds.count("placement_committed") > len(episode.manifest.tasks), (
            "PACT commits along the way and again at the settled allocation"
        )

    def test_activation_records_carry_the_cas_state(self, tmp_path, episode):
        outcome = AllocationRunner(episode, run_id="pact-cas").run(
            PactMethod(), tmp_path / "events.jsonl"
        )
        activations = [
            event
            for event in read_trace(outcome.trace_path)
            if event.event_type == "activation_started"
        ]
        assert activations
        assert all("cas_failures" in event.metadata for event in activations)

    def test_every_cas_abort_is_a_structured_rejection_before_ticket_fallback(self):
        current = Bundle([ResourceId("repo:path@w0")])
        selected = Bundle([ResourceId("repo:path@w1")])
        sink = _TranscriptSink()
        sink.record(
            ActivationEvent(
                activation=1,
                agent=AgentId("task-0"),
                temperature=0.0,
                epsilon=0.0,
                scored_current_bundle=current,
                committed_from_bundle=current,
                selected_bundle=selected,
                commit_mode=CommitMode.TICKET,
                cas_failures=2,
                cas_aborts=(
                    CasAbort(1, selected, 3.0),
                    CasAbort(2, selected, 3.0),
                ),
                scored_current_cost=4.0,
                scored_selected_cost=3.0,
                potential_delta=None,
                system_cost_delta=None,
            )
        )

        rejected = [
            record
            for record in sink.records
            if record.kind.value == "rejected"
        ]
        committed = [
            record
            for record in sink.records
            if record.kind.value == "committed"
        ]
        assert [record.detail["cas_attempt"] for record in rejected] == [1, 2]
        assert {
            record.failure_code for record in rejected
        } == {"cas_version_conflict"}
        assert len(committed) == 1
        assert committed[0].detail["commit_mode"] == "ticket"

    def test_settled_commits_match_the_final_allocation(self, tmp_path, episode):
        outcome = AllocationRunner(episode, run_id="pact-settled").run(
            PactMethod(), tmp_path / "events.jsonl"
        )
        finals = {
            event.task_id: set(event.resources)
            for event in read_trace(outcome.trace_path)
            if event.event_type == "placement_committed" and event.metadata["final"]
        }
        assert len(finals) == len(episode.manifest.tasks)
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.cost_reference_discrepancy == pytest.approx(0.0, abs=1e-9)

    def test_pact_reaches_the_enumerated_optimum_on_this_instance(self, episode):
        instance = episode.instance
        found = enumerate_optimum(instance)
        assert found is not None
        result = run_coordination(
            PactMethod(), instance, RunBudget(seed=17, max_decisions=256)
        )
        # Not a general claim -- price of stability is about the best equilibrium, and
        # this asserts only that the mechanism lands on it for this small instance.
        assert cost_of(instance, result.final_allocation) == pytest.approx(
            found[1], rel=1e-9
        )


class TestPactAblations:
    @pytest.mark.parametrize(
        "factory",
        [PactNoPrices, PactCongestionOnly, PactConflictOnly, PactLogLinear],
    )
    def test_ablation_is_registered_and_runs_through_the_common_boundary(
        self, tmp_path, episode, factory
    ):
        method = factory()
        assert ABLATIONS[method.name] is factory
        outcome = AllocationRunner(episode, run_id=method.name).run(
            method, tmp_path / f"{method.name}.jsonl"
        )
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.method == method.name
        assert row.cost_reference_discrepancy == pytest.approx(0.0)

    def test_all_five_predeclared_rq3_variants_are_named(self):
        assert set(ABLATIONS) | {"pact"} == {
            "pact_no_prices",
            "pact_congestion_only",
            "pact_conflict_only",
            "pact",
            "pact_log_linear",
        }

    def test_ablation_flags_match_their_names(self):
        no_prices = PactNoPrices()._config._run_config(1)
        congestion = PactCongestionOnly()._config._run_config(1)
        conflict = PactConflictOnly()._config._run_config(1)
        log_linear = PactLogLinear()._config._run_config(1)
        assert not no_prices.congestion_price_enabled
        assert not no_prices.conflict_price_enabled
        assert congestion.congestion_price_enabled
        assert not congestion.conflict_price_enabled
        assert not conflict.congestion_price_enabled
        assert conflict.conflict_price_enabled
        assert log_linear.congestion_price_enabled
        assert log_linear.conflict_price_enabled
        assert log_linear.temperature == pytest.approx(PactLogLinear.TEMPERATURE)
