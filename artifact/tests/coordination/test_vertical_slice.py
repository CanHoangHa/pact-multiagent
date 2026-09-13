from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from pact_artifact.coordination import (
    EPISODE_COLUMNS,
    METHODS,
    AllocationRunner,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    IndependentChoice,
    RunBudget,
    TerminationReason,
    TraceAlreadyExists,
    adapt,
    evaluate_trace,
    load_parameters,
    rows_to_csv,
    run_coordination,
    validate_transcript,
)
from pact_artifact.game import Allocation
from pact_artifact.coordination.evaluator import TraceInconsistency
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH
from pact_artifact.coordination.trace import counting_clock, read_trace
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def parameters():
    return load_parameters(DEFAULT_PARAMETERS_PATH)


@pytest.fixture
def manifest():
    demands = [
        TaskDemand(
            task_id=f"task-{index}",
            granularity="file",
            repo_resources=(f"pkg/mod_{index}.py", "pkg/shared.py"),
            required_tests=(f"tests/test_{index}.py::case",),
        )
        for index in range(3)
    ]
    generation = CandidateGeneration(
        generator="uniform_workspace_worker_product",
        generator_version=1,
        topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
    )
    return build_manifest(
        episode_id="ep-slice",
        repository="example/repo",
        revision="0" * 40,
        demands=demands,
        generation=generation,
        interaction=AbstractInteraction(
            edges={("pkg/mod_0.py", "pkg/mod_1.py"): 0.5},
            collision={"pkg/shared.py": 2.0},
            default_collision=1.0,
        ),
        interaction_provenance="test",
        seed=17,
        notes={"evidence_class": "builder_smoke"},
    )


class TestParameters:
    def test_frozen_file_loads_with_a_checksum(self, parameters):
        assert len(parameters.checksum) == 64
        assert parameters.gamma == 1.0
        assert parameters.gamma in parameters.gamma_sweep

    def test_delay_class_comes_from_the_resource_identifier(self, parameters):
        from pact_artifact.game import ResourceId

        provider = parameters.delay_provider()
        assert provider.classify(ResourceId("repo:a.py@w0")) == "repository_resource"
        assert provider.classify(ResourceId("validation_worker[1]")) == "validation_worker"
        with pytest.raises(ValueError, match="not a canonical resource identifier"):
            provider.classify(ResourceId("a.py"))

    def test_unregistered_gamma_is_refused(self):
        with pytest.raises(ValueError, match="not a pre-registered sweep point"):
            load_parameters(DEFAULT_PARAMETERS_PATH, gamma=0.7)

    def test_registered_sweep_point_is_accepted(self):
        assert load_parameters(DEFAULT_PARAMETERS_PATH, gamma=4.0).gamma == 4.0


class TestAdapter:
    def test_every_task_gets_its_frozen_candidate_set(self, manifest, parameters):
        episode = adapt(manifest, parameters)
        instance = episode.instance
        assert len(instance.candidates) == 3
        assert all(len(candidate) == 4 for candidate in instance.candidates.values())

    def test_interaction_lift_is_workspace_local(self, manifest, parameters):
        from pact_artifact.game import ResourceId

        graph = adapt(manifest, parameters).instance.graph
        same = graph.weight(ResourceId("repo:pkg/mod_0.py@w0"), ResourceId("repo:pkg/mod_1.py@w0"))
        across = graph.weight(ResourceId("repo:pkg/mod_0.py@w0"), ResourceId("repo:pkg/mod_1.py@w1"))
        assert same == pytest.approx(0.5)
        assert across == 0.0

    def test_validation_workers_do_not_interact_through_h(self, manifest, parameters):
        from pact_artifact.game import ResourceId

        graph = adapt(manifest, parameters).instance.graph
        assert graph.collision_weight(ResourceId("validation_worker[0]")) == 0.0
        assert graph.neighbors(ResourceId("validation_worker[0]")) == ()

    def test_every_method_starts_from_the_same_allocation(self, manifest, parameters):
        first = adapt(manifest, parameters).instance.initial_allocation
        second = adapt(manifest, parameters).instance.initial_allocation
        assert [first.bundle_of(a) for a in first.agents] == [
            second.bundle_of(a) for a in second.agents
        ]


