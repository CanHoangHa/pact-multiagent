"""Capacity-aware delay models with workload-specific baseline semantics."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Any, Iterable


RESOURCE_CLASSES = ("CPU_ANALYSIS", "TEST_CI", "HEAVY_FILESYSTEM")


def contention_q(k_requested: int, capacity_slots: int) -> float:
    if capacity_slots <= 0:
        raise ValueError("capacity_slots must be positive")
    return max(0.0, float(k_requested) / float(capacity_slots) - 1.0)


def _rmse(observed: list[float], predicted: list[float]) -> float:
    return math.sqrt(
        sum((left - right) ** 2 for left, right in zip(observed, predicted)) / len(observed)
    ) if observed else 0.0


def _normalized_observations(rows: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """Return ``(q, slowdown - 1)`` observations with a valid k=1 baseline."""
    values: list[tuple[float, float]] = []
    for row in rows:
        baseline = float(row.get("baseline_seconds") or 0.0)
        turnaround = float(row.get("median_turnaround_seconds") or 0.0)
        if baseline <= 0 or turnaround <= 0:
            continue
        values.append((
            contention_q(int(row["k_requested"]), int(row["capacity_slots"])),
            max(0.0, turnaround / baseline - 1.0),
        ))
    return values


def _fit_nonnegative_affine(rows: list[dict[str, Any]]) -> dict[str, float]:
    values = _normalized_observations(rows)
    denominator = sum(q * q for q, _ in values)
    slope = max(0.0, sum(q * value for q, value in values) / denominator) if denominator else 0.0
    observed = [value for _, value in values]
    predicted = [slope * q for q, _ in values]
    return {
        "alpha_relative_per_q": slope,
        "beta_relative": 1.0,
        "rmse_relative": _rmse(observed, predicted),
    }


def _fit_nonnegative_quadratic(rows: list[dict[str, Any]]) -> dict[str, float]:
    values = _normalized_observations(rows)
    xx = [[sum(q ** (i + j) for q, _ in values) for j in (1, 2)] for i in (1, 2)]
    xy = [sum((q ** i) * value for q, value in values) for i in (1, 2)]
    determinant = xx[0][0] * xx[1][1] - xx[0][1] * xx[1][0]
    candidates = [(0.0, 0.0)]
    if abs(determinant) > 1e-12:
        candidates.append((
            (xy[0] * xx[1][1] - xy[1] * xx[0][1]) / determinant,
            (xx[0][0] * xy[1] - xx[1][0] * xy[0]) / determinant,
        ))
    if xx[0][0] > 0:
        candidates.append((xy[0] / xx[0][0], 0.0))
    if xx[1][1] > 0:
        candidates.append((0.0, xy[1] / xx[1][1]))
    candidates = [(max(0.0, linear), max(0.0, quadratic)) for linear, quadratic in candidates]
    linear, quadratic = min(
        candidates,
        key=lambda pair: sum(
            (value - pair[0] * q - pair[1] * q * q) ** 2 for q, value in values
        ),
    )
    observed = [value for _, value in values]
    predicted = [linear * q + quadratic * q * q for q, _ in values]
    return {
        "linear_relative_per_q": linear,
        "quadratic_relative_per_q2": quadratic,
        "rmse_relative": _rmse(observed, predicted),
    }


def fit_delay_models(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rows = [
        dict(row) for row in rows
        if float(row.get("baseline_seconds") or 0.0) > 0
        and row.get("median_turnaround_seconds") is not None
    ]
    for row in rows:
        grouped[str(row.get("resource_class", "UNKNOWN")).upper()].append(row)
    positive_signal = any(
        q > 0 and slowdown_excess > 1e-9
        for row in rows
        for q, slowdown_excess in _normalized_observations([row])
    )
    if not positive_signal:
        return {
            "schema": "pact.delay-calibration.class-aware/v3",
            "status": "NO_IDENTIFIABLE_DELAY_CURVE",
            "primary_formula": "d_r(q)=alpha_r*q+beta_r; q=max(0,k/C-1)",
            "observation_count": len(rows),
            "classes": {},
        }

    classes: dict[str, Any] = {}
    for resource_class, observations in sorted(grouped.items()):
        affine = _fit_nonnegative_affine(observations)
        quadratic = _fit_nonnegative_quadratic(observations)
        q_values = [
            contention_q(int(row["k_requested"]), int(row["capacity_slots"]))
            for row in observations
        ]
        classes[resource_class] = {
            "baseline_policy": (
                "beta_r is the median k=1 turnaround for the same workload and "
                "literal capacity; it is never pooled across workloads"
            ),
            "affine_primary": affine,
            "quadratic_diagnostic": quadratic,
            "observations": len(observations),
            "valid_q_min": min(q_values) if q_values else 0.0,
            "valid_q_max": max(q_values) if q_values else 0.0,
            "valid_k_levels": sorted({int(row["k_requested"]) for row in observations}),
            "valid_capacity_levels": sorted({int(row["capacity_slots"]) for row in observations}),
        }
    return {
        "schema": "pact.delay-calibration.class-aware/v3",
        "status": "IDENTIFIABLE",
        "primary_formula": "d_r(q)=alpha_r*q+beta_r; q=max(0,k/C-1)",
        "parameter_mapping": (
            "beta_r is the workload/capacity k=1 baseline; alpha_r equals "
            "beta_r times the fitted class-level alpha_relative_per_q"
        ),
        "quadratic_formula": "diagnostic_slowdown_c(q)=1+linear_c*q+quadratic_c*q^2",
        "observation_count": len(rows),
        "classes": classes,
        "nonnegative_parameters": True,
        "historical_corpus_role": "workload prior only",
        "measurement_scope": "queue/service/turnaround remain separate outcomes",
    }


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = fraction * (len(ordered) - 1)
    lower = int(math.floor(index))
    upper = int(math.ceil(index))
    if lower == upper:
        return ordered[lower]
    weight = index - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def bootstrap_parameter_intervals(
    rows: Iterable[dict[str, Any]], *, iterations: int = 2000, seed: int = 20260911
) -> dict[str, Any]:
    """Cluster-bootstrap workloads within resource class for parameter uncertainty."""
    if iterations <= 0:
        raise ValueError("bootstrap iterations must be positive")
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for value in rows:
        row = dict(value)
        grouped[str(row.get("resource_class", "UNKNOWN")).upper()][
            str(row["workload_id"])
        ].append(row)
    rng = random.Random(seed)
    result: dict[str, Any] = {}
    for resource_class, by_workload in sorted(grouped.items()):
        workload_ids = sorted(by_workload)
        slopes: list[float] = []
        for _ in range(iterations):
            sampled: list[dict[str, Any]] = []
            for workload_id in rng.choices(workload_ids, k=len(workload_ids)):
                sampled.extend(by_workload[workload_id])
            fit = _fit_nonnegative_affine(sampled)
            slopes.append(fit["alpha_relative_per_q"])
        result[resource_class] = {
            "workload_clusters": len(workload_ids),
            "alpha_relative_per_q_95_interval": [
                _percentile(slopes, 0.025), _percentile(slopes, 0.975)
            ],
        }
    return {
        "method": "workload-cluster bootstrap of normalized slowdown within resource class",
        "iterations": iterations,
        "seed": seed,
        "classes": result,
    }


def predict_delay(
    model: dict[str, Any], resource_class: str, k_requested: int, capacity_slots: int,
    *, baseline_seconds: float | None = None,
) -> float:
    parameters = model.get("classes", {}).get(str(resource_class).upper())
    if not parameters:
        return 0.0
    q = contention_q(k_requested, capacity_slots)
    affine = parameters.get("affine_primary", {})
    if "alpha_relative_per_q" in affine:
        baseline = max(0.0, float(baseline_seconds or 0.0))
        if baseline <= 0:
            raise ValueError("normalized delay prediction requires a positive workload baseline")
        alpha_relative = max(0.0, float(affine.get("alpha_relative_per_q", 0.0)))
        return baseline * (1.0 + alpha_relative * q)

    # Read compatibility for v2 pilot artifacts.
    baseline = max(0.0, float(parameters.get("baseline_seconds", 0.0)))
    slope = max(0.0, float(affine.get("slope_seconds_per_q", 0.0)))
    return baseline + slope * q


def affine_parameters(
    model: dict[str, Any], resource_class: str, *, baseline_seconds: float,
    capacity_slots: int,
) -> dict[str, float]:
    """Expose proposal-facing alpha/beta values for q and saturated-k forms."""
    if baseline_seconds <= 0:
        raise ValueError("baseline_seconds must be positive")
    parameters = model.get("classes", {}).get(str(resource_class).upper(), {})
    alpha_relative = float(
        parameters.get("affine_primary", {}).get("alpha_relative_per_q", 0.0)
    )
    alpha_q = baseline_seconds * max(0.0, alpha_relative)
    return {
        "alpha_r_seconds_per_q": alpha_q,
        "beta_r_seconds": baseline_seconds,
        "saturated_alpha_seconds_per_k": alpha_q / capacity_slots,
        "saturated_beta_seconds": baseline_seconds - alpha_q,
    }
