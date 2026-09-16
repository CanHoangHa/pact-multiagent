from __future__ import annotations

import pytest
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    EquivalenceViolation,
    Placement,
    ReplicaTopology,
    TaskDemand,
    assert_equivalent,
    generate_candidates,
    pair_conflict,
    project,
    repo_resource_id,
    routable_conflict,
    validate_candidate_set,
    worker_resource_id,
)


def make_demand(task_id: str, resources: tuple[str, ...], tests: tuple[str, ...] = ("t::a",)):
    return TaskDemand(
        task_id=task_id,
        granularity="file",
        repo_resources=resources,
        required_tests=tests,
    )


def generation(workspaces: int = 2, workers: int = 2) -> CandidateGeneration:
    return CandidateGeneration(
        generator="uniform_workspace_worker_product",
        generator_version=1,
        topology=ReplicaTopology(
            workspace_replicas=workspaces, validation_workers=workers
        ),
    )


class TestProjection:
    def test_projection_recovers_the_abstract_demand(self):
        demand = make_demand("t1", ("a.py", "b.py"))
        placement = Placement(workspace_id=1, worker_id=0)
        projection = project(placement.resources(demand), demand)
        assert projection.repo_resources == demand.repo_resources
        assert projection.workspace_id == 1
        assert projection.worker_id == 0

    def test_every_generated_candidate_satisfies_the_invariant(self):
        demand = make_demand("t1", ("a.py", "b.py", "c.py"))
        placements = generate_candidates(demand, generation(2, 3))
        projections = validate_candidate_set(demand, placements)
        assert len(projections) == 6
        assert all(projection.matches(demand) for projection in projections)

    def test_a_dropped_repository_resource_is_rejected(self):
        demand = make_demand("t1", ("a.py", "b.py"))
        truncated = (repo_resource_id("a.py", 0), worker_resource_id(0))
        with pytest.raises(EquivalenceViolation, match="dropped=\\['b.py'\\]"):
            assert_equivalent(truncated, demand)

    def test_an_added_repository_resource_is_rejected(self):
        demand = make_demand("t1", ("a.py",))
        widened = (
            repo_resource_id("a.py", 0),
            repo_resource_id("extra.py", 0),
            worker_resource_id(0),
        )
        with pytest.raises(EquivalenceViolation, match="added=\\['extra.py'\\]"):
            assert_equivalent(widened, demand)

    def test_a_substituted_repository_resource_is_rejected(self):
        demand = make_demand("t1", ("a.py",))
        substituted = (repo_resource_id("other.py", 0), worker_resource_id(0))
        with pytest.raises(EquivalenceViolation, match="pi_i\\(a\\) != D_i"):
            assert_equivalent(substituted, demand)

    def test_a_scattered_task_is_rejected(self):
        demand = make_demand("t1", ("a.py", "b.py"))
        scattered = (
            repo_resource_id("a.py", 0),
            repo_resource_id("b.py", 1),
            worker_resource_id(0),
        )
        with pytest.raises(EquivalenceViolation, match="single workspace replica"):
            assert_equivalent(scattered, demand)

    def test_zero_or_many_workers_are_rejected(self):
        demand = make_demand("t1", ("a.py",))
        with pytest.raises(EquivalenceViolation, match="exactly one validation worker"):
            assert_equivalent((repo_resource_id("a.py", 0),), demand)
        with pytest.raises(EquivalenceViolation, match="exactly one validation worker"):
            assert_equivalent(
                (repo_resource_id("a.py", 0), worker_resource_id(0), worker_resource_id(1)),
                demand,
            )

    def test_unordered_candidate_sets_are_rejected(self):
        demand = make_demand("t1", ("a.py",))
        unordered = (Placement(1, 0), Placement(0, 0))
        with pytest.raises(EquivalenceViolation, match="lexicographic"):
            validate_candidate_set(demand, unordered)

    def test_duplicate_candidates_are_rejected(self):
        demand = make_demand("t1", ("a.py",))
        with pytest.raises(EquivalenceViolation, match="duplicate placements"):
            validate_candidate_set(demand, (Placement(0, 0), Placement(0, 0)))