class TestRunnerAndEvaluator:
    def run(self, tmp_path, manifest, parameters, name="events.jsonl"):
        episode = adapt(manifest, parameters)
        runner = AllocationRunner(episode, run_id="run-test")
        outcome = runner.run(IndependentChoice(), tmp_path / name)
        return episode, outcome

    def test_trace_carries_both_input_checksums(self, tmp_path, manifest, parameters):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        events = list(read_trace(outcome.trace_path))
        assert {event.manifest_checksum for event in events} == {manifest.checksum()}
        assert {event.parameters_checksum for event in events} == {parameters.checksum}

    def test_trace_commits_every_task_exactly_once(self, tmp_path, manifest, parameters):
        _, outcome = self.run(tmp_path, manifest, parameters)
        commits = [
            event
            for event in read_trace(outcome.trace_path)
            if event.event_type == "placement_committed"
        ]
        assert sorted(event.task_id for event in commits) == [
            "task-0",
            "task-1",
            "task-2",
        ]

    def test_run_is_byte_identical_across_repeats(self, tmp_path, manifest, parameters):
        self.run(tmp_path, manifest, parameters, "a.jsonl")
        self.run(tmp_path, manifest, parameters, "b.jsonl")
        assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()

    def test_evaluator_recomputes_cost_and_agrees_with_the_runner(
        self, tmp_path, manifest, parameters
    ):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.cost_reference_discrepancy == pytest.approx(0.0, abs=1e-9)
        assert row.modeled_social_cost == pytest.approx(
            row.congestion_cost + row.conflict_cost
        )

    def test_evaluator_reports_normalized_realized_exposure(
        self, tmp_path, manifest, parameters
    ):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        row = evaluate_trace(outcome.trace_path, episode)
        # IndependentChoice ignores externalities and puts every task in the cheapest
        # workspace, so it realizes the maximum exposure: the comparator floor.
        assert row.normalized_realized_exposure == pytest.approx(1.0)
        assert row.max_exposure > 0
        # The frozen pairwise diagnostic cannot distinguish that from a perfect
        # allocation, which is why it is carried as a diagnostic and not an outcome.
        assert row.routable_conflict_share_diagnostic == pytest.approx(1.0)

    def test_evaluator_carries_the_evidence_class(self, tmp_path, manifest, parameters):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        assert evaluate_trace(outcome.trace_path, episode).evidence_class == "builder_smoke"

    def test_evaluator_rejects_a_trace_from_other_parameters(
        self, tmp_path, manifest, parameters
    ):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        other = adapt(manifest, load_parameters(DEFAULT_PARAMETERS_PATH, gamma=4.0))
        with pytest.raises(TraceInconsistency, match="parameters checksum"):
            evaluate_trace(outcome.trace_path, other)

    def test_evaluator_rejects_a_bundle_outside_the_candidate_set(
        self, tmp_path, manifest, parameters
    ):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        lines = outcome.trace_path.read_text(encoding="utf-8").splitlines()
        patched = []
        for line in lines:
            payload = json.loads(line)
            if payload["event_type"] == "placement_committed":
                payload["resources"] = ["repo:pkg/unknown.py@w0", "validation_worker[0]"]
            patched.append(json.dumps(payload, sort_keys=True, separators=(",", ":")))
        forged = tmp_path / "forged.jsonl"
        forged.write_text("\n".join(patched) + "\n", encoding="utf-8")
        with pytest.raises(TraceInconsistency, match="outside its frozen candidate set"):
            evaluate_trace(forged, episode)

    def test_evaluator_rejects_a_trace_missing_a_task(
        self, tmp_path, manifest, parameters
    ):
        episode, outcome = self.run(tmp_path, manifest, parameters)
        lines = [
            line
            for line in outcome.trace_path.read_text(encoding="utf-8").splitlines()
            if '"task-2"' not in line
        ]
        trimmed = tmp_path / "trimmed.jsonl"
        trimmed.write_text(
            "\n".join(
                json.dumps(
                    {**json.loads(line), "sequence": index},
                    sort_keys=True,
                    separators=(",", ":"),
                )
                for index, line in enumerate(lines)
            )
            + "\n",
            encoding="utf-8",
        )
        with pytest.raises(TraceInconsistency, match="but the manifest declares"):
            evaluate_trace(trimmed, episode)


