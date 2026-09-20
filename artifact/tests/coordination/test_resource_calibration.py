from __future__ import annotations

import json
import os
import signal
import sys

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
    assert first.max_blocks <= 30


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


def test_executed_cell_emits_telemetry_and_bound_identities():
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
    assert row["resource_contract_identity"]
    assert row["telemetry_identity"]
    assert row["observation_identity"]
    assert row["admission_failures"] == []


@pytest.mark.parametrize(
    ("returncode", "expected"),
    [
        (3, CalibrationOutcome.COMMAND_FAILURE),
        (-signal.SIGTERM, CalibrationOutcome.SIGNAL_TERMINATED),
        (-signal.SIGKILL, CalibrationOutcome.SIGNAL_TERMINATED),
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
        returncode=-signal.SIGTERM,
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
def test_executed_abnormal_commands_are_not_success(code, expected):
    payload = run_calibration_command(
        _one_cell_plan(), (sys.executable, "-c", code)
    )
    row = payload["cells"][0]
    assert row["outcome_class"] == expected.value
    assert row["admission_failures"]
