"""Correctness and guard tests for the compact ILP formulation."""

from __future__ import annotations

from dataclasses import replace
from itertools import product
from math import prod
import os

import pytest

from pact_artifact.coordination import IlpMethod, adapt_legacy, load_parameters
from pact_artifact.coordination.protocol import iter_protocol_cells, load_runtime_protocol
from pact_artifact.coordination.contracts import CoordinationInstance
from pact_artifact.coordination.methods.ilp import _balanced_worker_positions
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH
from pact_artifact.game import Allocation, CandidateSet, ResourceId, system_cost



def make_manifest(
    task_count: int = 3,
    workspaces: int = 2,
    workers: int = 2,
    edge_weight: float = 0.5,
    collision_weight: float = 2.0,
):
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
            edges=(
                {("pkg/mod_0.py", "pkg/mod_1.py"): edge_weight}
                if edge_weight > 0
                else {}
            ),
            collision={"pkg/shared.py": collision_weight},
            default_collision=1.0,
        ),
        interaction_provenance="test",
        seed=17,
        notes={"evidence_class": "builder_smoke"},
    )


def _config() -> dict[str, object]:
    return {
        "backend": "highs",
        "solver_time_limit_seconds": 30.0,
        "process_time_limit_seconds": 45.0,
        "threads": 1,
        "logical_solver_seed": 17,
        "clp_seed": 19,
        "cbc_seed": 23,
        "relative_gap": 0.0,
    }


def _symmetry_reduced_exhaustive(instance):
    """Exhaustively enumerate workspace choices after quotienting worker symmetry."""
    agents = instance.initial_allocation.agents
    worker_values = {
        resource.value
        for agent in agents
        for bundle in instance.candidates[agent].bundles
        for resource in bundle
        if resource.value.startswith("validation_worker[")
    }
    worker_count = len(worker_values)
    per_agent = []
    for agent_index, agent in enumerate(agents):
        worker = f"validation_worker[{agent_index % worker_count}]"
        choices = []
        for bundle in instance.candidates[agent].bundles:
            values = {resource.value for resource in bundle}
            if worker not in values:
                continue
            workspace = next(
                int(value.rsplit("@w", 1)[1])
                for value in values
                if value.startswith("repo:")
            )
            choices.append((workspace, bundle))
        per_agent.append(tuple(sorted(choices)))
    best = None
    for choice in product(*per_agent):
        allocation = Allocation({agent: selected[1] for agent, selected in zip(agents, choice)})
        cost = system_cost(
            allocation, instance.graph, instance.delays, instance.game_config.gamma
        )
        if best is None or cost < best[1] - 1e-12:
            best = (allocation, cost)
    return best


def test_runtime_confirmatory_v3_uses_one_ilp_cell_and_full_other_grid():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v3.yaml")
    cells = list(iter_protocol_cells(protocol, episode_id="synthetic-episode"))
    ilp_cells = [cell for cell in cells if cell.method_id == "ilp"]
    other_cells = [cell for cell in cells if cell.method_id != "ilp"]
    assert len(cells) == 973
    assert len(ilp_cells) == 1
    assert ilp_cells[0].gamma == protocol.primary_gamma
    assert len(other_cells) == 9 * len(protocol.gamma_sweep) * 6 * 6


def test_runtime_confirmatory_v4_keeps_one_ilp_cell_and_full_other_grid():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v4.yaml")
    cells = list(iter_protocol_cells(protocol, episode_id="synthetic-episode"))
    ilp_cells = [cell for cell in cells if cell.method_id == "ilp"]
    other_cells = [cell for cell in cells if cell.method_id != "ilp"]
    assert len(cells) == 973
    assert len(ilp_cells) == 1
    assert ilp_cells[0].gamma == protocol.primary_gamma
    assert len(other_cells) == 9 * len(protocol.gamma_sweep) * 6 * 6


