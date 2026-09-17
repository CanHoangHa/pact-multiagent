from __future__ import annotations

import json
import gzip

import pytest

from pact_artifact.coordination.workload import (
    MANIFEST_SCHEMA_VERSION,
    AbstractInteraction,
    CandidateGeneration,
    EpisodeManifest,
    EquivalenceViolation,
    Placement,
    ReplicaTopology,
    TaskDemand,
    TaskEntry,
    build_manifest,
    resolve_manifest_path,
)


def demands(count: int = 3) -> list[TaskDemand]:
    return [
        TaskDemand(
            task_id=f"task-{index}",
            granularity="file",
            repo_resources=(f"pkg/mod_{index}.py", "pkg/shared.py"),
            required_tests=(f"tests/test_{index}.py::test_case",),
        )
        for index in range(count)
    ]


def generation(workspaces: int = 2, workers: int = 2) -> CandidateGeneration:
    return CandidateGeneration(
        generator="uniform_workspace_worker_product",
        generator_version=1,
        topology=ReplicaTopology(
            workspace_replicas=workspaces, validation_workers=workers
        ),
    )


def interaction() -> AbstractInteraction:
    return AbstractInteraction(
        edges={("pkg/mod_0.py", "pkg/mod_1.py"): 0.5},
        collision={"pkg/shared.py": 2.0},
        default_collision=1.0,
    )


def make_manifest(**overrides) -> EpisodeManifest:
    kwargs = dict(
        episode_id="ep-001",
        repository="example/repo",
        revision="0" * 40,
        demands=demands(),
        generation=generation(),
        interaction=interaction(),
        interaction_provenance="cochange:v1:deadbeef",
        seed=17,
    )
    kwargs.update(overrides)
    return build_manifest(**kwargs)


class TestBuildManifest:
    def test_manifest_carries_the_schema_version(self):
        assert make_manifest().schema_version == MANIFEST_SCHEMA_VERSION

    def test_every_task_receives_the_generated_candidate_set(self):
        manifest = make_manifest()
        assert manifest.task_count == 3
        assert all(len(entry.placements) == 4 for entry in manifest.tasks)

    def test_routable_conflict_is_computed_and_stored(self):
        manifest = make_manifest()
        # Every pair shares pkg/shared.py, so same-workspace conflict is positive and
        # two workspaces make it avoidable pairwise.
        assert manifest.routable.x_max > 0
        assert manifest.routable.x_min == 0.0
        assert manifest.routable.share == pytest.approx(1.0)

    def test_single_workspace_topology_yields_zero_routability(self):
        manifest = make_manifest(generation=generation(workspaces=1, workers=4))
        assert manifest.routable.share == 0.0
        assert manifest.routable.routable_pairs == 0

    def test_activation_order_defaults_to_sorted_task_ids(self):
        assert make_manifest().activation_order == ("task-0", "task-1", "task-2")

    def test_multi_candidate_tasks_are_reported(self):
        manifest = make_manifest()
        assert manifest.multi_candidate_tasks() == ("task-0", "task-1", "task-2")
        single = make_manifest(generation=generation(workspaces=1, workers=1))
        assert single.multi_candidate_tasks() == ()


