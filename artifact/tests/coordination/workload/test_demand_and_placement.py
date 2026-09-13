from __future__ import annotations

import pytest

from pact_artifact.coordination.workload import (
    MAX_PLACEMENTS_PRIMARY,
    CandidateGeneration,
    Placement,
    ReplicaTopology,
    TaskDemand,
    generate_candidates,
    parse_repo_resource,
    parse_worker_resource,
    repo_resource_id,
    worker_resource_id,
)


def demand(task_id: str = "t1", resources: tuple[str, ...] = ("pkg/a.py", "pkg/b.py")):
    return TaskDemand(
        task_id=task_id,
        granularity="file",
        repo_resources=resources,
        required_tests=("tests/test_a.py::test_one",),
    )


class TestTaskDemand:
    def test_resources_and_tests_are_deduplicated_and_ordered(self):
        subject = TaskDemand(
            task_id="t1",
            granularity="file",
            repo_resources=("b.py", "a.py", "b.py"),
            required_tests=("t2", "t1", "t2"),
        )
        assert subject.repo_resources == ("a.py", "b.py")
        assert subject.required_tests == ("t1", "t2")

    def test_rejects_an_empty_repository_demand(self):
        with pytest.raises(ValueError, match="at least one repository resource"):
            TaskDemand(task_id="t1", granularity="file", repo_resources=())

    def test_rejects_an_unfrozen_granularity(self):
        with pytest.raises(ValueError, match="granularity must be one of"):
            TaskDemand(task_id="t1", granularity="package", repo_resources=("a.py",))

    def test_rejects_a_concrete_identifier_as_abstract_demand(self):
        with pytest.raises(ValueError, match="must be abstract"):
            TaskDemand(
                task_id="t1",
                granularity="file",
                repo_resources=("repo:a.py@w0",),
            )

    def test_json_round_trip_preserves_the_demand(self):
        subject = demand()
        assert TaskDemand.from_json(subject.to_json()) == subject


class TestResourceCodec:
    def test_repository_identifiers_round_trip(self):
        encoded = repo_resource_id("pkg/a.py", 3)
        assert encoded == "repo:pkg/a.py@w3"
        assert parse_repo_resource(encoded) == ("pkg/a.py", 3)

    def test_worker_identifiers_round_trip(self):
        encoded = worker_resource_id(7)
        assert encoded == "validation_worker[7]"
        assert parse_worker_resource(encoded) == 7

    def test_parsers_reject_the_other_kind(self):
        with pytest.raises(ValueError):
            parse_worker_resource(repo_resource_id("a.py", 0))
        with pytest.raises(ValueError):
            parse_repo_resource(worker_resource_id(0))


class TestPlacementTopology:
    def test_placement_expands_to_one_workspace_and_one_worker(self):
        resources = Placement(workspace_id=1, worker_id=2).resources(demand())
        assert resources == (
            "repo:pkg/a.py@w1",
            "repo:pkg/b.py@w1",
            "validation_worker[2]",
        )

    def test_enumeration_is_lexicographic_and_complete(self):
        topology = ReplicaTopology(workspace_replicas=2, validation_workers=3)
        keys = [placement.sort_key for placement in topology.enumerate()]
        assert keys == [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]

    def test_primary_topology_respects_the_frozen_enumeration_guard(self):
        topology = ReplicaTopology(workspace_replicas=2, validation_workers=64)
        assert topology.placement_count == MAX_PLACEMENTS_PRIMARY
        topology.validate_size()

    def test_oversized_primary_topology_is_rejected(self):
        with pytest.raises(ValueError, match="above the frozen limit"):
            ReplicaTopology(workspace_replicas=2, validation_workers=65).validate_size()

    def test_unfrozen_workspace_count_is_rejected(self):
        with pytest.raises(ValueError, match="workspace_replicas must be"):
            ReplicaTopology(workspace_replicas=3, validation_workers=2).validate_size()

    def test_generation_is_deterministic_for_one_topology(self):
        generation = CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
        )
        first = generate_candidates(demand("t1"), generation)
        second = generate_candidates(demand("t2", ("x.py",)), generation)
        assert first == second == tuple(generation.topology.enumerate())

    def test_unknown_generator_is_rejected(self):
        with pytest.raises(ValueError, match="unknown candidate generator"):
            CandidateGeneration(
                generator="hand_written",
                generator_version=1,
                topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
            )