@pytest.mark.parametrize("task_count,workspaces,workers", list(product((2, 3, 4), (1, 2, 4), (1, 2, 4, 8))))
@pytest.mark.parametrize("gamma", (0.25, 1.0, 4.0))
@pytest.mark.skipif(
    os.environ.get("PACT_RUN_ILP_GRID") != "1",
    reason="the complete exhaustive correctness grid is opt-in because N=4,W=4,V=8 enumerates 1,048,576 allocations",
)
def test_compact_equals_full_and_exhaustive(
    task_count: int, workspaces: int, workers: int, gamma: float
):
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH, gamma=gamma)
    instance = adapt_legacy(
        make_manifest(
            task_count=task_count,
            workspaces=workspaces,
            workers=workers,
            # The complete full formulation has one z variable per candidate pair;
            # use the zero-collision member of the required varied-collision grid for
            # its 1,048,576-pair stress cell while the compact model remains exact.
            collision_weight=(0.0 if (task_count, workspaces, workers) == (4, 4, 8) else 2.0),
        ),
        parameters,
    ).instance
    compact = IlpMethod(formulation="compact")._solve_with_pulp(
        instance, _config(), compact_mode=True
    )
    full = IlpMethod(formulation="full")._solve_with_pulp(
        instance, _config(), compact_mode=False
    )
    total_candidates = prod(
        len(instance.candidates[agent]) for agent in instance.initial_allocation.agents
    )
    if total_candidates > 100_000:
        exhaustive = _symmetry_reduced_exhaustive(instance)
    else:
        exhaustive = __import__(
            "pact_artifact.coordination.methods.ilp", fromlist=["enumerate_optimum"]
        ).enumerate_optimum(instance, limit=10_000_000)
    assert compact is not None and full is not None and exhaustive is not None
    compact_allocation, compact_report = compact
    full_allocation, full_report = full
    _, exhaustive_cost = exhaustive
    assert compact_report.status == full_report.status == "optimal"
    assert compact_report.optimality_proven is True
    assert full_report.optimality_proven is True
    assert compact_report.objective == pytest.approx(exhaustive_cost, abs=1e-8)
    assert full_report.objective == pytest.approx(exhaustive_cost, abs=1e-8)
    assert compact_report.objective == pytest.approx(full_report.objective, abs=1e-8)
    assert system_cost(compact_allocation, instance.graph, instance.delays, gamma) == pytest.approx(
        compact_report.objective, abs=1e-8
    )
    assert system_cost(full_allocation, instance.graph, instance.delays, gamma) == pytest.approx(
        full_report.objective, abs=1e-8
    )
    assert all(
        compact_allocation.bundle_of(agent) in instance.candidates[agent].bundles
        for agent in compact_allocation.agents
    )
    assert all(
        full_allocation.bundle_of(agent) in instance.candidates[agent].bundles
        for agent in full_allocation.agents
    )
    assert compact_report.formulation == "compact"
    assert full_report.formulation == "full"


@pytest.mark.parametrize("task_count,workspaces,workers", list(product((2, 3, 4), (1, 2), (1, 2))))
@pytest.mark.parametrize(
    "edge_weight,collision_weight",
    ((0.0, 0.0), (0.5, 1.0), (0.5, 2.0)),
)
def test_compact_full_exhaustive_varied_density_and_collisions(
    task_count, workspaces, workers, edge_weight, collision_weight
):
    gamma = 1.0
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH, gamma=gamma)
    instance = adapt_legacy(
        make_manifest(
            task_count=task_count,
            workspaces=workspaces,
            workers=workers,
            edge_weight=edge_weight,
            collision_weight=collision_weight,
        ),
        parameters,
    ).instance
    compact_allocation, compact_report = IlpMethod(formulation="compact")._solve_with_pulp(
        instance, _config(), compact_mode=True
    )
    full_allocation, full_report = IlpMethod(formulation="full")._solve_with_pulp(
        instance, _config(), compact_mode=False
    )
    exhaustive = __import__(
        "pact_artifact.coordination.methods.ilp", fromlist=["enumerate_optimum"]
    ).enumerate_optimum(instance, limit=10_000_000)
    assert exhaustive is not None
    _, exhaustive_cost = exhaustive
    assert compact_report.status == full_report.status == "optimal"
    assert compact_report.optimality_proven and full_report.optimality_proven
    assert compact_report.objective == pytest.approx(exhaustive_cost, abs=1e-8)
    assert full_report.objective == pytest.approx(exhaustive_cost, abs=1e-8)
    compact_cost = system_cost(compact_allocation, instance.graph, instance.delays, gamma)
    full_cost = system_cost(full_allocation, instance.graph, instance.delays, gamma)
    assert compact_cost == pytest.approx(compact_report.objective, abs=1e-8)
    assert full_cost == pytest.approx(full_report.objective, abs=1e-8)
    assert compact_cost - compact_report.objective == pytest.approx(0.0, abs=1e-8)
    assert full_cost - full_report.objective == pytest.approx(0.0, abs=1e-8)


