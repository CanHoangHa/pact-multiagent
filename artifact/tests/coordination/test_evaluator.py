from __future__ import annotations

import csv

from pact_artifact.coordination import adapt_legacy, load_parameters, rows_to_csv
from pact_artifact.coordination.evaluator import (
    EPISODE_COLUMNS,
    _solver_metadata_fields,
    exact_reference_exclusion_reason,
    evaluate_trace,
    is_exact_reference_eligible,
)
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH
from pact_artifact.coordination.trace import JsonlTraceWriter, RunIdentity
from pact_artifact.coordination.trace.schema import TRACE_SCHEMA_VERSION
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from pact_artifact.coordination.runner import action_id


SOLVER_METADATA_KEYS = {
    "solver_status",
    "solver_status_canonical",
    "solver_backend",
    "solver_backend_version",
    "solver_pulp_version",
    "solver_highspy_distribution_version",
    "solver_highs_library_version",
    "solver_highspy_native_path",
    "solver_highspy_native_sha256",
    "solver_pulp_distribution_version",
    "solver_pulp_module_version",
    "solver_cbc_path",
    "solver_cbc_sha256",
    "solver_cbc_executable_version",
    "solver_cbc_executable_path",
    "solver_cbc_executable_sha256",
    "solver_identity_checksum",
    "solver_identity_status",
    "solver_identity_error",
    "solver_runtime_seconds",
    "solver_process_wall_clock_seconds",
    "solver_process_gone",
    "solver_termination_source",
    "solver_raw_status",
    "solver_solution_status",
    "solver_is_exact",
    "solver_allocation_is_reportable",
    "solver_solution_verified",
    "solver_optimality_proven",
    "solver_logical_seed",
    "solver_clp_seed",
    "solver_cbc_seed",
    "solver_threads",
    "solver_time_limit_seconds",
    "solver_process_time_limit_seconds",
    "solver_relative_gap",
    "solver_objective",
    "solver_best_bound",
    "solver_gap",
}


def test_solver_termination_metadata_is_carried_to_episode_row_fields():
    metadata = {key: f"value:{key}" for key in SOLVER_METADATA_KEYS}

    fields = _solver_metadata_fields(metadata)

    assert set(fields) == SOLVER_METADATA_KEYS
    assert fields == metadata
    assert SOLVER_METADATA_KEYS <= set(EPISODE_COLUMNS)


def test_only_verified_optimal_solver_rows_are_exact_references():
    assert is_exact_reference_eligible(
        {
            "solver_status": "optimal",
            "solver_solution_verified": True,
            "solver_optimality_proven": True,
            "solver_allocation_is_reportable": True,
            "solver_process_gone": True,
        }
    ) is True


def test_exact_reference_requires_every_safety_gate():
    complete = {
        "solver_status": "optimal",
        "solver_solution_verified": True,
        "solver_optimality_proven": True,
        "solver_allocation_is_reportable": True,
        "solver_process_gone": True,
    }
    for missing in complete:
        row = {key: value for key, value in complete.items() if key != missing}
        assert is_exact_reference_eligible(row) is False


def test_timeout_without_incumbent_and_supervisor_error_have_explicit_reasons():
    assert exact_reference_exclusion_reason(
        {
            "solver_status": "timed_out",
            "solver_solution_verified": False,
            "solver_process_gone": True,
        }
    ) == "timeout_without_verified_incumbent"
    assert exact_reference_exclusion_reason(
        {
            "solver_status": "error",
            "solver_termination_source": "process_supervisor",
            "solver_process_gone": False,
        }
    ) == "solver_supervisor_error"


def test_evaluator_schema_reserves_solver_and_protocol_provenance_columns():
    assert {
        "solver_solution_status",
        "solver_identity_checksum",
        "runtime_protocol_version",
        "protocol_checksum",
        "seed_namespace",
        "seed_slot",
        "activation_order_checksum",
        "repetition_index",
        "construction_seed",
        "construction_activation_order_checksum",
        "method_registry_checksum",
        "cell_plan_id",
        "cell_plan_family",
        "cell_plan_checksum",
        "bundle_checksum",
        "manifest_list_checksum",
        "bundle_generation_revision",
        "execution_revision",
        "repo_tree_checksum",
        "analysis_revision",
        "execution_image",
        "package_lock_checksum",
        "package_set_checksum",
        "python_version",
        "solver_identity_checksum",
    } <= set(EPISODE_COLUMNS)