class TestSerialization:
    def test_json_round_trip_is_lossless(self):
        manifest = make_manifest()
        restored = EpisodeManifest.from_json(json.loads(manifest.serialize()))
        assert restored.serialize() == manifest.serialize()
        assert restored.checksum() == manifest.checksum()

    def test_file_round_trip(self, tmp_path):
        manifest = make_manifest()
        path = manifest.to_path(tmp_path / "nested" / "episode.json")
        assert EpisodeManifest.from_path(path).checksum() == manifest.checksum()

    def test_gzip_file_round_trip(self, tmp_path):
        manifest = make_manifest()
        path = tmp_path / "nested" / "episode.json.gz"
        path.parent.mkdir()
        path.write_bytes(gzip.compress(manifest.serialize().encode("utf-8")))

        assert EpisodeManifest.from_path(path).checksum() == manifest.checksum()

    def test_manifest_path_resolves_relative_to_release_list(self, tmp_path):
        release = tmp_path / "release"
        target = release / "manifests" / "episode.json"
        target.parent.mkdir(parents=True)
        target.write_text(make_manifest().serialize(), encoding="utf-8")

        assert resolve_manifest_path("manifests/episode.json", base_dir=release) == target.resolve()

    def test_manifest_path_rejects_ambiguous_relative_path(self, tmp_path, monkeypatch):
        release = tmp_path / "release"
        cwd_target = tmp_path / "manifests" / "episode.json"
        list_target = release / "manifests" / "episode.json"
        cwd_target.parent.mkdir(parents=True)
        list_target.parent.mkdir(parents=True)
        cwd_target.write_text("{}", encoding="utf-8")
        list_target.write_text("{}", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        with pytest.raises(ValueError, match="ambiguous manifest path"):
            resolve_manifest_path("manifests/episode.json", base_dir=release)

    def test_checksum_changes_with_content(self):
        first = make_manifest()
        second = make_manifest(seed=18)
        assert first.checksum() != second.checksum()

    def test_serialization_is_canonical(self):
        text = make_manifest().serialize()
        assert text.endswith("\n")
        assert json.loads(text) == json.loads(make_manifest().serialize())


class TestValidation:
    def test_placement_encoding_makes_the_predicate_structural(self):
        """Documents a real limit: for generated candidates the invariant cannot fail.

        Expanding a ``(workspace, worker)`` pair reads the demand, so editing the demand
        moves both sides of ``pi_i(a) = D_i`` together.  The predicate earns its keep on
        materialized candidate sets, which the next tests cover.
        """

        manifest = make_manifest()
        payload = json.loads(manifest.serialize())
        payload["tasks"][0]["task_demand"]["repo_resources"] = ["pkg/mod_0.py"]
        payload["routable_conflict"] = json.loads(
            make_manifest(
                demands=[
                    TaskDemand(
                        task_id="task-0",
                        granularity="file",
                        repo_resources=("pkg/mod_0.py",),
                        required_tests=("tests/test_0.py::test_case",),
                    ),
                    *demands()[1:],
                ]
            ).serialize()
        )["routable_conflict"]
        reloaded = EpisodeManifest.from_json(payload)
        assert reloaded.tasks[0].demand.repo_resources == ("pkg/mod_0.py",)

    def test_materialized_candidates_are_checked_against_the_demand(self):
        demand = demands(1)[0]
        good = [
            list(Placement(workspace, worker).resources(demand))
            for workspace in range(2)
            for worker in range(2)
        ]
        entry = TaskEntry.from_materialized(demand, good)
        assert len(entry.placements) == 4
        assert entry.materialized is not None

    def test_materialized_candidate_that_drops_a_resource_is_rejected(self):
        demand = demands(1)[0]
        tampered = [["repo:pkg/mod_0.py@w0", "validation_worker[0]"]]
        with pytest.raises(EquivalenceViolation, match="dropped="):
            TaskEntry.from_materialized(demand, tampered)

    def test_loading_rejects_a_materialized_candidate_that_contradicts_its_placement(self):
        demand = demands(1)[0]
        entry = TaskEntry.from_materialized(
            demand, [list(Placement(0, 0).resources(demand))]
        )
        payload = entry.to_json()
        payload["materialized_candidates"] = [
            [
                "repo:pkg/mod_0.py@w1",
                "repo:pkg/shared.py@w1",
                "validation_worker[0]",
            ]
        ]
        with pytest.raises(ValueError, match="does not match the declared placement"):
            TaskEntry.from_json(payload).validate()

    def test_loading_rejects_a_stale_routable_share(self):
        manifest = make_manifest()
        payload = json.loads(manifest.serialize())
        payload["routable_conflict"]["routable_conflict_share"] = 0.123
        with pytest.raises(ValueError, match="routable conflict share"):
            EpisodeManifest.from_json(payload)

    def test_loading_can_defer_validation_for_rebinding(self):
        payload = json.loads(make_manifest().serialize())
        payload["routable_conflict"]["routable_conflict_share"] = 0.123

        deferred = EpisodeManifest.from_json(payload, validate=False)

        assert deferred.routable.share == 0.123
        with pytest.raises(ValueError, match="routable conflict share"):
            EpisodeManifest.from_json(payload)

    def test_loading_rejects_an_unknown_schema_version(self):
        payload = json.loads(make_manifest().serialize())
        payload["schema_version"] = "0.9.0"
        with pytest.raises(ValueError, match="is not the supported"):
            EpisodeManifest.from_json(payload)

    def test_loading_rejects_a_placement_outside_the_declared_topology(self):
        payload = json.loads(make_manifest().serialize())
        payload["tasks"][0]["candidates"].append({"workspace_id": 9, "worker_id": 0})
        with pytest.raises(ValueError, match="outside the declared topology"):
            EpisodeManifest.from_json(payload)

    def test_loading_rejects_mixed_granularity(self):
        payload = json.loads(make_manifest().serialize())
        payload["tasks"][1]["task_demand"]["granularity"] = "symbol"
        with pytest.raises(ValueError, match="one frozen granularity"):
            EpisodeManifest.from_json(payload)

    def test_loading_rejects_an_activation_order_that_is_not_a_permutation(self):
        payload = json.loads(make_manifest().serialize())
        payload["activation_order"] = ["task-0", "task-0", "task-1"]
        with pytest.raises(ValueError, match="permutation"):
            EpisodeManifest.from_json(payload)

    def test_duplicate_task_ids_are_rejected(self):
        manifest = make_manifest()
        duplicated = EpisodeManifest(
            schema_version=manifest.schema_version,
            episode_id=manifest.episode_id,
            repository=manifest.repository,
            revision=manifest.revision,
            tasks=(manifest.tasks[0], manifest.tasks[0]),
            candidate_generation=manifest.candidate_generation,
            interaction=manifest.interaction,
            interaction_provenance=manifest.interaction_provenance,
            seed=manifest.seed,
            activation_order=("task-0", "task-0"),
            routable=manifest.routable,
        )
        with pytest.raises(ValueError, match="unique"):
            duplicated.validate()

    def test_empty_episode_is_rejected(self):
        with pytest.raises(ValueError, match="at least one task"):
            make_manifest(demands=[])
