from __future__ import annotations

import json
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable

from .models import (
    VALID_FOLDS,
    VALID_RESOURCE_CLASSES,
    VALID_RUNTIME_CLASSES,
    VALID_SIZE_STRATA,
    VALID_WORKSPACE_MODES,
    WorkloadSpec,
)
from .repository import preflight_repository


def _coerce(value: WorkloadSpec | dict[str, Any]) -> WorkloadSpec:
    return value if isinstance(value, WorkloadSpec) else WorkloadSpec.from_dict(value)


def validate_workloads(workloads: Iterable[WorkloadSpec | dict[str, Any]], expected_count: int | None = None) -> list[str]:
    values = [_coerce(value) for value in workloads]
    errors: list[str] = []
    seen: set[str] = set()
    for workload in values:
        if not workload.workload_id:
            errors.append("workload_id is required")
        elif workload.workload_id in seen:
            errors.append(f"duplicate workload_id: {workload.workload_id}")
        seen.add(workload.workload_id)
        for field in ("repository_id", "repository_commit"):
            if not getattr(workload, field):
                errors.append(f"{workload.workload_id}: {field} is required")
        if not workload.repository_locator:
            errors.append(f"{workload.workload_id}: repository_locator/repository_path is required")
        if not workload.command:
            errors.append(f"{workload.workload_id}: command is required")
        if workload.timeout_seconds <= 0:
            errors.append(f"{workload.workload_id}: timeout_seconds must be positive")
        if workload.size_stratum not in VALID_SIZE_STRATA:
            errors.append(f"{workload.workload_id}: invalid size_stratum")
        if workload.runtime_class not in VALID_RUNTIME_CLASSES:
            errors.append(f"{workload.workload_id}: invalid runtime_class")
        if workload.fold not in VALID_FOLDS:
            errors.append(f"{workload.workload_id}: invalid fold")
        if workload.network_required:
            errors.append(f"{workload.workload_id}: network_required must be false")
        if workload.workspace_mode not in VALID_WORKSPACE_MODES:
            errors.append(f"{workload.workload_id}: invalid workspace_mode")
        if workload.locator_mode not in {"working_tree", "bare_cache", "mirror", "local_path"}:
            errors.append(f"{workload.workload_id}: invalid locator_mode")
        if workload.resource_class not in VALID_RESOURCE_CLASSES:
            errors.append(f"{workload.workload_id}: invalid resource_class")
        if not workload.expected_exit_codes:
            errors.append(f"{workload.workload_id}: expected_exit_codes must not be empty")
    if expected_count is not None and len(values) != expected_count:
        errors.append(f"expected {expected_count} workloads, found {len(values)}")
    return errors


def check_workload_environment(workloads: Iterable[WorkloadSpec]) -> list[str]:
    errors: list[str] = []
    for value in workloads:
        workload = _coerce(value)
        preflight = preflight_repository(workload)
        if not preflight["valid"]:
            errors.append(f"{workload.workload_id}: {preflight.get('reason', 'invalid repository locator')}")
    return errors


def load_workload_manifest(path: Path) -> list[WorkloadSpec]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = document.get("workloads") if isinstance(document, dict) else None
    if not isinstance(raw, list):
        raise ValueError("workload manifest must contain a workloads list")
    manifest_root = Path(path).expanduser().resolve().parent
    workloads = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        normalized = dict(item)
        locator = normalized.get("repository_locator") or normalized.get("repository_path")
        if isinstance(locator, str) and locator and not Path(locator).expanduser().is_absolute():
            normalized["repository_locator"] = str((manifest_root / locator).resolve())
        workloads.append(WorkloadSpec.from_dict(normalized))
    errors = validate_workloads(workloads)
    if errors:
        raise ValueError("invalid workload manifest: " + "; ".join(errors))
    return workloads


def screen_k1_baselines(
    workloads: Iterable[WorkloadSpec],
    runner: Callable[[WorkloadSpec, int, bool], dict[str, Any]],
    *,
    measured_repetitions: int = 3,
    warmup: bool = False,
) -> dict[str, Any]:
    if measured_repetitions <= 0:
        raise ValueError("measured_repetitions must be positive")
    result: dict[str, Any] = {"measured_repetitions": measured_repetitions, "workloads": {}}
    for workload in workloads:
        observations: list[dict[str, Any]] = []
        if warmup:
            observations.append({"repetition": 0, "warmup": True, **runner(workload, 0, True)})
        for repetition in range(1, measured_repetitions + 1):
            observations.append({"repetition": repetition, "warmup": False, **runner(workload, repetition, False)})
        measured = [row for row in observations if not row["warmup"]]
        durations = [float(row["turnaround_seconds"]) for row in measured if row.get("status") == "pass"]
        result["workloads"][workload.workload_id] = {
            "warmup_count": sum(row["warmup"] for row in observations),
            "measured_count": len(measured),
            "successful_measured_count": len(durations),
            "observations": observations,
            "median_turnaround_seconds": median(durations) if durations else None,
            "stable": len(durations) == measured_repetitions,
        }
    return result
