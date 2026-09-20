"""Bounded, diagnostic resource-calibration planning and admission hooks.

This module provides the route and the machine-readable plan.  It does not run a
campaign on import and its CLI defaults to a dry-run.  A future operator may use
the same plan with an explicitly authorized execution command after choosing a
host and a measurement budget.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import hashlib
import json
import os
import subprocess
import time
from typing import Any, Mapping, Sequence

from .resource_contract import ResourceContract, ResourceProfile
from .telemetry import (
    TelemetrySample,
    aggregate_telemetry,
    apply_resource_snapshot_deltas,
    capture_resource_snapshot,
    collect_telemetry,
)


CALIBRATION_SCHEMA = "pact.resource-calibration/v1"
MAX_CALIBRATION_BLOCKS = 30
CALIBRATION_WORKER_COUNTS = (1, 2, 4)


class CalibrationRegime(str, Enum):
    ORDINARY_SMALL = "ordinary_small"
    LARGER_WORKING_SET = "larger_graph_python_working_set"
    ILP_MODEL_CONSTRUCTION = "ilp_model_construction"
    MANIFEST_TRACE_IO = "manifest_trace_io"


class CalibrationOutcome(str, Enum):
    COMPLETED = "COMPLETED"
    COMMAND_FAILURE = "COMMAND_FAILURE"
    SIGNAL_TERMINATED = "SIGNAL_TERMINATED"
    PROCESS_TIMEOUT = "PROCESS_TIMEOUT"
    SOLVER_TIMEOUT = "SOLVER_TIMEOUT"
    OOM = "OOM"
    RESOURCE_LIMIT = "RESOURCE_LIMIT"
    INFRASTRUCTURE_FAILURE = "INFRASTRUCTURE_FAILURE"


@dataclass(frozen=True, slots=True)
class CalibrationCell:
    regime: CalibrationRegime
    outer_workers: int
    fixture: str
    method: str
    solver_threads: int = 1

    @property
    def identity(self) -> str:
        serialized = json.dumps(
            self.to_payload(), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_payload(self) -> dict[str, Any]:
        return {
            "regime": self.regime.value,
            "outer_workers": self.outer_workers,
            "fixture": self.fixture,
            "method": self.method,
            "solver_threads": self.solver_threads,
        }


@dataclass(frozen=True, slots=True)
class CalibrationPlan:
    cells: tuple[CalibrationCell, ...]
    mode: str = "screen"
    max_blocks: int = MAX_CALIBRATION_BLOCKS
    schema: str = CALIBRATION_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != CALIBRATION_SCHEMA:
            raise ValueError(f"schema must be {CALIBRATION_SCHEMA}")
        if self.mode not in {"screen", "bounded"}:
            raise ValueError("mode must be screen or bounded")
        if not 1 <= len(self.cells) <= self.max_blocks <= MAX_CALIBRATION_BLOCKS:
            raise ValueError("calibration plan exceeds the bounded block budget")
        for cell in self.cells:
            if cell.outer_workers not in CALIBRATION_WORKER_COUNTS:
                raise ValueError("calibration worker counts must be 1, 2, or 4")
            if cell.solver_threads != 1:
                raise ValueError("approved HiGHS solver thread count must remain 1")

    @property
    def identity(self) -> str:
        payload = {
            "schema": self.schema,
            "mode": self.mode,
            "max_blocks": self.max_blocks,
            "cells": [cell.to_payload() for cell in self.cells],
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "mode": self.mode,
            "max_blocks": self.max_blocks,
            "plan_identity": self.identity,
            "cells": [cell.to_payload() for cell in self.cells],
        }


def build_calibration_plan(
    *,
    outer_workers: Sequence[int] = CALIBRATION_WORKER_COUNTS,
    mode: str = "screen",
    max_blocks: int = MAX_CALIBRATION_BLOCKS,
    profile: ResourceProfile | str = ResourceProfile.PORTABLE,
) -> CalibrationPlan:
    """Build a deterministic, small non-confirmatory screening plan."""

    requested = tuple(outer_workers)
    if not requested or any(value not in CALIBRATION_WORKER_COUNTS for value in requested):
        raise ValueError("outer_workers must be drawn from 1, 2, 4")
    profile = ResourceProfile(profile)
    if profile is ResourceProfile.REFERENCE and requested != (1,):
        raise ValueError("REFERENCE calibration cannot select workers other than 1")
    # One representative cell per regime and worker count.  This is deliberately
    # below the hard bound; the plan is a screening route, not a target campaign.
    fixtures = (
        (CalibrationRegime.ORDINARY_SMALL, "golden_small", "independent_choice"),
        (CalibrationRegime.LARGER_WORKING_SET, "calibration_large_graph", "pact"),
        (CalibrationRegime.ILP_MODEL_CONSTRUCTION, "calibration_ilp", "ilp"),
        (CalibrationRegime.MANIFEST_TRACE_IO, "calibration_trace_io", "independent_choice"),
    )
    cells = tuple(
        CalibrationCell(regime=regime, outer_workers=workers, fixture=fixture, method=method)
        for regime, fixture, method in fixtures
        for workers in requested
    )
    return CalibrationPlan(cells=cells, mode=mode, max_blocks=max_blocks)


@dataclass(frozen=True, slots=True)
class CalibrationObservation:
    cell: CalibrationCell
    status: str
    outcome_class: str = CalibrationOutcome.INFRASTRUCTURE_FAILURE.value
    telemetry: TelemetrySample | None = None
    solver_status: str | None = None
    output_valid: bool | None = None
    worker_contamination: bool | None = None
    failure_reason: str | None = None
    throughput: float | None = None
    configuration_identity: str | None = None
    attempt_identity: str | None = None
    resource_contract_identity: str | None = None
    telemetry_identity: str | None = None

    @property
    def identity(self) -> str:
        payload = self.to_payload()
        payload["telemetry"] = self.telemetry_identity
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_payload(self) -> dict[str, Any]:
        return {
            "cell": self.cell.to_payload(),
            "status": self.status,
            "outcome_class": self.outcome_class,
            "telemetry": None if self.telemetry is None else self.telemetry.to_payload(),
            "solver_status": self.solver_status,
            "output_valid": self.output_valid,
            "worker_contamination": self.worker_contamination,
            "failure_reason": self.failure_reason,
            "throughput": self.throughput,
            "configuration_identity": self.configuration_identity,
            "attempt_identity": self.attempt_identity,
            "resource_contract_identity": self.resource_contract_identity,
            "telemetry_identity": self.telemetry_identity,
        }


def admission_failures(observation: CalibrationObservation) -> tuple[str, ...]:
    """Return stop/admission failures; no empirical thresholds are invented."""

    failures: list[str] = []
    telemetry = observation.telemetry
    if observation.outcome_class != CalibrationOutcome.COMPLETED.value:
        failures.append(observation.outcome_class.lower())
    if telemetry is not None:
        if (
            telemetry.oom_events not in (None, 0)
            or telemetry.oom_kill_events not in (None, 0)
        ):
            failures.append("oom")
        if (
            telemetry.resource_limit_events not in (None, 0)
            or telemetry.pid_limit_events not in (None, 0)
        ):
            failures.append("resource_limit")
    if observation.output_valid is False:
        failures.append("invalid_output")
    if observation.worker_contamination is True:
        failures.append("worker_contamination")
    if (
        observation.solver_status in {"degraded", "timeout", "infeasible", "error"}
        and "solver_timeout" not in failures
    ):
        failures.append("solver_status_degradation")
    return tuple(dict.fromkeys(failures))


def classify_calibration_outcome(
    *,
    returncode: int | None,
    process_timed_out: bool,
    solver_status: str | None,
    telemetry: TelemetrySample | None,
) -> CalibrationOutcome:
    """Classify one cell using only current-interval evidence."""

    if telemetry is not None and (
        telemetry.oom_events not in (None, 0)
        or telemetry.oom_kill_events not in (None, 0)
    ):
        return CalibrationOutcome.OOM
    if telemetry is not None and (
        telemetry.resource_limit_events not in (None, 0)
        or telemetry.pid_limit_events not in (None, 0)
    ):
        return CalibrationOutcome.RESOURCE_LIMIT
    if process_timed_out:
        return CalibrationOutcome.PROCESS_TIMEOUT
    if solver_status in {"timeout", "solver_timeout"}:
        return CalibrationOutcome.SOLVER_TIMEOUT
    if returncode == 0:
        return CalibrationOutcome.COMPLETED
    if returncode is not None and returncode < 0:
        return CalibrationOutcome.SIGNAL_TERMINATED
    if returncode is not None:
        return CalibrationOutcome.COMMAND_FAILURE
    return CalibrationOutcome.INFRASTRUCTURE_FAILURE


def validate_calibration_admission(
    contract: ResourceContract,
    *,
    explicit_calibration_mode: bool,
) -> None:
    if contract.profile is ResourceProfile.REFERENCE:
        if contract.outer_workers != 1:
            raise ValueError("REFERENCE calibration is fixed at one outer worker")
        # Measurement is the operation that will eventually freeze REFERENCE;
        # an unfrozen reference envelope may therefore enter this route, but it
        # still cannot authorize official execution.
        return
    if contract.outer_workers != 1 and not explicit_calibration_mode:
        raise ValueError("PORTABLE outer_workers>1 requires explicit calibration mode")


def run_calibration_command(
    plan: CalibrationPlan,
    command: Sequence[str],
    *,
    cwd: str | None = None,
    environment: Mapping[str, str] | None = None,
    resource_contract: ResourceContract | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Run an explicitly supplied diagnostic command once per planned cell."""

    if not command or any(not isinstance(value, str) or not value for value in command):
        raise ValueError("calibration command must be a non-empty argv")
    if timeout_seconds is not None and timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive when supplied")
    rows: list[dict[str, Any]] = []
    contract = resource_contract or ResourceContract.portable()
    base_env = os.environ.copy()
    base_env.update(environment or {})
    stopped = False
    for cell in plan.cells:
        started = time.monotonic()
        before_snapshot = capture_resource_snapshot()
        cell_env = dict(base_env)
        cell_env.update(
            {
                "PACT_CALIBRATION_MODE": "1",
                "PACT_CALIBRATION_REGIME": cell.regime.value,
                "PACT_CALIBRATION_OUTER_WORKERS": str(cell.outer_workers),
                "PACT_CALIBRATION_FIXTURE": cell.fixture,
                "PACT_CALIBRATION_METHOD": cell.method,
                "PACT_CALIBRATION_SOLVER_THREADS": str(cell.solver_threads),
            }
        )
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=cell_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        samples: list[TelemetrySample] = []
        process_timed_out = False
        while True:
            samples.append(
                collect_telemetry(
                    root_pid=process.pid,
                    effective_worker_count=cell.outer_workers,
                    resource_profile_identity=contract.identity,
                )
            )
            returncode = process.poll()
            if returncode is not None:
                break
            if timeout_seconds is not None and time.monotonic() - started >= timeout_seconds:
                process_timed_out = True
                process.terminate()
                try:
                    process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                returncode = process.returncode
                break
            time.sleep(0.01)
        stdout, _stderr = process.communicate()
        after_snapshot = capture_resource_snapshot()
        elapsed = time.monotonic() - started
        telemetry = apply_resource_snapshot_deltas(
            aggregate_telemetry(samples), before_snapshot, after_snapshot
        )
        diagnostic_payload: dict[str, Any] = {}
        for line in reversed((stdout or "").splitlines()):
            try:
                candidate = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(candidate, dict):
                diagnostic_payload = candidate
                break
        solver_status = diagnostic_payload.get("solver_status")
        outcome_class = classify_calibration_outcome(
            returncode=returncode,
            process_timed_out=process_timed_out,
            solver_status=solver_status if isinstance(solver_status, str) else None,
            telemetry=telemetry,
        )
        status = (
            "completed"
            if outcome_class is CalibrationOutcome.COMPLETED
            else "failed"
        )
        output_valid = diagnostic_payload.get("output_valid", returncode == 0)
        worker_contamination = diagnostic_payload.get("worker_contamination")
        configuration_identity = hashlib.sha256(
            json.dumps(
                {"plan": plan.identity, "cell": cell.to_payload()},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        attempt_identity = hashlib.sha256(
            json.dumps(
                {
                    "configuration": configuration_identity,
                    "command": list(command),
                    "attempt": len(rows),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        observation = CalibrationObservation(
            cell=cell,
            status=status,
            outcome_class=outcome_class.value,
            telemetry=telemetry,
            solver_status=(solver_status if isinstance(solver_status, str) else None),
            output_valid=(output_valid if isinstance(output_valid, bool) else None),
            worker_contamination=(
                worker_contamination if isinstance(worker_contamination, bool) else None
            ),
            failure_reason=(
                None
                if outcome_class is CalibrationOutcome.COMPLETED
                else f"{outcome_class.value}:exit:{returncode}"
            ),
            throughput=(1.0 / elapsed if elapsed > 0 else None),
            configuration_identity=configuration_identity,
            attempt_identity=attempt_identity,
            resource_contract_identity=contract.identity,
            telemetry_identity=telemetry.identity,
        )
        failures = admission_failures(observation)
        rows.append(
            {
                **observation.to_payload(),
                "observation_identity": observation.identity,
                "wall_seconds": elapsed,
                "diagnostic_latency_seconds": elapsed,
                "admission_failures": list(failures),
            }
        )
        if failures:
            stopped = True
            break
    return {
        "schema": CALIBRATION_SCHEMA,
        "mode": "executed_diagnostic",
        "plan_identity": plan.identity,
        "completed_cells": len(rows),
        "stopped_on_failure": stopped,
        "cells": rows,
    }


__all__ = [
    "CALIBRATION_WORKER_COUNTS",
    "CalibrationCell",
    "CalibrationObservation",
    "CalibrationOutcome",
    "CalibrationPlan",
    "CalibrationRegime",
    "MAX_CALIBRATION_BLOCKS",
    "admission_failures",
    "classify_calibration_outcome",
    "build_calibration_plan",
    "run_calibration_command",
    "validate_calibration_admission",
]
