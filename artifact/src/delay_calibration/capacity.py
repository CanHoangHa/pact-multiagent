"""Pre-registered controlled measurement of the nominal CI capacity."""

from __future__ import annotations

from collections import defaultdict
from statistics import median
from typing import Any, Iterable


CAPACITY_EVIDENCE_SCHEMA = "pact.delay-calibration.capacity-evidence/v1"
CAPACITY_SWEEP_LEVELS = (1, 2, 4, 8)
CAPACITY_K_LEVELS = (1, 2, 4, 8)
CMAX_CANDIDATES = (2, 4)
DEFAULT_SATURATION_IMPROVEMENT_THRESHOLD = 0.10
DEFAULT_MAX_HELDOUT_RELATIVE_MAE = 0.20


def production_capacity_levels(cmax: int) -> tuple[int, int, int]:
    """Map the proposal's 0.5x/1x/2x factors to literal worker slots."""
    if cmax < 2 or cmax % 2:
        raise ValueError("C_max must be an even integer >=2")
    return cmax // 2, cmax, cmax * 2


def derive_capacity_evidence(
    summary_rows: Iterable[dict[str, Any]],
    *,
    saturation_improvement_threshold: float = DEFAULT_SATURATION_IMPROVEMENT_THRESHOLD,
) -> dict[str, Any]:
    """Choose the first measured capacity whose doubling gains under 10%.

    Selection uses only calibration repositories.  For candidate C, comparisons
    use saturated cells (k > C) also measured at 2C.  The median relative
    turnaround reduction across workload/k pairs must be below the locked
    threshold.  The largest measured capacity is kept as evidence for the 2x
    production level; it is never selected without a measured doubling.
    """
    if not 0 < saturation_improvement_threshold < 1:
        raise ValueError("saturation improvement threshold must be between zero and one")
    rows = [dict(row) for row in summary_rows]
    if not rows:
        raise ValueError("capacity evidence requires non-empty summary rows")

    workload_ids = sorted({str(row["workload_id"]) for row in rows})
    if len(workload_ids) != 6:
        raise ValueError("capacity sweep requires exactly six calibration workloads")
    if any(str(row.get("fold", "calibration")) not in {"", "calibration"} for row in rows):
        raise ValueError("held-out rows must not enter capacity selection")

    lookup: dict[tuple[str, int, int], float] = {}
    observed_pairs: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for row in rows:
        workload_id = str(row["workload_id"])
        capacity = int(row["capacity_slots"])
        k_requested = int(row["k_requested"])
        turnaround = float(row["median_turnaround_seconds"])
        if turnaround <= 0:
            raise ValueError("capacity evidence requires positive turnaround measurements")
        key = (workload_id, capacity, k_requested)
        if key in lookup:
            raise ValueError(f"duplicate capacity summary row: {key}")
        lookup[key] = turnaround
        observed_pairs[workload_id].add((capacity, k_requested))

    expected_pairs = {
        (capacity, k_requested)
        for capacity in CAPACITY_SWEEP_LEVELS
        for k_requested in CAPACITY_K_LEVELS
    }
    missing = {
        workload_id: sorted(expected_pairs - observed_pairs[workload_id])
        for workload_id in workload_ids
        if observed_pairs[workload_id] != expected_pairs
    }
    if missing:
        raise ValueError(f"capacity sweep grid is incomplete: {missing}")

    candidate_results: list[dict[str, Any]] = []
    selected_cmax: int | None = None
    for candidate in CMAX_CANDIDATES:
        doubled = candidate * 2
        comparisons: list[dict[str, Any]] = []
        improvements: list[float] = []
        for workload_id in workload_ids:
            for k_requested in CAPACITY_K_LEVELS:
                if k_requested <= candidate:
                    continue
                lower = lookup[(workload_id, candidate, k_requested)]
                higher = lookup[(workload_id, doubled, k_requested)]
                improvement = max(0.0, (lower - higher) / lower)
                improvements.append(improvement)
                comparisons.append({
                    "workload_id": workload_id,
                    "k_requested": k_requested,
                    "capacity_slots": candidate,
                    "doubled_capacity_slots": doubled,
                    "turnaround_seconds": lower,
                    "doubled_turnaround_seconds": higher,
                    "relative_improvement": improvement,
                })
        aggregate = median(improvements)
        saturated = aggregate < saturation_improvement_threshold
        candidate_results.append({
            "candidate_C_max": candidate,
            "comparison_count": len(improvements),
            "median_relative_improvement_when_doubled": aggregate,
            "below_saturation_threshold": saturated,
            "comparisons": comparisons,
        })
        if selected_cmax is None and saturated:
            selected_cmax = candidate

    measured = selected_cmax is not None
    return {
        "schema": CAPACITY_EVIDENCE_SCHEMA,
        "status": "MEASURED" if measured else "INCONCLUSIVE",
        "C_max": selected_cmax,
        "cmax_mode": "measured",
        "selection_rule": (
            "smallest even candidate C with median turnaround improvement below "
            "the locked threshold when capacity doubles to 2C, using only k>C cells"
        ),
        "saturation_improvement_threshold": saturation_improvement_threshold,
        "tested_capacity_levels": list(CAPACITY_SWEEP_LEVELS),
        "tested_k_levels": list(CAPACITY_K_LEVELS),
        "calibration_workload_ids": workload_ids,
        "candidate_results": candidate_results,
        "production_capacity_levels": (
            list(production_capacity_levels(selected_cmax)) if measured else None
        ),
        "heldout_rows_used": False,
        "requires_extended_sweep": not measured,
    }


def validate_capacity_evidence(payload: dict[str, Any]) -> int:
    if payload.get("schema") != CAPACITY_EVIDENCE_SCHEMA:
        raise ValueError("capacity evidence schema is invalid")
    if payload.get("status") != "MEASURED":
        raise ValueError("capacity evidence is not conclusive")
    if payload.get("cmax_mode") != "measured":
        raise ValueError("production calibration requires measured C_max")
    if payload.get("heldout_rows_used") is not False:
        raise ValueError("capacity evidence must not use held-out rows")
    cmax = int(payload.get("C_max") or 0)
    expected = list(production_capacity_levels(cmax))
    if payload.get("production_capacity_levels") != expected:
        raise ValueError("capacity evidence has inconsistent production levels")
    tested = {int(value) for value in payload.get("tested_capacity_levels", [])}
    if not set(expected).issubset(tested):
        raise ValueError("capacity evidence did not measure every production capacity level")
    return cmax
