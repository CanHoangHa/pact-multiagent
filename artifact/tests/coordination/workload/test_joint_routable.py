from __future__ import annotations

import pytest

from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    generate_candidates,
    routable_conflict,
)
from pact_artifact.coordination.workload.joint_routable import (
    EXACT_ENUMERATION_LIMIT,
    joint_routable_conflict,
)


def demand(task_id: str) -> TaskDemand:
    return TaskDemand(
        task_id=task_id, granularity="file", repo_resources=(f"{task_id}.py",)
    )


def candidates(demands, workspaces: int = 2, workers: int = 1):
    generation = CandidateGeneration(
        generator="uniform_workspace_worker_product",
        generator_version=1,
        topology=ReplicaTopology(
            workspace_replicas=workspaces, validation_workers=workers
        ),
    )
    return {task: generate_candidates(value, generation) for task, value in demands.items()}


class TestJointRoutable:
    def test_two_tasks_two_workspaces_separate_completely(self):
        demands = {name: demand(name) for name in ("t1", "t2")}
        interaction = AbstractInteraction(edges={("t1.py", "t2.py"): 4.0})
        report = joint_routable_conflict(demands, candidates(demands), interaction)
        assert report.status == "exact"
        assert report.x_max == pytest.approx(4.0)
        assert report.x_joint_min == 0.0
        assert report.share == pytest.approx(1.0)

    def test_three_mutually_interacting_tasks_cannot_all_separate(self):
        """The case the frozen pairwise envelope cannot see.

        A triangle over two workspaces always leaves one edge inside a workspace, so the
        jointly achievable minimum is positive while the pairwise envelope reports zero.
        """

        demands = {name: demand(name) for name in ("t1", "t2", "t3")}
        interaction = AbstractInteraction(
            edges={
                ("t1.py", "t2.py"): 1.0,
                ("t1.py", "t3.py"): 1.0,
                ("t2.py", "t3.py"): 1.0,
            }
        )
        placements = candidates(demands)

        pairwise = routable_conflict(demands, placements, interaction)
        joint = joint_routable_conflict(demands, placements, interaction)

        assert pairwise.x_min == 0.0
        assert pairwise.share == pytest.approx(1.0)
        assert joint.x_joint_min == pytest.approx(1.0)
        assert joint.share == pytest.approx(2.0 / 3.0)

    def test_single_workspace_makes_nothing_routable(self):
        demands = {name: demand(name) for name in ("t1", "t2")}
        interaction = AbstractInteraction(edges={("t1.py", "t2.py"): 4.0})
        report = joint_routable_conflict(
            demands, candidates(demands, workspaces=1, workers=4), interaction
        )
        assert report.x_joint_min == pytest.approx(report.x_max)
        assert report.share == 0.0

    def test_non_interacting_tasks_report_zero_without_dividing_by_zero(self):
        demands = {name: demand(name) for name in ("t1", "t2")}
        interaction = AbstractInteraction(default_collision=0.0)
        report = joint_routable_conflict(demands, candidates(demands), interaction)
        assert report.x_max == 0.0
        assert report.share == 0.0

    def test_larger_instances_fall_back_to_a_reported_bound(self):
        names = [f"t{index}" for index in range(24)]
        demands = {name: demand(name) for name in names}
        interaction = AbstractInteraction(
            edges={
                (f"{left}.py", f"{right}.py"): 1.0
                for index, left in enumerate(names)
                for right in names[index + 1 :]
            }
        )
        placements = candidates(demands)
        assert 2 ** len(names) > EXACT_ENUMERATION_LIMIT
        report = joint_routable_conflict(demands, placements, interaction)
        assert report.status == "heuristic_upper_bound"
        # A complete graph split evenly over two workspaces leaves 2 * C(12, 2) = 132
        # edges inside workspaces out of C(24, 2) = 276.
        assert report.x_joint_min == pytest.approx(132.0)
        assert report.x_max == pytest.approx(276.0)

    def test_exact_and_heuristic_agree_on_a_medium_instance(self):
        names = [f"t{index}" for index in range(8)]
        demands = {name: demand(name) for name in names}
        interaction = AbstractInteraction(
            edges={
                (f"{left}.py", f"{right}.py"): float(index + 1)
                for index, left in enumerate(names)
                for right in names[index + 1 :]
            }
        )
        report = joint_routable_conflict(demands, candidates(demands), interaction)
        assert report.status == "exact"
        assert 0.0 < report.share < 1.0
