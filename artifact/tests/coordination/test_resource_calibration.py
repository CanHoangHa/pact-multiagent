from __future__ import annotations

import json
import os
import sys
from dataclasses import replace

import pytest

from pact_artifact.coordination import (
    ResourceContract,
    ResourceProfile,
    build_calibration_plan,
)
from pact_artifact.coordination.calibration import (
    CalibrationObservation,
    CalibrationCell,
    CalibrationOutcome,
    CalibrationRegime,
    admission_failures,
    classify_calibration_outcome,
    run_calibration_command,
    validate_calibration_admission,
)
from pact_artifact.coordination import calibration as calibration_module
from pact_artifact.coordination.calibration_fixtures import (
    FIXTURE_VERSION,
    execute_calibration_fixture,
    fixture_identity,
    fixture_metadata,
)
from pact_artifact.coordination.telemetry import (
    ResourceSnapshot,
    TelemetrySample,
    apply_resource_snapshot_deltas,
)


def _one_cell_plan():
    return type(build_calibration_plan(outer_workers=(1,)))(
        cells=(
            CalibrationCell(
                regime=CalibrationRegime.ORDINARY_SMALL,
                outer_workers=1,
                fixture="synthetic",
                method="independent_choice",
            ),
        ),
    )


def test_screen_plan_is_deterministic_and_bounded():
    first = build_calibration_plan()
    second = build_calibration_plan()
    assert first.to_payload() == second.to_payload()
    assert len(first.cells) == 12
    assert {cell.outer_workers for cell in first.cells} == {1, 2, 4}
    assert [cell.outer_workers for cell in first.cells[:4]] == [1, 1, 1, 1]
    assert [cell.outer_workers for cell in first.cells[4:8]] == [2, 2, 2, 2]
    assert [cell.outer_workers for cell in first.cells[8:]] == [4, 4, 4, 4]
    assert first.cells[0].scientific_identity == first.cells[4].scientific_identity
    assert first.cells[0].scientific_identity == first.cells[8].scientific_identity
    assert first.cells[0].attempt_identity != first.cells[4].attempt_identity
    assert first.max_blocks <= 30


def test_all_versioned_fixture_regimes_materialize_and_execute(tmp_path):
    plan = build_calibration_plan(outer_workers=(1,))
    assert FIXTURE_VERSION
    for cell in plan.cells:
        metadata = fixture_metadata(cell.fixture)
        assert metadata["fixture_identity"] == fixture_identity(cell.fixture)
        result = execute_calibration_fixture(cell, tmp_path / cell.fixture)
        if (
            os.name == "nt"
            and cell.fixture in {"golden_small", "calibration_trace_io"}
            and result["output_valid"] is False
        ):
            assert "runtime Python identity mismatch" in result["stderr_tail"]
            continue
        assert result["output_valid"] is True
        assert result["scientific_cell_identity"] == cell.scientific_identity
        assert result["fixture_identity"] == metadata["fixture_identity"]
        if cell.fixture == "calibration_ilp":
            assert result["solver_config"]["backend"] == "highs"
            assert result["solver_config"]["threads"] == 1
            assert result["solver_status_canonical"] in {
                "OPTIMAL",
                "FEASIBLE_TIMEOUT",
                "TIMEOUT_NO_SOLUTION",
            }


def _sleeping_calibration_command():
    return (
        sys.executable,
        "-c",
        "import json,time; time.sleep(.20); print(json.dumps({'solver_status':'optimal','output_valid':True}))",
    )


def _without_host_swap(monkeypatch):
    measured_telemetry = calibration_module.collect_telemetry
    measured_snapshot = calibration_module.capture_resource_snapshot
    monkeypatch.setattr(
        calibration_module,
        "collect_telemetry",
        lambda **kwargs: replace(measured_telemetry(**kwargs), swap_bytes=0),
    )
    monkeypatch.setattr(
        calibration_module,
        "capture_resource_snapshot",
        lambda: replace(measured_snapshot(), swap_bytes=0),
    )


