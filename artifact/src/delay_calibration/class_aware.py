"""Capacity-aware, resource-class delay models for the approved pilot."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable


RESOURCE_CLASSES = ("CPU_ANALYSIS", "TEST_CI", "HEAVY_FILESYSTEM")


def contention_q(k_requested: int, capacity_slots: int) -> float:
    if capacity_slots <= 0:
        raise ValueError("capacity_slots must be positive")
    return max(0.0, float(k_requested) / float(capacity_slots) - 1.0)


def _fit_nonnegative(rows: list[dict[str, Any]]) -> tuple[float, float]:
    values = [(contention_q(int(row["k_requested"]), int(row["capacity_slots"])), max(0.0, float(row.get("delta_delay_seconds", 0.0)))) for row in rows]
    if not values:
        return 0.0, 0.0
    # Nonnegative least squares for [q, q^2].  The two-dimensional closed
    # form is sufficient here; boundary candidates cover singular designs.
    xx = [[sum(q ** (i + j) for q, _ in values) for j in (1, 2)] for i in (1, 2)]
    xy = [sum((q ** i) * y for q, y in values) for i in (1, 2)]
    determinant = xx[0][0] * xx[1][1] - xx[0][1] * xx[1][0]
    candidates = [(0.0, 0.0)]
    if abs(determinant) > 1e-12:
        candidates.append(((xy[0] * xx[1][1] - xy[1] * xx[0][1]) / determinant,
                           (xx[0][0] * xy[1] - xx[1][0] * xy[0]) / determinant))
    denom_alpha = xx[0][0]
    denom_beta = xx[1][1]
    if denom_alpha > 0:
        candidates.append((xy[0] / denom_alpha, 0.0))
    if denom_beta > 0:
        candidates.append((0.0, xy[1] / denom_beta))
    candidates = [(max(0.0, alpha), max(0.0, beta)) for alpha, beta in candidates]
    return min(candidates, key=lambda pair: sum((y - pair[0] * q - pair[1] * q * q) ** 2 for q, y in values))


def fit_delay_models(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rows = [dict(row) for row in rows]
    for row in rows:
        grouped[str(row.get("resource_class", "UNKNOWN")).upper()].append(row)
    positive_signal = any(
        contention_q(int(row["k_requested"]), int(row["capacity_slots"])) > 0 and float(row.get("delta_delay_seconds", 0.0)) > 1e-9
        for row in rows
    )
    if not positive_signal:
        return {
            "schema": "pact.delay-calibration.class-aware/v1",
            "status": "NO_IDENTIFIABLE_DELAY_CURVE",
            "formula": "d_r(k,C)=alpha_r*q+beta_r*q^2; q=max(0,k/C-1)",
            "observation_count": len(rows),
            "classes": {},
        }
    classes = {}
    for resource_class, observations in sorted(grouped.items()):
        alpha, beta = _fit_nonnegative(observations)
        residuals = []
        for row in observations:
            q = contention_q(int(row["k_requested"]), int(row["capacity_slots"]))
            predicted = alpha * q + beta * q * q
            residuals.append(float(row.get("delta_delay_seconds", 0.0)) - predicted)
        classes[resource_class] = {
            "alpha": alpha,
            "beta": beta,
            "observations": len(observations),
            "rmse_seconds": math.sqrt(sum(value * value for value in residuals) / len(residuals)) if residuals else 0.0,
        }
    return {
        "schema": "pact.delay-calibration.class-aware/v1",
        "status": "IDENTIFIABLE",
        "formula": "d_r(k,C)=alpha_r*q+beta_r*q^2; q=max(0,k/C-1)",
        "observation_count": len(rows),
        "classes": classes,
        "nonnegative_parameters": True,
        "measurement_scope": "queue/service/turnaround must remain separate inputs",
    }


def predict_delay(model: dict[str, Any], resource_class: str, k_requested: int, capacity_slots: int) -> float:
    parameters = model.get("classes", {}).get(str(resource_class).upper())
    if not parameters:
        return 0.0
    q = contention_q(k_requested, capacity_slots)
    return max(0.0, float(parameters.get("alpha", 0.0)) * q + float(parameters.get("beta", 0.0)) * q * q)