def test_timeout_incumbent_remains_reportable_but_is_not_exact():
    row = {
        "solver_status": "timed_out",
        "solver_solution_verified": True,
        "solver_allocation_is_reportable": True,
    }
    assert is_exact_reference_eligible(row) is False
    assert exact_reference_exclusion_reason(row) == "timeout_incumbent_not_exact"


def test_v5_verified_optimal_rows_above_exact_reference_limit_are_not_exact():
    row = {
        "runtime_protocol_version": "runtime-confirmatory-v5",
        "task_count": 17,
        "solver_status": "optimal",
        "solver_solution_verified": True,
        "solver_optimality_proven": True,
        "solver_allocation_is_reportable": True,
        "solver_process_gone": True,
    }

    assert exact_reference_exclusion_reason(row) == "budgeted_n_gt_16_not_exact"
    assert is_exact_reference_eligible(row) is False


def test_no_solution_and_unavailable_have_explicit_exclusion_reasons():
    assert exact_reference_exclusion_reason(
        {"solver_status": "timed_out", "solver_solution_verified": False}
    ) == "timeout_without_verified_incumbent"
    assert exact_reference_exclusion_reason(
        {"solver_status": "unavailable"}
    ) == "solver_unavailable"


def test_evaluate_trace_carries_solver_metadata_into_episode_row_and_csv(tmp_path):
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH)
    manifest = build_manifest(
        episode_id="ep-evaluator-metadata",
        repository="example/repo",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-0",
                granularity="file",
                repo_resources=("pkg/mod.py",),
                required_tests=("tests/test_mod.py::case",),
            ),
        ),
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
        ),
        interaction=AbstractInteraction(edges={}, collision={}, default_collision=1.0),
        interaction_provenance="synthetic-test",
        seed=17,
        parameters_file_checksum=parameters.file_checksum,
        notes={"evidence_class": "synthetic_test"},
    )
    episode = adapt_legacy(manifest, parameters)
    task = manifest.tasks[0]
    placement = task.placements[0]
    resources = placement.resources(task.demand)

    solver_metadata = {
        "solver_status": "optimal",
        "solver_status_canonical": "OPTIMAL",
        "solver_backend": "cbc",
        "solver_backend_version": "2.10.3",
        "solver_pulp_version": "3.2.1",
        "solver_pulp_distribution_version": "3.2.1",
        "solver_pulp_module_version": "3.2.1",
        "solver_cbc_path": "C:/solver/cbc.exe",
        "solver_cbc_sha256": "1" * 64,
        "solver_cbc_executable_version": "2.10.3",
        "solver_cbc_executable_path": "C:/solver/cbc.exe",
        "solver_cbc_executable_sha256": "1" * 64,
        "solver_identity_checksum": "2" * 64,
        "solver_identity_status": "verified",
        "solver_identity_error": None,
        "solver_runtime_seconds": 0.125,
        "solver_process_wall_clock_seconds": 0.15,
        "solver_process_gone": True,
        "solver_termination_source": "solver",
        "solver_raw_status": "Optimal",
        "solver_solution_status": 1,
        "solver_is_exact": True,
        "solver_allocation_is_reportable": True,
        "solver_solution_verified": True,
        "solver_optimality_proven": True,
        "solver_logical_seed": 17,
        "solver_clp_seed": 101,
        "solver_cbc_seed": 202,
        "solver_threads": 1,
        "solver_time_limit_seconds": 1.0,
        "solver_process_time_limit_seconds": 2.0,
        "solver_relative_gap": 0.0,
        "solver_objective": 1.0,
        "solver_best_bound": 1.0,
        "solver_gap": 0.0,
    }

    trace_path = tmp_path / "events.jsonl"
    identity = RunIdentity(
        run_id="run-evaluator-metadata",
        episode_id=manifest.episode_id,
        method="ilp",
        seed=17,
        manifest_checksum=manifest.checksum(),
        parameters_checksum=parameters.checksum,
    )
    with JsonlTraceWriter(trace_path, identity=identity) as sink:
        sink.emit(
            "episode_started",
            metadata={
                "task_count": 1,
                "manifest_checksum": manifest.checksum(),
                "parameters_checksum": parameters.checksum,
            },
        )
        sink.emit(
            "placement_committed",
            task_id=task.demand.task_id,
            action_id=action_id(placement),
            resources=resources,
            metadata={
                "decision_index": 0,
                "workspace_id": placement.workspace_id,
                "worker_id": placement.worker_id,
                "final": True,
            },
        )
        sink.emit(
            "method_terminated",
            metadata={
                "decisions": 1,
                "termination": "completed",
                **solver_metadata,
            },
        )
        sink.emit(
            "episode_finished",
            metadata={"status": "completed", "committed_tasks": 1},
        )

    row = evaluate_trace(trace_path, episode)
    row_dict = row.as_dict()
    for key, expected in solver_metadata.items():
        assert getattr(row, key) == expected
        assert row_dict[key] == expected

    csv_path = rows_to_csv([row_dict], tmp_path / "episode.csv")
    with csv_path.open(newline="", encoding="utf-8") as stream:
        csv_row = next(csv.DictReader(stream))
    for key, expected in solver_metadata.items():
        assert csv_row[key] == ("" if expected is None else str(expected))