@pytest.mark.parametrize("workers", [2, 4])
def test_parallel_calibration_uses_real_overlapping_workers(tmp_path, workers, monkeypatch):
    _without_host_swap(monkeypatch)
    plan = build_calibration_plan(outer_workers=(workers,))
    payload = run_calibration_command(
        plan,
        _sleeping_calibration_command(),
        parallel=True,
        output_root=tmp_path / f"workers-{workers}",
    )
    assert payload["stopped_on_failure"] is False
    assert all(row["status"] == "completed" for row in payload["cells"])
    assert all(row["telemetry"]["effective_worker_count"] == workers for row in payload["cells"])
    cell_dirs = [
        path
        for path in (tmp_path / f"workers-{workers}" / f"workers-{workers}").glob("cell-*")
        if not path.name.endswith(("-workspace", "-tmp"))
    ]
    assert len(cell_dirs) == 4
    assert all(
        (path.parent / f"{path.name}-workspace").is_dir()
        and (path.parent / f"{path.name}-tmp").is_dir()
        for path in cell_dirs
    )
    assert all(
        row["telemetry_scope"] == "cell_process_plus_condition_container"
        and row["telemetry"]["container_memory_peak_bytes"] is None
        and "container_memory_peak_bytes_unavailable_reason" in row["telemetry"]
        for row in payload["cells"]
    )
    assert payload["conditions"][0]["telemetry_scope"] == "condition_container"


def test_reference_and_non_calibration_parallel_admission_are_closed():
    with pytest.raises(ValueError, match="REFERENCE"):
        build_calibration_plan(outer_workers=(2,), profile=ResourceProfile.REFERENCE)
    with pytest.raises(ValueError, match="REFERENCE"):
        ResourceContract.reference_unfrozen().for_outer_workers(2)
    validate_calibration_admission(ResourceContract.portable(), explicit_calibration_mode=True)
    with pytest.raises(ValueError, match="requires explicit calibration mode"):
        validate_calibration_admission(
            ResourceContract.portable(outer_workers=2), explicit_calibration_mode=False
        )


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal outcome")
def test_parallel_abnormal_worker_fails_closed(tmp_path):
    plan = build_calibration_plan(outer_workers=(2,))
    payload = run_calibration_command(
        plan,
        (sys.executable, "-c", "import os,signal; os.kill(os.getpid(), signal.SIGTERM)"),
        parallel=True,
        output_root=tmp_path / "abnormal",
    )
    assert payload["stopped_on_failure"] is True
    assert payload["completed_cells"] == 4
    assert all(row["admission_failures"] for row in payload["cells"])


def test_reference_never_selects_parallel_workers():
    contract = ResourceContract.reference_unfrozen()
    validate_calibration_admission(contract, explicit_calibration_mode=True)
    assert contract.outer_workers == 1


def test_admission_hooks_stop_on_invalid_output_and_solver_degradation():
    plan = build_calibration_plan(outer_workers=(1,))
    observation = CalibrationObservation(
        cell=plan.cells[0],
        status="completed",
        outcome_class=CalibrationOutcome.COMPLETED.value,
        output_valid=False,
        solver_status="timeout",
        worker_contamination=True,
    )
    assert admission_failures(observation) == (
        "invalid_output",
        "worker_contamination",
        "solver_status_degradation",
    )


def test_executed_cell_emits_telemetry_and_bound_identities(monkeypatch):
    _without_host_swap(monkeypatch)
    plan = _one_cell_plan()
    payload = run_calibration_command(
        plan,
        (
            sys.executable,
            "-c",
            "import json; print(json.dumps({'solver_status': 'optimal', 'output_valid': True}))",
        ),
    )
    row = payload["cells"][0]
    assert row["status"] == "completed"
    assert row["telemetry"]["telemetry_contract_version"]
    assert row["telemetry"]["effective_worker_count"] == 1
    assert row["solver_status"] == "optimal"
    assert row["configuration_identity"]
    assert row["attempt_identity"]
    assert row["attempt_identity"] == plan.cells[0].attempt_identity
    assert row["resource_contract_identity"]
    assert row["telemetry_identity"]
    assert row["observation_identity"]
    assert row["admission_failures"] == []


