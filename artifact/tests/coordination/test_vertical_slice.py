from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

import importlib.util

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
    action_id,
    adapt_legacy as adapt,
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

from pact_artifact.coordination.runner import TranscriptInconsistency

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_run_slice():
    """Import the CLI by path: `artifact/scripts/` is not an importable package."""

    spec = importlib.util.spec_from_file_location(
        "run_slice", REPO_ROOT / "artifact" / "scripts" / "run_slice.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_slice = _load_run_slice()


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

    def test_checksums_ignore_transport_but_file_digest_preserves_protocol(self, tmp_path):
        raw = DEFAULT_PARAMETERS_PATH.read_bytes().replace(b"\r\n", b"\n")
        lf_path = tmp_path / "lf.yaml"
        crlf_path = tmp_path / "crlf.yaml"
        comment_path = tmp_path / "comment.yaml"
        lf_path.write_bytes(raw)
        crlf_path.write_bytes(raw.replace(b"\n", b"\r\n"))
        comment_path.write_bytes(raw + b"\n# protocol-only note\n")

        lf = load_parameters(lf_path)
        crlf = load_parameters(crlf_path)
        commented = load_parameters(comment_path)

        # A clone's platform line endings are transport detail, not a new protocol.
        assert crlf.file_checksum == lf.file_checksum
        assert crlf.checksum == lf.checksum
        # A deliberate edit changes the bound protocol file, but not run semantics
        # when that edit is only a YAML comment.
        assert commented.file_checksum != lf.file_checksum
        assert commented.checksum == lf.checksum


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
        # IndependentChoice ignores externalities, but equal-cost replicas are drawn
        # independently per task.  It must therefore report the exposure it happened
        # to realize rather than manufacturing coordination on workspace zero.
        assert 0.0 <= row.normalized_realized_exposure <= 1.0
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
    def test_registry_holds_the_six_confirmatory_comparators(self):
        assert set(METHODS) == {
            "independent_choice",
            "fixed_order_greedy",
            "conflict_aware_greedy",
            "central_greedy",
            "ilp",
            "pact",
        }

    def test_every_registered_name_matches_its_method(self):
        for name, factory in METHODS.items():
            assert factory().name == name, (
                "a registry key that disagrees with the method's own name would put "
                "one name in the CSV and another in the trace"
            )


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
        assert row.activation_count == 3
        assert row.trajectory_commit_count == 3
        assert row.cas_abort_count == 3
        assert row.ticket_fallback_count == 0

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
        assert manifest.parameters_file_checksum is None
        assert manifest.evidence_class == "builder_smoke"
        adapt(manifest, parameters)

    def test_confirmatory_manifest_must_name_its_parameters(self, manifest, parameters):
        confirmatory = replace(manifest, notes={"evidence_class": "confirmatory"})
        with pytest.raises(ValueError, match="names no parameters_file_checksum"):
            adapt(confirmatory, parameters)

    def test_unlabelled_manifest_is_treated_as_confirmatory(self, manifest, parameters):
        with pytest.raises(ValueError, match="names no parameters_file_checksum"):
            adapt(replace(manifest, notes={}), parameters)

    def test_a_binding_to_other_parameters_is_refused(self, manifest, parameters):
        bound = replace(
            manifest,
            notes={"evidence_class": "confirmatory"},
            parameters_file_checksum="f" * 64,
        )
        with pytest.raises(ValueError, match="may not be paired"):
            adapt(bound, parameters)

    def test_a_matching_binding_is_accepted(self, manifest, parameters):
        bound = replace(
            manifest,
            notes={"evidence_class": "confirmatory"},
            parameters_file_checksum=parameters.file_checksum,
        )
        assert adapt(bound, parameters).manifest.evidence_class == "confirmatory"

    def test_one_bound_manifest_serves_every_pre_registered_sweep_point(
        self, manifest, parameters
    ):
        # The decision of record: manifests bind to the parameter FILE, so the gamma
        # sweep needs no re-frozen workload. Runs stay distinguishable because the trace
        # carries the effective checksum.
        bound = replace(
            manifest,
            notes={"evidence_class": "confirmatory"},
            parameters_file_checksum=parameters.file_checksum,
        )
        swept = load_parameters(DEFAULT_PARAMETERS_PATH, gamma=4.0)
        adapt(bound, swept)
        assert swept.file_checksum == parameters.file_checksum
        assert swept.checksum != parameters.checksum


class TestTranscriptPreflight:
    """Nothing invalid reaches the trace, and nothing partial is left behind."""

    def method_with(self, chosen, records, name="probe"):
        class Probe:
            def __init__(self):
                self.name = name

            def run(self, instance, budget):
                return CoordinationResult(
                    final_allocation=Allocation(chosen),
                    decisions=len(chosen),
                    termination=TerminationReason.COMPLETED,
                    transcript=tuple(records),
                )

        return Probe()

    def baseline(self, episode):
        instance = episode.instance
        return {
            agent: list(instance.candidates[agent])[0]
            for agent in instance.initial_allocation.agents
        }

    def first_task(self, episode) -> str:
        return episode.instance.initial_allocation.agents[0].value

    def test_candidate_scored_without_cost_is_rejected_at_construction(self):
        with pytest.raises(ValueError, match="must carry the cost"):
            DecisionRecord(
                index=0,
                kind=DecisionKind.CANDIDATE_SCORED,
                task_id="task-0",
                action_id="w0/v0",
            )

    def test_rejected_without_an_action_is_rejected_at_construction(self):
        with pytest.raises(ValueError, match="must name their action"):
            DecisionRecord(index=0, kind=DecisionKind.REJECTED, task_id="task-0")

    def test_committed_without_an_action_is_rejected_at_construction(self):
        with pytest.raises(ValueError, match="must name their action"):
            DecisionRecord(
                index=0,
                kind=DecisionKind.COMMITTED,
                task_id="task-0",
                resources=("repo:pkg/mod_0.py@w0",),
            )

    def test_resources_outside_the_candidate_set_are_rejected(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        task = self.first_task(episode)
        record = DecisionRecord(
            index=0,
            kind=DecisionKind.COMMITTED,
            task_id=task,
            action_id="w0/v0",
            resources=("repo:pkg/ghost.py@w0", "validation_worker[0]"),
        )
        method = self.method_with(self.baseline(episode), [record])
        destination = tmp_path / "events.jsonl"
        with pytest.raises(ValueError, match="outside its frozen candidate set"):
            AllocationRunner(episode, run_id="run-bad-resources").run(method, destination)
        assert not destination.exists(), "an invalid transcript must leave no trace"

    def test_action_id_must_agree_with_the_resources(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        task = self.first_task(episode)
        chosen = self.baseline(episode)
        agent = episode.instance.initial_allocation.agents[0]
        resources = tuple(resource.value for resource in chosen[agent])
        record = DecisionRecord(
            index=0,
            kind=DecisionKind.COMMITTED,
            task_id=task,
            action_id="w9/v9",  # a real placement, described by the wrong identifier
            resources=resources,
        )
        method = self.method_with(chosen, [record])
        destination = tmp_path / "events.jsonl"
        with pytest.raises(TranscriptInconsistency, match="must agree"):
            AllocationRunner(episode, run_id="run-bad-action").run(method, destination)
        assert not destination.exists()

    def test_a_transcript_ending_elsewhere_leaves_no_trace(
        self, tmp_path, manifest, parameters
    ):
        episode = adapt(manifest, parameters)
        instance = episode.instance
        agent = instance.initial_allocation.agents[0]
        other = list(instance.candidates[agent])[-1]
        record = DecisionRecord(
            index=0,
            kind=DecisionKind.COMMITTED,
            task_id=agent.value,
            action_id=action_id(episode.placement_for(agent.value, other)),
            resources=tuple(resource.value for resource in other),
        )
        method = self.method_with(self.baseline(episode), [record])
        destination = tmp_path / "events.jsonl"
        with pytest.raises(ValueError, match="different placement"):
            AllocationRunner(episode, run_id="run-divergent").run(method, destination)
        assert not destination.exists()

    def test_a_method_that_raises_still_leaves_a_failure_trace(
        self, tmp_path, manifest, parameters
    ):
        class Exploding:
            name = "exploding"

            def run(self, instance, budget):
                raise RuntimeError("boom")

        episode = adapt(manifest, parameters)
        destination = tmp_path / "events.jsonl"
        with pytest.raises(RuntimeError, match="boom"):
            AllocationRunner(episode, run_id="run-boom").run(Exploding(), destination)
        # A method that ran and failed is evidence; a transcript that never passed
        # preflight is not.
        assert destination.exists()
        events = list(read_trace(destination))
        assert [event.event_type for event in events] == [
            "episode_started",
            "failure",
            "episode_finished",
        ]
        assert events[-1].metadata["status"] == "failed"

    def test_a_valid_transcript_still_replays(self, tmp_path, manifest, parameters):
        episode = adapt(manifest, parameters)
        instance = episode.instance
        agent = instance.initial_allocation.agents[0]
        best = list(instance.candidates[agent])[0]
        resources = tuple(resource.value for resource in best)
        records = [
            DecisionRecord(index=0, kind=DecisionKind.ACTIVATION, task_id=agent.value),
            DecisionRecord(
                index=1,
                kind=DecisionKind.CANDIDATE_SCORED,
                task_id=agent.value,
                action_id=action_id(episode.placement_for(agent.value, best)),
                resources=resources,
                cost=3.5,
            ),
            DecisionRecord(
                index=2,
                kind=DecisionKind.COMMITTED,
                task_id=agent.value,
                action_id=action_id(episode.placement_for(agent.value, best)),
                resources=resources,
                cost=3.5,
            ),
        ]
        method = self.method_with(self.baseline(episode), records)
        outcome = AllocationRunner(episode, run_id="run-valid").run(
            method, tmp_path / "events.jsonl"
        )
        kinds = [event.event_type for event in read_trace(outcome.trace_path)]
        assert kinds.count("candidate_scored") == 1
        assert outcome.transcript_length == 3


class TestBatchPreflight:
    def plan(self, tmp_path, manifest_path, methods, run_id):
        return [
            "--protocol",
            "artifact/configs/runtime_protocol.yaml",
            "--compatibility",
            "legacy-manifest",
            "--manifest",
            str(manifest_path),
            "--methods",
            methods,
            "--run-id",
            run_id,
            "--runs-root",
            str(tmp_path / "runs"),
            "--output",
            str(tmp_path / "episode.csv"),
        ]

    @pytest.fixture
    def manifest_path(self, tmp_path, manifest):
        path = tmp_path / "manifest.json"
        path.write_text(manifest.serialize(), encoding="utf-8")
        return path

    def test_a_clean_batch_runs_both_methods(
        self, tmp_path, manifest_path, monkeypatch
    ):
        monkeypatch.setitem(
            run_slice.RUNNABLE_METHODS, "second_choice", IndependentChoice
        )
        code = run_slice.main(
            self.plan(tmp_path, manifest_path, "independent_choice,second_choice", "r1")
        )
        assert code == 0
        assert (tmp_path / "episode.csv").exists()

    def test_primary_alias_runs_exactly_the_six_confirmatory_methods(
        self, tmp_path, manifest_path, monkeypatch
    ):
        monkeypatch.setattr(run_slice, "cbc_available", lambda: True)
        code = run_slice.main(
            self.plan(tmp_path, manifest_path, "primary", "primary-alias")
        )
        assert code == 0
        traces = list((tmp_path / "runs" / "primary-alias").rglob("events.jsonl"))
        assert len(traces) == 6

    def test_manifest_list_supports_independent_team_shards(
        self, tmp_path, manifest_path
    ):
        shard = tmp_path / "shard-01.txt"
        shard.write_text(
            f"# one frozen manifest per line\n\n{manifest_path.name}\n",
            encoding="utf-8",
        )
        arguments = self.plan(
            tmp_path, manifest_path, "independent_choice", "shard-list"
        )
        manifest_index = arguments.index("--manifest")
        del arguments[manifest_index : manifest_index + 2]
        arguments.extend(["--manifest-list", str(shard)])

        assert run_slice.main(arguments) == 0
        traces = list((tmp_path / "runs" / "shard-list").rglob("events.jsonl"))
        assert len(traces) == 1

    def test_one_existing_trace_stops_the_whole_batch(
        self, tmp_path, manifest_path, monkeypatch, manifest
    ):
        monkeypatch.setitem(
            run_slice.RUNNABLE_METHODS, "second_choice", IndependentChoice
        )
        runs_root = tmp_path / "runs"
        # Occupy only the SECOND method's destination.
        occupied = run_slice.trace_path_for(
            runs_root, "r2", manifest.episode_id, "second_choice"
        )
        occupied.parent.mkdir(parents=True, exist_ok=True)
        occupied.write_text("", encoding="utf-8")

        first = run_slice.trace_path_for(
            runs_root, "r2", manifest.episode_id, "independent_choice"
        )
        code = run_slice.main(
            self.plan(tmp_path, manifest_path, "independent_choice,second_choice", "r2")
        )
        assert code == 3
        assert not first.exists(), (
            "the first method must not run when a later one would collide"
        )
        assert not (tmp_path / "episode.csv").exists()

    def test_the_collision_message_names_the_remedy(
        self, tmp_path, manifest_path, manifest, capsys
    ):
        runs_root = tmp_path / "runs"
        occupied = run_slice.trace_path_for(
            runs_root, "r3", manifest.episode_id, "independent_choice"
        )
        occupied.parent.mkdir(parents=True, exist_ok=True)
        occupied.write_text("", encoding="utf-8")
        run_slice.main(self.plan(tmp_path, manifest_path, "independent_choice", "r3"))
        captured = capsys.readouterr()
        assert "Nothing was run" in captured.err
        assert "--run-id" in captured.err

    def test_an_unknown_method_stops_before_any_run(self, tmp_path, manifest_path):
        code = run_slice.main(
            self.plan(tmp_path, manifest_path, "independent_choice,nope", "r4")
        )
        assert code == 2
        assert not (tmp_path / "runs").exists()

    def test_ilp_selection_fails_before_any_trace_without_cbc(
        self, tmp_path, manifest_path, monkeypatch
    ):
        monkeypatch.setattr(run_slice, "cbc_available", lambda: False)
        code = run_slice.main(self.plan(tmp_path, manifest_path, "ilp", "no-cbc"))
        assert code == 4
        assert not (tmp_path / "runs").exists()

    def test_resume_reuses_valid_trace_and_rebuilds_csv(
        self, tmp_path, manifest_path, capsys
    ):
        arguments = self.plan(
            tmp_path, manifest_path, "independent_choice", "resume-valid"
        )
        assert run_slice.main(arguments) == 0
        (tmp_path / "episode.csv").unlink()

        assert run_slice.main([*arguments, "--resume"]) == 0
        assert (tmp_path / "episode.csv").exists()
        assert "resumed" in capsys.readouterr().out

    def test_resume_rejects_partial_trace_before_running_missing_pair(
        self, tmp_path, manifest_path, monkeypatch, manifest
    ):
        monkeypatch.setitem(
            run_slice.RUNNABLE_METHODS, "second_choice", IndependentChoice
        )
        runs_root = tmp_path / "runs"
        broken = run_slice.trace_path_for(
            runs_root, "resume-broken", manifest.episode_id, "second_choice"
        )
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("", encoding="utf-8")
        first = run_slice.trace_path_for(
            runs_root, "resume-broken", manifest.episode_id, "independent_choice"
        )

        code = run_slice.main(
            [
                *self.plan(
                    tmp_path,
                    manifest_path,
                    "independent_choice,second_choice",
                    "resume-broken",
                ),
                "--resume",
            ]
        )
        assert code == 3
        assert not first.exists()

    def test_blinded_pilot_progress_hides_method_and_outcome(
        self, tmp_path, manifest, capsys
    ):
        pilot = replace(
            manifest,
            notes={"evidence_class": "pilot"},
            parameters_file_checksum=load_parameters(
                DEFAULT_PARAMETERS_PATH
            ).file_checksum,
        )
        manifest_path = tmp_path / "pilot.json"
        manifest_path.write_text(pilot.serialize(), encoding="utf-8")

        code = run_slice.main(
            [
                *self.plan(
                    tmp_path, manifest_path, "independent_choice", "pilot-blind"
                ),
                "--pilot-blinded",
            ]
        )
        assert code == 0
        output = capsys.readouterr().out
        assert "pilot progress: 1/1 completed" in output
        assert "independent_choice" not in output
        assert "cost=" not in output