@pytest.mark.parametrize(
    "task_count,workspaces,workers,gamma",
    ((2, 1, 1, 0.25), (3, 2, 2, 1.0), (4, 2, 4, 4.0)),
)
def test_compact_representative_exhaustive_cells(task_count, workspaces, workers, gamma):
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH, gamma=gamma)
    instance = adapt_legacy(
        make_manifest(task_count=task_count, workspaces=workspaces, workers=workers),
        parameters,
    ).instance
    compact_allocation, compact_report = IlpMethod(formulation="compact")._solve_with_pulp(
        instance, _config(), compact_mode=True
    )
    _, exhaustive_cost = __import__(
        "pact_artifact.coordination.methods.ilp", fromlist=["enumerate_optimum"]
    ).enumerate_optimum(instance, limit=10_000_000)
    assert compact_report.status == "optimal"
    assert compact_report.optimality_proven is True
    assert compact_report.objective == pytest.approx(exhaustive_cost, abs=1e-8)
    assert system_cost(compact_allocation, instance.graph, instance.delays, gamma) == pytest.approx(
        exhaustive_cost, abs=1e-8
    )


def test_compact_guards_reject_incomplete_workspace_worker_product():
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH)
    instance = adapt_legacy(make_manifest(2, 2, 2), parameters).instance
    candidates = dict(instance.candidates)
    agent = instance.initial_allocation.agents[-1]
    candidates[agent] = CandidateSet(candidates[agent].bundles[:-1])
    broken = replace(instance, candidates=candidates)
    with pytest.raises(ValueError, match="complete workspace-by-worker product"):
        _balanced_worker_positions(broken)


def test_compact_guards_reject_task_dependent_worker_eligibility():
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH)
    instance = adapt_legacy(make_manifest(2, 2, 2), parameters).instance
    candidates = dict(instance.candidates)
    agent = instance.initial_allocation.agents[-1]
    candidates[agent] = CandidateSet(
        bundle for bundle in candidates[agent] if "validation_worker[1]" not in {r.value for r in bundle}
    )
    broken = replace(instance, candidates=candidates)
    with pytest.raises(ValueError, match="same validation-worker set"):
        _balanced_worker_positions(broken)


class _EdgeGraph:
    def __init__(self, base, worker: ResourceId):
        self.base = base
        self.worker = worker

    def neighbors(self, resource):
        if resource == self.worker:
            return (ResourceId("repo:pkg/mod_0.py@w0"),)
        return self.base.neighbors(resource)

    def weight(self, left, right):
        if left == self.worker or right == self.worker:
            return 1.0
        return self.base.weight(left, right)

    def collision_weight(self, resource):
        return self.base.collision_weight(resource)


class _DifferentDelayClass:
    def __init__(self, base):
        self.base = base

    def delay(self, resource, occupancy):
        return self.base.delay(resource, occupancy)

    def classify(self, resource):
        return resource.value


def test_compact_guards_reject_worker_interaction_edges_and_delay_classes():
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH)
    instance = adapt_legacy(make_manifest(2, 2, 2), parameters).instance
    worker = ResourceId("validation_worker[0]")
    with pytest.raises(ValueError, match="zero worker-interaction edges"):
        _balanced_worker_positions(replace(instance, graph=_EdgeGraph(instance.graph, worker)))
    with pytest.raises(ValueError, match="one worker delay class"):
        _balanced_worker_positions(replace(instance, delays=_DifferentDelayClass(instance.delays)))