@pytest.mark.parametrize(
    ("returncode", "expected"),
    [
        (3, CalibrationOutcome.COMMAND_FAILURE),
        (-15, CalibrationOutcome.SIGNAL_TERMINATED),
        (-9, CalibrationOutcome.SIGNAL_TERMINATED),
    ],
)
def test_abnormal_process_outcomes_fail_closed(returncode, expected):
    outcome = classify_calibration_outcome(
        returncode=returncode,
        process_timed_out=False,
        solver_status=None,
        telemetry=TelemetrySample(oom_events=0, oom_kill_events=0),
    )
    assert outcome is expected
    observation = CalibrationObservation(
        cell=_one_cell_plan().cells[0],
        status="failed",
        outcome_class=outcome.value,
    )
    assert admission_failures(observation)


def test_attributable_oom_delta_is_distinct_from_historical_counter():
    before = ResourceSnapshot(oom_events=7, oom_kill_events=4, resource_limit_events=2)
    after = ResourceSnapshot(oom_events=7, oom_kill_events=4, resource_limit_events=2)
    historical = apply_resource_snapshot_deltas(
        TelemetrySample(), before, after
    )
    assert historical.oom_events == 0
    assert historical.oom_kill_events == 0
    assert "oom" not in admission_failures(
        CalibrationObservation(
            cell=_one_cell_plan().cells[0],
            status="completed",
            outcome_class=CalibrationOutcome.COMPLETED.value,
            telemetry=historical,
        )
    )

    attributable = apply_resource_snapshot_deltas(
        TelemetrySample(),
        before,
        ResourceSnapshot(oom_events=8, oom_kill_events=5, resource_limit_events=2),
    )
    assert attributable.oom_events == 1
    assert attributable.oom_kill_events == 1
    assert "oom" in admission_failures(
        CalibrationObservation(
            cell=_one_cell_plan().cells[0],
            status="failed",
            outcome_class=CalibrationOutcome.OOM.value,
            telemetry=attributable,
        )
    )


def test_process_timeout_and_solver_timeout_remain_distinct():
    assert classify_calibration_outcome(
        returncode=-15,
        process_timed_out=True,
        solver_status=None,
        telemetry=TelemetrySample(oom_events=0, resource_limit_events=0),
    ) is CalibrationOutcome.PROCESS_TIMEOUT
    assert classify_calibration_outcome(
        returncode=0,
        process_timed_out=False,
        solver_status="timeout",
        telemetry=TelemetrySample(oom_events=0, resource_limit_events=0),
    ) is CalibrationOutcome.SOLVER_TIMEOUT


def test_executed_process_timeout_fails_closed():
    payload = run_calibration_command(
        _one_cell_plan(),
        (sys.executable, "-c", "import time; time.sleep(0.2)"),
        timeout_seconds=0.03,
    )
    row = payload["cells"][0]
    assert row["outcome_class"] == CalibrationOutcome.PROCESS_TIMEOUT.value
    assert "process_timeout" in row["admission_failures"]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("raise SystemExit(3)", CalibrationOutcome.COMMAND_FAILURE),
        ("import os,signal; os.kill(os.getpid(), signal.SIGTERM)", CalibrationOutcome.SIGNAL_TERMINATED),
        ("import os,signal; os.kill(os.getpid(), signal.SIGKILL)", CalibrationOutcome.SIGNAL_TERMINATED),
    ],
)
@pytest.mark.skipif(os.name == "nt", reason="POSIX signal outcome")
def test_executed_abnormal_commands_are_not_success(code, expected):
    payload = run_calibration_command(
        _one_cell_plan(), (sys.executable, "-c", code)
    )
    row = payload["cells"][0]
    assert row["outcome_class"] == expected.value
    assert row["admission_failures"]