class TestEpisodeCsv:
    def test_csv_uses_the_frozen_column_order(self, tmp_path, manifest, parameters):
        episode = adapt(manifest, parameters)
        runner = AllocationRunner(episode, run_id="run-csv")
        outcome = runner.run(IndependentChoice(), tmp_path / "events.jsonl")
        row = evaluate_trace(outcome.trace_path, episode)
        path = rows_to_csv([row.as_dict()], tmp_path / "episode.csv")
        header = path.read_text(encoding="utf-8").splitlines()[0]
        assert header.split(",") == list(EPISODE_COLUMNS)


class TestMethodRegistry:
    def test_registry_exposes_only_wired_methods(self):
        assert set(METHODS) == {"independent_choice"}
        assert METHODS["independent_choice"]().name == "independent_choice"


class TestRawEvidenceIsAppendOnly:
    def test_runner_refuses_to_overwrite_an_existing_trace(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        runner = AllocationRunner(episode, run_id="run-once")
        runner.run(IndependentChoice(), tmp_path / "events.jsonl")
        with pytest.raises(TraceAlreadyExists, match="append-only"):
            runner.run(IndependentChoice(), tmp_path / "events.jsonl")

    def test_cli_does_not_delete_evidence_to_get_past_that(self):
        source = (REPO_ROOT / "artifact" / "scripts" / "run_slice.py").read_text(
            encoding="utf-8"
        )
        assert "unlink()" not in source, (
            "the CLI must not delete a raw trace to rerun; a repeat takes a new run id"
        )


class TestClockInjection:
    def test_custom_clock_factory_is_used(self, tmp_path, manifest, parameters):
        def stepping_clock():
            state = {"t": 100.0}

            def tick() -> float:
                value = state["t"]
                state["t"] += 0.5
                return value

            return tick

        episode = adapt(manifest, parameters)
        runner = AllocationRunner(
            episode, run_id="run-clock", clock_factory=stepping_clock
        )
        outcome = runner.run(IndependentChoice(), tmp_path / "events.jsonl")
        stamps = [event.timestamp for event in read_trace(outcome.trace_path)]
        assert stamps[0] == 100.0
        assert stamps == sorted(stamps)
        assert stamps[1] - stamps[0] == pytest.approx(0.5)

    def test_each_run_gets_a_fresh_clock(self, tmp_path, manifest, parameters):
        episode = adapt(manifest, parameters)
        runner = AllocationRunner(
            episode, run_id="run-fresh", clock_factory=counting_clock
        )
        first = runner.run(IndependentChoice(), tmp_path / "a.jsonl")
        second = runner.run(IndependentChoice(), tmp_path / "b.jsonl")
        assert [event.timestamp for event in read_trace(first.trace_path)] == [
            event.timestamp for event in read_trace(second.trace_path)
        ]

    def test_passing_a_clock_instead_of_a_factory_fails_loudly(
        self, tmp_path, manifest, parameters
    ):
        # A clock is itself callable, so this cannot be rejected by callability alone;
        # it fails at the first emit instead of stamping float-shaped nonsense.
        episode = adapt(manifest, parameters)
        runner = AllocationRunner(
            episode, run_id="run-bad-clock", clock_factory=counting_clock()
        )
        with pytest.raises(TypeError):
            runner.run(IndependentChoice(), tmp_path / "events.jsonl")


def recording_method(instance, records_out):
    """A method with a trajectory: activate, reject a candidate, then commit."""

    chosen = {}
    records = []
    index = 0
    for agent in instance.initial_allocation.agents:
        records.append(
            DecisionRecord(index=index, kind=DecisionKind.ACTIVATION, task_id=agent.value)
        )
        index += 1
        candidates = list(instance.candidates[agent])
        worst, best = candidates[-1], candidates[0]
        records.append(
            DecisionRecord(
                index=index,
                kind=DecisionKind.REJECTED,
                task_id=agent.value,
                action_id="w1/v1",
                resources=tuple(resource.value for resource in worst),
                failure_code="cas_version_conflict",
                detail={"cas_failures": 1},
            )
        )
        index += 1
        records.append(
            DecisionRecord(
                index=index,
                kind=DecisionKind.COMMITTED,
                task_id=agent.value,
                action_id="w0/v0",
                resources=tuple(resource.value for resource in best),
                cost=1.25,
                detail={"commit_mode": "cas"},
            )
        )
        index += 1
        chosen[agent] = best

    records_out.extend(records)

    class Recorded:
        name = "recorded"

        def run(self, instance, budget):
            return CoordinationResult(
                final_allocation=Allocation(chosen),
                decisions=len(chosen),
                termination=TerminationReason.CONVERGED,
                transcript=tuple(records),
            )

    return Recorded()


class TestTranscript:
    def test_trajectory_reaches_the_trace_and_settled_commits_are_marked(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        method = recording_method(episode.instance, [])
        outcome = AllocationRunner(episode, run_id="run-trans").run(
            method, tmp_path / "events.jsonl"
        )
        events = list(read_trace(outcome.trace_path))
        kinds = {event.event_type for event in events}
        assert "activation_started" in kinds
        assert "placement_rejected" in kinds
        commits = [event for event in events if event.event_type == "placement_committed"]
        finals = [event for event in commits if event.metadata["final"]]
        assert len(commits) == 6, "three trajectory commits plus three settled ones"
        assert len(finals) == 3
        assert outcome.transcript_length == 9

    def test_rejected_decisions_keep_their_failure_code(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        method = recording_method(episode.instance, [])
        outcome = AllocationRunner(episode, run_id="run-trans-codes").run(
            method, tmp_path / "events.jsonl"
        )
        rejected = [
            event
            for event in read_trace(outcome.trace_path)
            if event.event_type == "placement_rejected"
        ]
        assert rejected
        assert all(event.outcome == "rejected" for event in rejected)
        assert {event.failure_code for event in rejected} == {"cas_version_conflict"}
        assert all(event.metadata["cas_failures"] == 1 for event in rejected)

    def test_evaluator_scores_the_settled_commits_only(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        method = recording_method(episode.instance, [])
        outcome = AllocationRunner(episode, run_id="run-trans2").run(
            method, tmp_path / "events.jsonl"
        )
        row = evaluate_trace(outcome.trace_path, episode)
        assert row.cost_reference_discrepancy == pytest.approx(0.0, abs=1e-9)
        assert row.task_count == 3

    def test_a_transcript_ending_elsewhere_than_the_allocation_is_rejected(
        self, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        instance = episode.instance
        agents = instance.initial_allocation.agents
        chosen = {agent: list(instance.candidates[agent])[0] for agent in agents}
        divergent = tuple(
            resource.value for resource in list(instance.candidates[agents[0]])[-1]
        )

        class Inconsistent:
            name = "inconsistent"

            def run(self, instance, budget):
                return CoordinationResult(
                    final_allocation=Allocation(chosen),
                    decisions=1,
                    termination=TerminationReason.COMPLETED,
                    transcript=(
                        DecisionRecord(
                            index=0,
                            kind=DecisionKind.COMMITTED,
                            task_id=agents[0].value,
                            action_id="w1/v1",
                            resources=divergent,
                        ),
                    ),
                )

        with pytest.raises(ValueError, match="different placement"):
            run_coordination(Inconsistent(), instance, RunBudget(seed=1, max_decisions=10))

    def test_committed_record_must_name_its_resources(self):
        with pytest.raises(ValueError, match="must name the resources"):
            DecisionRecord(
                index=0,
                kind=DecisionKind.COMMITTED,
                task_id="task-0",
                action_id="w0/v0",
            )

    def test_transcript_indices_must_be_dense_and_ordered(self, manifest, parameters):
        instance = adapt(manifest, parameters).instance
        with pytest.raises(ValueError, match="dense and ordered"):
            validate_transcript(
                instance,
                (
                    DecisionRecord(
                        index=0, kind=DecisionKind.ACTIVATION, task_id="task-0"
                    ),
                    DecisionRecord(
                        index=5, kind=DecisionKind.ACTIVATION, task_id="task-1"
                    ),
                ),
            )

    def test_transcript_may_not_name_an_unknown_task(self, manifest, parameters):
        instance = adapt(manifest, parameters).instance
        with pytest.raises(ValueError, match="not in the instance"):
            validate_transcript(
                instance,
                (DecisionRecord(index=0, kind=DecisionKind.ACTIVATION, task_id="ghost"),),
            )

    def test_an_empty_transcript_is_still_valid(self, tmp_path, manifest, parameters):
        # A one-shot allocator has no trajectory to report, and must not be forced to
        # invent one.
        episode = adapt(manifest, parameters)
        outcome = AllocationRunner(episode, run_id="run-empty").run(
            IndependentChoice(), tmp_path / "events.jsonl"
        )
        assert outcome.transcript_length == 0
        assert evaluate_trace(outcome.trace_path, episode).task_count == 3


class TestParameterBinding:
    def test_builder_smoke_manifest_may_run_unbound(self, manifest, parameters):
        assert manifest.parameters_checksum is None
        assert manifest.evidence_class == "builder_smoke"
        adapt(manifest, parameters)

    def test_confirmatory_manifest_must_name_its_parameters(self, manifest, parameters):
        confirmatory = replace(manifest, notes={"evidence_class": "confirmatory"})
        with pytest.raises(ValueError, match="names no parameters_checksum"):
            adapt(confirmatory, parameters)

    def test_unlabelled_manifest_is_treated_as_confirmatory(self, manifest, parameters):
        with pytest.raises(ValueError, match="names no parameters_checksum"):
            adapt(replace(manifest, notes={}), parameters)

    def test_a_binding_to_other_parameters_is_refused(self, manifest, parameters):
        bound = replace(
            manifest,
            notes={"evidence_class": "confirmatory"},
            parameters_checksum="f" * 64,
        )
        with pytest.raises(ValueError, match="may not be paired"):
            adapt(bound, parameters)

    def test_a_matching_binding_is_accepted(self, manifest, parameters):
        bound = replace(
            manifest,
            notes={"evidence_class": "confirmatory"},
            parameters_checksum=parameters.checksum,
        )
        assert adapt(bound, parameters).manifest.evidence_class == "confirmatory"

    def test_a_sweep_point_breaks_a_binding_made_at_another_gamma(
        self, manifest, parameters
    ):
        bound = replace(
            manifest,
            notes={"evidence_class": "confirmatory"},
            parameters_checksum=parameters.checksum,
        )
        swept = load_parameters(DEFAULT_PARAMETERS_PATH, gamma=4.0)
        with pytest.raises(ValueError, match="may not be paired"):
            adapt(bound, swept)
