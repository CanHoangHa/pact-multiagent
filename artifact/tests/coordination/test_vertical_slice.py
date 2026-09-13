from __future__ import annotations

import json

import pytest

from pact_artifact.coordination import (
    EPISODE_COLUMNS,
    METHODS,
    AllocationRunner,
    IndependentChoice,
    adapt,
    evaluate_trace,
    load_parameters,
    rows_to_csv,
)
from pact_artifact.coordination.evaluator import TraceInconsistency
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH
from pact_artifact.coordination.trace import read_trace
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)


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
