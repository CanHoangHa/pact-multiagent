from __future__ import annotations

import math
from collections import defaultdict
from statistics import median
from typing import Any, Iterable

from .models import PilotDesign
from .class_aware import fit_delay_models, predict_delay


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return values[lower]
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def _mad(values: list[float], center: float) -> float:
    return median([abs(value - center) for value in values]) if values else 0.0


def summarize_rows(rows: Iterable[dict[str, Any]], primary_metric: str = "turnaround_seconds") -> list[dict[str, Any]]:
    grouped: dict[tuple[str, int, int], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("status") == "pass" and row.get(primary_metric) is not None:
            grouped[(str(row["workload_id"]), int(row["capacity_slots"]), int(row["k_requested"]))].append(row)
    baselines: dict[tuple[str, int], float] = {}
    for (workload_id, capacity, k), values in grouped.items():
        if k == 1:
            baselines[(workload_id, capacity)] = median(float(row[primary_metric]) for row in values)
    summary: list[dict[str, Any]] = []
    for (workload_id, capacity, k), values in sorted(grouped.items()):
        primary = [float(row[primary_metric]) for row in values]
        queue = [float(row.get("queue_seconds", 0.0)) for row in values]
        service = [float(row.get("service_seconds", 0.0)) for row in values]
        baseline = baselines.get((workload_id, capacity))
        summary.append({
            "workload_id": workload_id,
            "repository_id": str(values[0].get("repository_id", "")),
            "resource_class": str(values[0].get("resource_class", "UNKNOWN")).upper(),
            "runtime_class": str(values[0].get("runtime_class", "unknown")),
            "size_stratum": str(values[0].get("size_stratum", "unknown")),
            "capacity_slots": capacity,
            "k_requested": k,
            "n": len(values),
            "median_queue_seconds": median(queue),
            "median_service_seconds": median(service),
            "median_turnaround_seconds": median(primary),
            "p95_queue_seconds": _percentile(queue, 0.95),
            "p95_service_seconds": _percentile(service, 0.95),
            "p95_turnaround_seconds": _percentile(primary, 0.95),
            "turnaround_mad_seconds": _mad(primary, median(primary)),
            "baseline_seconds": baseline,
            "delta_delay_seconds": median(primary) - baseline if baseline is not None else None,
            "slowdown": median(primary) / baseline if baseline not in (None, 0) else None,
        })
    return summary


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    augmented = [row[:] + [value] for row, value in zip(matrix, vector)]
    size = len(vector)
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            raise ValueError("model design matrix is singular")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [left - factor * right for left, right in zip(augmented[row], augmented[column])]
    return [augmented[row][-1] for row in range(size)]


def _fit(rows: list[dict[str, Any]], degree: int) -> dict[str, Any]:
    features = [[1.0] + [float(row["k_requested"]) ** power for power in range(1, degree + 1)] for row in rows]
    values = [float(row["delta_delay_seconds"]) for row in rows]
    matrix = [[sum(vector[i] * vector[j] for vector in features) for j in range(degree + 1)] for i in range(degree + 1)]
    vector = [sum(feature[i] * value for feature, value in zip(features, values)) for i in range(degree + 1)]
    coefficients = _solve(matrix, vector)
    predictions = [sum(coefficient * feature for coefficient, feature in zip(coefficients, row)) for row in features]
    residuals = [value - prediction for value, prediction in zip(values, predictions)]
    by_k: dict[str, list[float]] = defaultdict(list)
    for row, residual in zip(rows, residuals):
        by_k[str(row["k_requested"])].append(residual)
    return {
        "degree": degree,
        "coefficients": coefficients,
        "mae": sum(abs(value) for value in residuals) / len(residuals) if residuals else None,
        "rmse": math.sqrt(sum(value * value for value in residuals) / len(residuals)) if residuals else None,
        "residual_by_k": {key: median(value) for key, value in sorted(by_k.items())},
    }


def _predict(model: dict[str, Any], row: dict[str, Any]) -> float:
    k = float(row["k_requested"])
    return sum(coefficient * (1.0 if power == 0 else k ** power) for power, coefficient in enumerate(model["coefficients"]))


def fit_diagnostics(summary_rows: Iterable[dict[str, Any]], calibration_workloads: set[str], heldout_workloads: set[str]) -> dict[str, Any]:
    rows = [row for row in summary_rows if row.get("delta_delay_seconds") is not None]
    calibration = [row for row in rows if row["workload_id"] in calibration_workloads]
    affine = _fit(calibration, 1) if len({row["k_requested"] for row in calibration}) >= 2 else {"mae": None, "rmse": None, "residual_by_k": {}}
    quadratic = _fit(calibration, 2) if len({row["k_requested"] for row in calibration}) >= 3 else {"mae": None, "rmse": None, "residual_by_k": {}}
    residual_values = list(affine.get("residual_by_k", {}).values())
    nonzero_signs = [value > 1e-9 for value in residual_values if abs(value) > 1e-9]
    sign_changes = sum(left != right for left, right in zip(nonzero_signs, nonzero_signs[1:]))
    by_group: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in calibration:
        by_group[(row["workload_id"], int(row["capacity_slots"]))].append(row)
    slopes = []
    for group in by_group.values():
        if len({row["k_requested"] for row in group}) >= 2:
            model = _fit(group, 1)
            slopes.append(model["coefficients"][1])
    heldout = [row for row in rows if row["workload_id"] in heldout_workloads]
    heldout_errors = [abs(float(row["delta_delay_seconds"]) - _predict(affine, row)) for row in heldout] if affine.get("coefficients") else []
    groups = list(by_group.values())
    noise = median([float(row.get("turnaround_mad_seconds", 0.0)) for row in rows]) if rows else 0.0
    effects = [abs(float(row["delta_delay_seconds"])) for row in rows if int(row["k_requested"]) > 1]
    direction_pairs = 0
    direction_successes = 0
    for group in groups:
        ordered = sorted(group, key=lambda row: row["k_requested"])
        for before, after in zip(ordered, ordered[1:]):
            direction_pairs += 1
            direction_successes += int(float(after["delta_delay_seconds"]) >= float(before["delta_delay_seconds"]))
    capacities = sorted({int(row["capacity_slots"]) for row in rows})
    capacity_response = False
    if len(capacities) >= 2:
        for workload_id in {row["workload_id"] for row in rows}:
            for k in sorted({int(row["k_requested"]) for row in rows if int(row["k_requested"]) > 1}):
                values = [float(row["delta_delay_seconds"]) for row in rows if row["workload_id"] == workload_id and int(row["k_requested"]) == k]
                if len(values) >= 2 and max(values) - min(values) > 1e-9:
                    capacity_response = True
    capacity_aware = fit_delay_models(calibration)
    capacity_aware_errors = []
    for row in heldout:
        prediction = predict_delay(
            capacity_aware,
            str(row.get("resource_class", "UNKNOWN")),
            int(row["k_requested"]),
            int(row["capacity_slots"]),
            baseline_seconds=float(row.get("baseline_seconds") or 0.0),
        )
        capacity_aware_errors.append(abs(float(row["median_turnaround_seconds"]) - prediction))
    return {
        "models": {"affine": affine, "quadratic": quadratic},
        "capacity_aware_model": capacity_aware,
        "affine_systematic_residual": sign_changes >= 2 or (residual_values and max(abs(value) for value in residual_values) > 0 and min(abs(value) for value in residual_values) == 0),
        "contention_signal": bool(effects) and max(effects) > noise + 1e-9,
        "signal_scale_seconds": max(effects) if effects else 0.0,
        "noise_scale_seconds": noise,
        "direction_fraction": direction_successes / direction_pairs if direction_pairs else None,
        "slope_variation_seconds_per_k": (max(slopes) - min(slopes)) if slopes else None,
        "capacity_response": capacity_response,
        "heldout": {
            "workload_count": len(heldout_workloads),
            "summary_rows": len(heldout),
            "mae_seconds": sum(heldout_errors) / len(heldout_errors) if heldout_errors else None,
            "capacity_aware_mae_seconds": (
                sum(capacity_aware_errors) / len(capacity_aware_errors)
                if capacity_aware_errors else None
            ),
        },
        "no_final_parameters_claimed": True,
    }


def analyze_pilot(rows: Iterable[dict[str, Any]], design: PilotDesign) -> dict[str, Any]:
    rows = list(rows)
    summary = summarize_rows(rows)
    calibration = {workload_id for workload_id in design.workload_ids if next((cell for cell in design.cells if cell.workload_id == workload_id), None).fold == "calibration"}
    heldout = set(design.workload_ids) - calibration
    diagnostics = fit_diagnostics(summary, calibration, heldout)
    diagnostics["host_saturation_warning"] = any(
        float(row.get("host_start_cpu_percent", 0) or 0) >= 95 for row in rows
    )
    return {
        "schema": "pact.delay_calibration.analysis/v1",
        "primary_metric": "turnaround_seconds",
        "summary": summary,
        "diagnostics": diagnostics,
        "non_claims": ["alpha", "beta", "C_max", "SD_d"],
    }

