from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .models import PilotDesign
from .telemetry import derive_timings


REQUIRED_FIELDS = (
    "run_id", "logical_request_id", "batch_id", "cell_id", "workload_id", "repository_id",
    "repository_commit", "k_requested", "capacity_slots", "request_index", "repetition", "attempt",
    "fold", "enqueue_ts", "start_ts", "finish_ts", "queue_seconds", "service_seconds",
    "turnaround_seconds", "status", "exit_code", "timeout", "cancellation", "output_dir",
)


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    errors: tuple[str, ...] = ()
    row_count: int = 0
    checked_cells: int = 0
    completed_cells: int = 0


def validate_attempt_rows(rows: Iterable[dict[str, Any]], design: PilotDesign) -> ValidationResult:
    rows = list(rows)
    errors: list[str] = []
    run_ids: set[str] = set()
    output_dirs: set[str] = set()
    allowed_workloads = set(design.workload_ids)
    for position, row in enumerate(rows):
        missing = [field for field in REQUIRED_FIELDS if row.get(field) is None]
        if missing:
            errors.append(f"row {position}: missing required fields: {','.join(missing)}")
        run_id = row.get("run_id")
        if run_id in run_ids:
            errors.append(f"duplicate run_id: {run_id}")
        run_ids.add(run_id)
        output_dir = row.get("output_dir")
        if output_dir in output_dirs:
            errors.append(f"output path collision: {output_dir}")
        output_dirs.add(output_dir)
        if row.get("workload_id") not in allowed_workloads:
            errors.append(f"unknown workload_id: {row.get('workload_id')}")
        try:
            if int(row.get("k_requested", 0)) <= 0:
                errors.append(f"row {position}: k_requested must be positive")
            if int(row.get("capacity_slots", 0)) <= 0:
                errors.append(f"row {position}: capacity_slots must be positive")
            if int(row.get("request_index", 0)) <= 0:
                errors.append(f"row {position}: request_index must be positive")
            if int(row.get("attempt", 0)) <= 0:
                errors.append(f"row {position}: attempt must be positive")
        except (TypeError, ValueError):
            errors.append(f"row {position}: numeric identity fields are invalid")
        try:
            derived = derive_timings(row["enqueue_ts"], row["start_ts"], row["finish_ts"])
            for field, expected in derived.items():
                if abs(float(row[field]) - expected) > 1e-6:
                    errors.append(f"row {position}: inconsistent {field}")
        except (KeyError, TypeError, ValueError):
            errors.append(f"row {position}: timestamps or timing fields are invalid")
        if row.get("stale_process_detected", False):
            errors.append(f"row {position}: stale process detected")
        if row.get("running_at_start", 0) > row.get("capacity_slots", 0):
            errors.append(f"row {position}: running count exceeds capacity")
        if row.get("running_at_enqueue", 0) > row.get("capacity_slots", 0):
            errors.append(f"row {position}: enqueue running count exceeds capacity")
    return ValidationResult(not errors, tuple(errors), len(rows))


def validate_cells(rows: Iterable[dict[str, Any]], design: PilotDesign) -> ValidationResult:
    rows = list(rows)
    errors: list[str] = []
    by_cell: dict[str, list[dict[str, Any]]] = {}
    expected_ids = {cell.cell_id: cell for cell in design.cells}
    for row in rows:
        by_cell.setdefault(str(row.get("cell_id")), []).append(row)
    for cell_id in sorted(set(by_cell) - set(expected_ids)):
        errors.append(f"orphan cell: {cell_id}")
    completed = 0
    for cell_id, cell in expected_ids.items():
        initial = [row for row in by_cell.get(cell_id, []) if int(row.get("attempt", 0)) == 1]
        indices = [int(row.get("request_index", 0)) for row in initial]
        if len(initial) != cell.k_requested or sorted(indices) != list(cell.request_indices):
            errors.append(f"cell {cell_id}: wrong request count or request indices")
        elif len(by_cell.get(cell_id, [])) >= cell.k_requested:
            completed += 1
    return ValidationResult(not errors, tuple(errors), len(rows), len(design.cells), completed)


def instrumentation_gate(rows: Iterable[dict[str, Any]], design: PilotDesign, workload_results: dict[str, Any]) -> dict[str, Any]:
    rows = list(rows)
    attempts = validate_attempt_rows(rows, design)
    cells = validate_cells(rows, design)
    stable = bool(workload_results) and all(bool(result.get("stable")) for result in workload_results.values())
    capacity_observed = all(
        int(row.get("running_at_start", design.capacities[0])) <= int(row.get("capacity_slots", 0))
        for row in rows
    ) if rows else False
    queue_signal = any(
        int(row.get("k_requested", 0)) > int(row.get("capacity_slots", 0)) and float(row.get("queue_seconds", 0)) > 0
        for row in rows
    )
    host_warning = any(
        float(row.get("host_start_cpu_percent", 0) or 0) >= 95
        or float(row.get("host_start_memory_available_bytes", 1) or 1) <= 0
        for row in rows
    )
    checks = {
        "timestamps_valid": attempts.valid,
        "cell_request_counts_valid": cells.valid,
        "capacity_enforced": capacity_observed,
        "baseline_stable": stable,
        "failure_rows_retained": all(row.get("status") is not None for row in rows),
        "stale_processes_absent": not any(row.get("stale_process_detected", False) for row in rows),
        "output_paths_isolated": len({row.get("output_dir") for row in rows}) == len(rows),
    }
    gate_pass = bool(rows) and all(checks.values())
    return {
        "EXECUTION_STATUS": "COMPLETED",
        "BLOCK_REASON": None,
        "INSTRUMENTATION_GATE": "PASS" if gate_pass else "FAIL",
        "MAIN_PILOT_READY": "YES" if gate_pass else "NO",
        "expected_cells": len(design.cells),
        "completed_cells": cells.completed_cells,
        "request_rows": len(rows),
        "failed_requests": sum(row.get("status") != "pass" for row in rows),
        "retries": sum(int(row.get("attempt", 1)) > 1 for row in rows),
        "k_levels": list(design.k_levels),
        "capacity_levels": list(design.capacities),
        "workloads": list(design.workload_ids),
        "QUEUE_SIGNAL_PRESENT": queue_signal,
        "SERVICE_SLOWDOWN_PRESENT": False,
        "HOST_SATURATION_WARNING": host_warning,
        "checks": checks,
        "errors": list(attempts.errors + cells.errors),
    }