def test_evaluate_trace_applies_v5_exact_reference_limit_to_episode_row(tmp_path):
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH)
    demands = tuple(
        TaskDemand(
            task_id=f"task-{index}",
            granularity="file",
            repo_resources=(f"pkg/mod_{index}.py",),
            required_tests=(f"tests/test_mod_{index}.py::case",),
        )
        for index in range(17)
    )
    manifest = build_manifest(
        episode_id="ep-evaluator-v5-limit",
        repository="example/repo",
        revision="0" * 40,
        demands=demands,
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
        ),
        interaction=AbstractInteraction(edges={}, collision={}, default_collision=1.0),
        interaction_provenance="synthetic-test",
        seed=17,
        parameters_file_checksum=parameters.file_checksum,
        notes={"evidence_class": "synthetic_test"},
    )
    episode = adapt_legacy(manifest, parameters)
    identity = RunIdentity(
        run_id="run-evaluator-v5-limit",
        episode_id=manifest.episode_id,
        method="ilp",
        seed=17,
        manifest_checksum=manifest.checksum(),
        parameters_checksum=parameters.checksum,
        seed_namespace="pact/runtime/confirmatory-v5",
        seed_slot=0,
        activation_order_checksum="a" * 64,
        runtime_protocol_version="runtime-confirmatory-v5",
        protocol_checksum="b" * 64,
        repetition_index=0,
        construction_seed=manifest.seed,
        construction_activation_order_checksum="c" * 64,
        trace_schema_version=TRACE_SCHEMA_VERSION,
        method_registry_checksum="d" * 64,
        cell_plan_id="primary-v5",
        cell_plan_family="primary_gamma",
        cell_plan_checksum="e" * 64,
        bundle_checksum="f" * 64,
        manifest_list_checksum="0" * 64,
        bundle_generation_revision="bundle-r1",
        execution_revision="execution-r1",
        repo_tree_checksum="1" * 64,
        analysis_revision="analysis-r1",
        execution_image="image-r1",
        package_lock_checksum="2" * 64,
        package_set_checksum="3" * 64,
        python_implementation="cpython",
        python_version="3.14.4",
        solver_identity_checksum="4" * 64,
        inference_class="confirmatory",
    )
    trace_path = tmp_path / "events-v5.jsonl"
    with JsonlTraceWriter(trace_path, identity=identity) as sink:
        sink.emit(
            "episode_started",
            metadata={
                "task_count": 17,
                "manifest_checksum": manifest.checksum(),
                "parameters_checksum": parameters.checksum,
            },
        )
        for index, task in enumerate(manifest.tasks):
            placement = task.placements[0]
            sink.emit(
                "placement_committed",
                task_id=task.demand.task_id,
                action_id=action_id(placement),
                resources=placement.resources(task.demand),
                metadata={
                    "decision_index": index,
                    "workspace_id": placement.workspace_id,
                    "worker_id": placement.worker_id,
                    "final": True,
                },
            )
        sink.emit(
            "method_terminated",
            metadata={
                "decisions": 17,
                "termination": "completed",
                "solver_status": "optimal",
                "solver_solution_verified": True,
                "solver_optimality_proven": True,
                "solver_allocation_is_reportable": True,
                "solver_process_gone": True,
            },
        )
        sink.emit(
            "episode_finished",
            metadata={"status": "completed", "committed_tasks": 17},
        )

    row = evaluate_trace(trace_path, episode)
    assert row.inference_class == "confirmatory"
    assert row.selection_identity_sha256 == ""
    assert row.selection_lock_checksum == ""

    assert row.exact_reference_exclusion_reason == "budgeted_n_gt_16_not_exact"
