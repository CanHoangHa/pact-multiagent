"""Bounded, diagnostic resource-calibration planning and admission hooks.

This module provides the route and the machine-readable plan.  It does not run a
campaign on import and its CLI defaults to a dry-run.  A future operator may use
the same plan with an explicitly authorized execution command after choosing a
host and a measurement budget.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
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
CALIBRATION_FIXTURE_VERSION = "2026-09-20.v1"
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

    @property
    def scientific_identity(self) -> str:
        """Identity of the scientific fixture, independent of pool width."""

        payload = {
            "regime": self.regime.value,
            "fixture": self.fixture,
            "fixture_version": CALIBRATION_FIXTURE_VERSION,
            "method": self.method,
            "solver_threads": self.solver_threads,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    @property
    def expected_telemetry_scope(self) -> str:
        return (
            "cell_process"
            if self.outer_workers == 1
            else "cell_process_plus_condition_container"
        )

    @property
    def attempt_identity(self) -> str:
        return hashlib.sha256(
            json.dumps(
                {"scientific_cell": self.scientific_identity, "outer_workers": self.outer_workers},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()

    def to_payload(self) -> dict[str, Any]:
        return {
            "regime": self.regime.value,
            "outer_workers": self.outer_workers,
            "fixture": self.fixture,
            "fixture_version": CALIBRATION_FIXTURE_VERSION,
            "method": self.method,
            "solver_threads": self.solver_threads,
            "scientific_cell_identity": self.scientific_identity,
            "expected_telemetry_scope": self.expected_telemetry_scope,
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
            "cells": [
                {
                    **cell.to_payload(),
                    "attempt_identity": cell.attempt_identity,
                    "fixture_identity": _fixture_identity_or_none(cell.fixture),
                }
                for cell in self.cells
            ],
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
        for workers in requested
        for regime, fixture, method in fixtures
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
    fixture_identity: str | None = None
    scientific_cell_identity: str | None = None
    telemetry_scope: str | None = None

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
            "fixture_identity": self.fixture_identity,
            "scientific_cell_identity": self.scientific_cell_identity,
            "telemetry_scope": self.telemetry_scope,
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
        if telemetry.swap_bytes not in (None, 0):
            failures.append("swap")
        if (
            telemetry.cpu_throttled_periods not in (None, 0)
            or telemetry.cpu_throttled_seconds not in (None, 0)
        ):
            failures.append("cpu_throttling")
    if observation.output_valid is False:
        failures.append("invalid_output")
    if observation.worker_contamination is True:
        failures.append("worker_contamination")
    if observation.solver_status is not None:
        normalized_solver_status = observation.solver_status.lower()
        if (
            normalized_solver_status in {"degraded", "timeout", "infeasible", "error"}
            or "timeout" in normalized_solver_status
        ) and "solver_timeout" not in failures:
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
    if solver_status is not None and (
        solver_status.lower() in {"timeout", "solver_timeout"}
        or "timeout" in solver_status.lower()
    ):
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


def _fixture_identity_or_none(fixture: str) -> str | None:
    try:
        from .calibration_fixtures import fixture_identity

        return fixture_identity(fixture)
    except (ImportError, ValueError):
        return None


def run_calibration_command(
    plan: CalibrationPlan,
    command: Sequence[str],
    *,
    cwd: str | None = None,
    environment: Mapping[str, str] | None = None,
    resource_contract: ResourceContract | None = None,
    timeout_seconds: float | None = None,
    parallel: bool = False,
    output_root: str | Path | None = None,
) -> dict[str, Any]:
    """Run an explicitly supplied diagnostic command once per planned cell.

    ``parallel=True`` is an explicit calibration-only path.  It creates a real
    infrastructure pool, while the default remains serial and is suitable for
    the reference route.
    """

    if not command or any(not isinstance(value, str) or not value for value in command):
        raise ValueError("calibration command must be a non-empty argv")
    if timeout_seconds is not None and timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive when supplied")
    contract = resource_contract or ResourceContract.portable()
    validate_calibration_admission(contract, explicit_calibration_mode=parallel)
    if parallel:
        return _run_parallel_calibration_command(
            plan,
            command,
            cwd=cwd,
            environment=environment,
            resource_contract=contract,
            timeout_seconds=timeout_seconds,
            output_root=output_root,
        )

    rows: list[dict[str, Any]] = []
    base_env = os.environ.copy()
    base_env.update(environment or {})
    stopped = False
    for index, cell in enumerate(plan.cells):
        effective_contract = contract.for_outer_workers(cell.outer_workers)
        validate_calibration_admission(
            effective_contract, explicit_calibration_mode=parallel
        )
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
                    resource_profile_identity=effective_contract.identity,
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
        diagnostic_payload = _last_json_payload(stdout)
        telemetry = _bind_diagnostic_telemetry(telemetry, diagnostic_payload)
        row = _observation_row(
            plan=plan,
            cell=cell,
            cell_index=index,
            command=command,
            contract=effective_contract,
            telemetry=telemetry,
            returncode=returncode,
            process_timed_out=process_timed_out,
            elapsed=elapsed,
            diagnostic_payload=diagnostic_payload,
        )
        failures = row["admission_failures"]
        rows.append(row)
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


def _last_json_payload(stdout: str | None) -> dict[str, Any]:
    for line in reversed((stdout or "").splitlines()):
        try:
            candidate = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict):
            return candidate
    return {}


def _bind_diagnostic_telemetry(
    telemetry: TelemetrySample, payload: Mapping[str, Any]
) -> TelemetrySample:
    values: dict[str, float | None] = {}
    for field_name in ("model_build_seconds", "solver_seconds", "process_seconds"):
        value = payload.get(field_name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            values[field_name] = float(value)
    return replace(telemetry, **values) if values else telemetry


def _observation_row(
    *,
    plan: CalibrationPlan,
    cell: CalibrationCell,
    cell_index: int,
    command: Sequence[str],
    contract: ResourceContract,
    telemetry: TelemetrySample,
    returncode: int | None,
    process_timed_out: bool,
    elapsed: float,
    diagnostic_payload: Mapping[str, Any],
) -> dict[str, Any]:
    solver_status = diagnostic_payload.get("solver_status")
    solver_status = solver_status if isinstance(solver_status, str) else None
    outcome_class = classify_calibration_outcome(
        returncode=returncode,
        process_timed_out=process_timed_out,
        solver_status=solver_status,
        telemetry=telemetry,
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
    # The dry-run plan publishes this same deterministic identity.  The command
    # is infrastructure, not a scientific attempt dimension.
    attempt_identity = cell.attempt_identity
    fixture_id = _fixture_identity_or_none(cell.fixture)
    observation = CalibrationObservation(
        cell=cell,
        status="completed" if outcome_class is CalibrationOutcome.COMPLETED else "failed",
        outcome_class=outcome_class.value,
        telemetry=telemetry,
        solver_status=solver_status,
        output_valid=output_valid if isinstance(output_valid, bool) else None,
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
        fixture_identity=(
            diagnostic_payload.get("fixture_identity", fixture_id)
            if isinstance(diagnostic_payload.get("fixture_identity", fixture_id), str)
            else fixture_id
        ),
        scientific_cell_identity=cell.scientific_identity,
        telemetry_scope=cell.expected_telemetry_scope,
    )
    failures = admission_failures(observation)
    return {
        **observation.to_payload(),
        "observation_identity": observation.identity,
        "wall_seconds": elapsed,
        "diagnostic_latency_seconds": elapsed,
        "admission_failures": list(failures),
    }


def _terminate_process(process: subprocess.Popen[str]) -> None:
    try:
        process.terminate()
        process.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _parallel_cell(
    *,
    plan: CalibrationPlan,
    cell: CalibrationCell,
    cell_index: int,
    command: Sequence[str],
    cwd: str | None,
    base_env: Mapping[str, str],
    contract: ResourceContract,
    timeout_seconds: float | None,
    cell_root: Path,
    condition_root: Path,
    active_count: callable,
) -> dict[str, Any]:
    cell_root.mkdir(parents=True, exist_ok=False)
    # Fixture output roots must start empty.  Keep the worker's writable
    # workspace and temp directory isolated beside (not inside) that root.
    workspace = cell_root.parent / f"{cell_root.name}-workspace"
    tmp_root = cell_root.parent / f"{cell_root.name}-tmp"
    workspace.mkdir()
    tmp_root.mkdir()
    cell_contract = contract.for_outer_workers(cell.outer_workers)
    env = dict(base_env)
    env.update(
        {
            "PACT_CALIBRATION_MODE": "1",
            "PACT_CALIBRATION_REGIME": cell.regime.value,
            "PACT_CALIBRATION_OUTER_WORKERS": str(cell.outer_workers),
            "PACT_CALIBRATION_EFFECTIVE_WORKERS": str(cell.outer_workers),
            "PACT_CALIBRATION_FIXTURE": cell.fixture,
            "PACT_CALIBRATION_METHOD": cell.method,
            "PACT_CALIBRATION_SOLVER_THREADS": str(cell.solver_threads),
            "PACT_CALIBRATION_OUTPUT_ROOT": str(cell_root),
            "PACT_CALIBRATION_WORKSPACE": str(workspace),
            "PACT_CALIBRATION_CONDITION_ROOT": str(condition_root),
            "TMPDIR": str(tmp_root),
            "TEMP": str(tmp_root),
            "TMP": str(tmp_root),
        }
    )
    started = time.monotonic()
    samples: list[TelemetrySample] = []
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    timed_out = False
    try:
        while True:
            samples.append(
                collect_telemetry(
                    root_pid=process.pid,
                    effective_worker_count=active_count(),
                    resource_profile_identity=cell_contract.identity,
                )
            )
            returncode = process.poll()
            if returncode is not None:
                break
            if timeout_seconds is not None and time.monotonic() - started >= timeout_seconds:
                timed_out = True
                _terminate_process(process)
                returncode = process.returncode
                break
            time.sleep(0.01)
        stdout, _stderr = process.communicate()
    finally:
        if process.poll() is None:
            _terminate_process(process)
    elapsed = time.monotonic() - started
    telemetry = aggregate_telemetry(samples)
    observed_workers = max(
        (sample.effective_worker_count or 0 for sample in samples), default=1
    )
    unavailable = dict(telemetry.unavailable_reasons)
    for field_name in (
        "container_memory_peak_bytes",
        "swap_bytes",
        "oom_events",
        "oom_kill_events",
        "resource_limit_events",
        "pid_limit_events",
        "cpu_throttled_periods",
        "cpu_throttled_seconds",
    ):
        unavailable[field_name] = "condition-level counter/gauge is not cell-attributable"
    telemetry = replace(
        telemetry,
        effective_worker_count=observed_workers,
        container_memory_peak_bytes=None,
        swap_bytes=None,
        oom_events=None,
        oom_kill_events=None,
        resource_limit_events=None,
        pid_limit_events=None,
        cpu_throttled_periods=None,
        cpu_throttled_seconds=None,
        resource_profile_identity=cell_contract.identity,
        host_container_metadata={
            **dict(telemetry.host_container_metadata),
            "attribution_scope": "cell_process_parallel_condition_counters_unavailable",
            "condition_outer_workers": cell.outer_workers,
        },
        unavailable_reasons=unavailable,
    )
    payload = _last_json_payload(stdout)
    telemetry = _bind_diagnostic_telemetry(telemetry, payload)
    return _observation_row(
        plan=plan,
        cell=cell,
        cell_index=cell_index,
        command=command,
        contract=cell_contract,
        telemetry=telemetry,
        returncode=returncode,
        process_timed_out=timed_out,
        elapsed=elapsed,
        diagnostic_payload=payload,
    )


def _run_parallel_calibration_command(
    plan: CalibrationPlan,
    command: Sequence[str],
    *,
    cwd: str | None,
    environment: Mapping[str, str] | None,
    resource_contract: ResourceContract,
    timeout_seconds: float | None,
    output_root: str | Path | None,
) -> dict[str, Any]:
    if output_root is None:
        output_root = tempfile.mkdtemp(prefix="pact-calibration-")
    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    base_env = os.environ.copy()
    base_env.update(environment or {})
    rows: list[dict[str, Any]] = []
    conditions: list[dict[str, Any]] = []
    stopped = False
    plan_workers = tuple(dict.fromkeys(cell.outer_workers for cell in plan.cells))
    for workers in plan_workers:
        phase = [(index, cell) for index, cell in enumerate(plan.cells) if cell.outer_workers == workers]
        phase_root = root / f"workers-{workers}"
        phase_root.mkdir(parents=True, exist_ok=True)
        condition_root = phase_root / "condition"
        condition_root.mkdir(exist_ok=True)
        active = 0
        active_lock = threading.Lock()

        def active_count() -> int:
            with active_lock:
                return active

        def run_one(index: int, cell: CalibrationCell) -> dict[str, Any]:
            nonlocal active
            with active_lock:
                active += 1
            try:
                return _parallel_cell(
                    plan=plan,
                    cell=cell,
                    cell_index=index,
                    command=command,
                    cwd=cwd,
                    base_env=base_env,
                    contract=resource_contract,
                    timeout_seconds=timeout_seconds,
                    cell_root=phase_root / f"cell-{index:02d}-{cell.identity[:12]}",
                    condition_root=condition_root,
                    active_count=active_count,
                )
            except Exception as error:
                telemetry = TelemetrySample(
                    effective_worker_count=active_count(),
                    resource_profile_identity=resource_contract.for_outer_workers(
                        cell.outer_workers
                    ).identity,
                    host_container_metadata={"attribution_scope": "cell_process"},
                    unavailable_reasons={
                        "all": f"worker infrastructure exception: {type(error).__name__}"
                    },
                )
                return _observation_row(
                    plan=plan,
                    cell=cell,
                    cell_index=index,
                    command=command,
                    contract=resource_contract.for_outer_workers(cell.outer_workers),
                    telemetry=telemetry,
                    returncode=None,
                    process_timed_out=False,
                    elapsed=0.0,
                    diagnostic_payload={
                        "output_valid": False,
                        "worker_contamination": True,
                    },
                )
            finally:
                with active_lock:
                    active -= 1

        before = capture_resource_snapshot()
        samples = [
            collect_telemetry(
                root_pid=os.getpid(),
                effective_worker_count=active_count(),
                resource_profile_identity=resource_contract.for_outer_workers(workers).identity,
            )
        ]
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(run_one, index, cell) for index, cell in phase]
            while not all(future.done() for future in futures):
                samples.append(
                    collect_telemetry(
                        root_pid=os.getpid(),
                        effective_worker_count=active_count(),
                        resource_profile_identity=resource_contract.for_outer_workers(workers).identity,
                    )
                )
                time.sleep(0.01)
            phase_rows = [future.result() for future in futures]
        after = capture_resource_snapshot()
        samples.append(
            collect_telemetry(
                root_pid=os.getpid(),
                effective_worker_count=workers,
                resource_profile_identity=resource_contract.for_outer_workers(workers).identity,
            )
        )
        condition_telemetry = aggregate_telemetry(samples)
        condition_telemetry = apply_resource_snapshot_deltas(
            condition_telemetry, before, after
        )
        condition_telemetry = replace(
            condition_telemetry,
            effective_worker_count=max(
                (row["telemetry"].get("effective_worker_count", 0) for row in phase_rows),
                default=workers,
            ),
            container_memory_peak_bytes=max(
                (sample.container_memory_peak_bytes or 0 for sample in samples),
                default=0,
            ) or None,
            host_container_metadata={
                **dict(condition_telemetry.host_container_metadata),
                "attribution_scope": "condition_container",
                "outer_workers": workers,
            },
        )
        condition_failures: list[str] = []
        if condition_telemetry.swap_bytes not in (None, 0):
            condition_failures.append("swap")
        if (
            condition_telemetry.oom_events not in (None, 0)
            or condition_telemetry.oom_kill_events not in (None, 0)
        ):
            condition_failures.append("oom")
        if (
            condition_telemetry.resource_limit_events not in (None, 0)
            or condition_telemetry.pid_limit_events not in (None, 0)
        ):
            condition_failures.append("resource_limit")
        if (
            condition_telemetry.cpu_throttled_periods not in (None, 0)
            or condition_telemetry.cpu_throttled_seconds not in (None, 0)
        ):
            condition_failures.append("cpu_throttling")
        conditions.append(
            {
                "outer_workers": workers,
                "telemetry_scope": "condition_container",
                "cell_indices": [index for index, _cell in phase],
                "telemetry": condition_telemetry.to_payload(),
                "admission_failures": condition_failures,
            }
        )
        rows.extend(sorted(phase_rows, key=lambda row: row["cell"]["outer_workers"]))
        phase_failures = [row for row in phase_rows if row["admission_failures"]]
        if phase_failures or condition_failures:
            stopped = True
            break
    return {
        "schema": CALIBRATION_SCHEMA,
        "mode": "executed_diagnostic_parallel",
        "plan_identity": plan.identity,
        "completed_cells": len(rows),
        "stopped_on_failure": stopped,
        "cells": rows,
        "conditions": conditions,
    }


def run_calibration_fixtures(
    plan: CalibrationPlan,
    *,
    output_root: str | Path,
    resource_contract: ResourceContract | None = None,
    timeout_seconds: float | None = 120.0,
) -> dict[str, Any]:
    """Execute the versioned fixture worker through the explicit screen route."""

    from .calibration_fixtures import FIXTURE_VERSION

    return {
        "fixture_version": FIXTURE_VERSION,
        **run_calibration_command(
            plan,
            (sys.executable, "-m", "pact_artifact.coordination.calibration_fixtures"),
            cwd=str(Path.cwd()),
            resource_contract=resource_contract or ResourceContract.portable(),
            timeout_seconds=timeout_seconds,
            parallel=True,
            output_root=output_root,
        ),
    }


__all__ = [
    "CALIBRATION_FIXTURE_VERSION",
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
    "run_calibration_fixtures",
    "validate_calibration_admission",
]