class TestInteractionLift:
    def test_same_workspace_pairs_carry_the_abstract_weight(self):
        left, right = make_demand("t1", ("a.py",)), make_demand("t2", ("b.py",))
        interaction = AbstractInteraction(edges={("a.py", "b.py"): 2.5})
        value = pair_conflict(
            left, Placement(0, 0), right, Placement(0, 1), interaction
        )
        assert value == pytest.approx(2.5)

    def test_cross_workspace_pairs_carry_zero(self):
        left, right = make_demand("t1", ("a.py",)), make_demand("t2", ("b.py",))
        interaction = AbstractInteraction(edges={("a.py", "b.py"): 2.5})
        value = pair_conflict(
            left, Placement(0, 0), right, Placement(1, 0), interaction
        )
        assert value == 0.0

    def test_shared_resources_use_the_collision_weight(self):
        left, right = make_demand("t1", ("a.py",)), make_demand("t2", ("a.py",))
        interaction = AbstractInteraction(collision={"a.py": 4.0})
        assert interaction.pair_weight(left, right) == pytest.approx(4.0)

    def test_asymmetric_weights_are_rejected(self):
        with pytest.raises(ValueError, match="asymmetric"):
            AbstractInteraction(edges={("a.py", "b.py"): 1.0, ("b.py", "a.py"): 2.0})

    def test_negative_weights_are_rejected(self):
        with pytest.raises(ValueError, match="non-negative"):
            AbstractInteraction(edges={("a.py", "b.py"): -1.0})


class TestRoutableConflict:
    def test_two_workspaces_make_an_interacting_pair_fully_routable(self):
        demands = {
            "t1": make_demand("t1", ("a.py",)),
            "t2": make_demand("t2", ("b.py",)),
        }
        interaction = AbstractInteraction(edges={("a.py", "b.py"): 3.0})
        candidates = {
            task: generate_candidates(demand, generation(2, 2))
            for task, demand in demands.items()
        }
        report = routable_conflict(demands, candidates, interaction)
        assert report.x_min == 0.0
        assert report.x_max == pytest.approx(3.0)
        assert report.share == pytest.approx(1.0)
        assert (report.routable_pairs, report.constant_pairs) == (1, 0)

    def test_one_workspace_makes_conflict_unroutable(self):
        demands = {
            "t1": make_demand("t1", ("a.py",)),
            "t2": make_demand("t2", ("b.py",)),
        }
        interaction = AbstractInteraction(edges={("a.py", "b.py"): 3.0})
        candidates = {
            task: generate_candidates(demand, generation(1, 4))
            for task, demand in demands.items()
        }
        report = routable_conflict(demands, candidates, interaction)
        assert report.x_min == report.x_max == pytest.approx(3.0)
        assert report.share == 0.0
        assert (report.routable_pairs, report.constant_pairs) == (0, 1)

    def test_non_interacting_tasks_report_zero_share_without_dividing_by_zero(self):
        demands = {
            "t1": make_demand("t1", ("a.py",)),
            "t2": make_demand("t2", ("b.py",)),
        }
        interaction = AbstractInteraction(default_collision=0.0)
        candidates = {
            task: generate_candidates(demand, generation(2, 2))
            for task, demand in demands.items()
        }
        report = routable_conflict(demands, candidates, interaction)
        assert report.x_max == 0.0
        assert report.share == 0.0

    def test_envelopes_sum_over_every_unordered_pair(self):
        demands = {
            name: make_demand(name, (f"{name}.py",)) for name in ("t1", "t2", "t3")
        }
        interaction = AbstractInteraction(
            edges={
                ("t1.py", "t2.py"): 1.0,
                ("t1.py", "t3.py"): 2.0,
                ("t2.py", "t3.py"): 4.0,
            }
        )
        candidates = {
            task: generate_candidates(demand, generation(2, 1))
            for task, demand in demands.items()
        }
        report = routable_conflict(demands, candidates, interaction)
        assert report.pair_count == 3
        assert report.x_max == pytest.approx(7.0)
        assert report.x_min == 0.0

    @pytest.mark.parametrize(
        ("left", "right", "expected_low", "expected_high"),
        [
            ([Placement(0, 0)], [Placement(0, 7)], 3.0, 3.0),
            ([Placement(0, 0)], [Placement(1, 7)], 0.0, 0.0),
            (
                [Placement(0, worker) for worker in range(64)],
                [Placement(workspace, worker) for workspace in (0, 1) for worker in range(64)],
                0.0,
                3.0,
            ),
        ],
    )
    def test_workspace_predicates_match_candidate_envelopes(
        self, left, right, expected_low, expected_high
    ):
        demands = {
            "t1": make_demand("t1", ("a.py",)),
            "t2": make_demand("t2", ("b.py",)),
        }
        interaction = AbstractInteraction(edges={("a.py", "b.py"): 3.0})
        report = routable_conflict(
            demands,
            {"t1": left, "t2": right},
            interaction,
        )

        assert report.x_min == pytest.approx(expected_low)
        assert report.x_max == pytest.approx(expected_high)
