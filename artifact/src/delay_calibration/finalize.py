"""Validate held-out performance and freeze consumer-ready delay parameters."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from ..data.common import sha256_file, utc_now, write_json
from .capacity import production_capacity_levels, validate_capacity_evidence
from .class_aware import affine_parameters, predict_delay


def _read_rows(path: Path) -> list[dict[str, Any]]:
    return pq.read_table(Path(path)).to_pylist()


def _monotonic_fraction(rows: list[dict[str, Any]]) -> float | None:
    groups: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[(str(row["workload_id"]), int(row["capacity_slots"]))].append(row)
    comparisons = successes = 0
    for group in groups.values():
        ordered = sorted(group, key=lambda row: int(row["k_requested"]))
        for left, right in zip(ordered, ordered[1:]):
            comparisons += 1
            successes += int(
                float(right["median_turnaround_seconds"])
                >= float(left["median_turnaround_seconds"])
            )
    return successes / comparisons if comparisons else None


def _grid_complete(
    rows: list[dict[str, Any]],
    workload_ids: list[str],
    capacities: tuple[int, int, int],
) -> bool:
    expected = {(capacity, k) for capacity in capacities for k in (1, 2, 4, 8)}
    observed: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for row in rows:
        observed[str(row["workload_id"])].append(
            (int(row["capacity_slots"]), int(row["k_requested"]))
        )
    return all(
        len(observed[workload_id]) == len(expected)
        and set(observed[workload_id]) == expected
        for workload_id in workload_ids
    )


def freeze_parameters(
    calibration_summary_path: Path,
    heldout_summary_path: Path,
    output_path: Path,
    *,
    cmax: int,
    cmax_mode: str,
    max_heldout_relative_mae: float,
    calibration_lock_path: Path,
    heldout_validation_path: Path,
    historical_profile_path: Path | None = None,
    workload_manifest_path: Path | None = None,
    capacity_evidence_path: Path | None = None,
) -> dict[str, Any]:
    if cmax < 2 or cmax % 2:
        raise ValueError("C_max must be an even integer >=2 so 0.5x, 1x and 2x map to literal slots")
    if cmax_mode != "measured":
        raise ValueError("production finalization requires measured C_max")
    if not 0 < max_heldout_relative_mae < 1:
        raise ValueError("max_heldout_relative_mae must be between zero and one")
    if capacity_evidence_path is None:
        raise ValueError("measured C_max requires --capacity-evidence")
    capacity_evidence = json.loads(Path(capacity_evidence_path).read_text(encoding="utf-8"))
    measured_cmax = validate_capacity_evidence(capacity_evidence)
    if measured_cmax != cmax:
        raise ValueError("C_max differs from the measured capacity evidence")
    required_capacities = production_capacity_levels(cmax)

    calibration = _read_rows(calibration_summary_path)
    heldout = _read_rows(heldout_summary_path)
    if not calibration or not heldout:
        raise ValueError("calibration and held-out summaries must both contain rows")
    calibration_lock_path = Path(calibration_lock_path)
    if not calibration_lock_path.exists():
        raise ValueError(f"calibration model lock does not exist: {calibration_lock_path}")
    calibration_lock = json.loads(calibration_lock_path.read_text(encoding="utf-8"))
    if calibration_lock.get("schema") != "pact.delay-calibration.model-lock/v1":
        raise ValueError("calibration model lock schema is invalid")
    if calibration_lock.get("locked") is not True:
        raise ValueError("calibration model is not locked")
    calibration_sha256 = sha256_file(calibration_summary_path)
    if calibration_lock.get("summary_sha256") != calibration_sha256:
        raise ValueError("calibration summary does not match the locked model")
    heldout_validation_path = Path(heldout_validation_path)
    if not heldout_validation_path.exists():
        raise ValueError(f"held-out validation artifact does not exist: {heldout_validation_path}")
    heldout_validation = json.loads(heldout_validation_path.read_text(encoding="utf-8"))
    if heldout_validation.get("INSTRUMENTATION_GATE") != "PASS":
        raise ValueError("held-out instrumentation gate did not pass")
    heldout_sha256 = sha256_file(heldout_summary_path)
    if heldout_validation.get("summary_sha256") != heldout_sha256:
        raise ValueError("held-out summary does not match its validation artifact")
    for key, path in (
        ("workload_manifest_sha256", workload_manifest_path),
        ("historical_profile_sha256", historical_profile_path),
    ):
        frozen = calibration_lock.get(key)
        if frozen is not None and (path is None or sha256_file(path) != frozen):
            raise ValueError(f"{key.removesuffix('_sha256')} changed after calibration lock")
    preregistration = calibration_lock.get("preregistration", {})
    if preregistration.get("C_max") != cmax:
        raise ValueError("C_max does not match the value frozen before held-out execution")
    if preregistration.get("cmax_mode") != cmax_mode:
        raise ValueError("cmax_mode does not match the value frozen before held-out execution")
    if preregistration.get("max_heldout_relative_mae") != max_heldout_relative_mae:
        raise ValueError(
            "held-out MAE threshold does not match the value frozen before held-out execution"
        )
    frozen_capacity_sha256 = preregistration.get("capacity_evidence_sha256")
    observed_capacity_sha256 = sha256_file(capacity_evidence_path)
    if frozen_capacity_sha256 != observed_capacity_sha256:
        raise ValueError("capacity evidence does not match the pre-registered artifact")
    calibration_ids = sorted({str(row["workload_id"]) for row in calibration})
    heldout_ids = sorted({str(row["workload_id"]) for row in heldout})
    calibration_repositories = {str(row.get("repository_id") or "") for row in calibration}
    heldout_repositories = {str(row.get("repository_id") or "") for row in heldout}
    if preregistration.get("heldout_workload_ids") != heldout_ids:
        raise ValueError("held-out workload IDs do not match the pre-registered set")
    if preregistration.get("heldout_repository_ids") != sorted(heldout_repositories):
        raise ValueError("held-out repository IDs do not match the pre-registered set")
    model = calibration_lock.get("model", {})
    absolute_errors: list[float] = []
    relative_errors: list[float] = []
    predictions: list[dict[str, Any]] = []
    for row in heldout:
        observed = float(row["median_turnaround_seconds"])
        predicted = predict_delay(
            model,
            str(row.get("resource_class", "UNKNOWN")),
            int(row["k_requested"]),
            int(row["capacity_slots"]),
            baseline_seconds=float(row.get("baseline_seconds") or 0.0),
        )
        error = abs(observed - predicted)
        absolute_errors.append(error)
        if observed > 0:
            relative_errors.append(error / observed)
        predictions.append({
            "workload_id": row["workload_id"],
            "resource_class": row.get("resource_class"),
            "capacity_slots": row["capacity_slots"],
            "k_requested": row["k_requested"],
            "observed_seconds": observed,
            "predicted_seconds": predicted,
            "absolute_error_seconds": error,
            "relative_error": error / observed if observed > 0 else None,
        })

    relative_mae = sum(relative_errors) / len(relative_errors) if relative_errors else None
    all_summary_rows = calibration + heldout
    proposal_parameters: list[dict[str, Any]] = []
    seen_parameter_keys: set[tuple[str, int]] = set()
    for row in all_summary_rows:
        key = (str(row["workload_id"]), int(row["capacity_slots"]))
        if key in seen_parameter_keys:
            continue
        seen_parameter_keys.add(key)
        baseline = float(row.get("baseline_seconds") or 0.0)
        if baseline <= 0:
            continue
        proposal_parameters.append({
            "workload_id": key[0],
            "repository_id": str(row.get("repository_id") or ""),
            "resource_class": str(row.get("resource_class", "UNKNOWN")).upper(),
            "capacity_slots": key[1],
            **affine_parameters(
                model,
                str(row.get("resource_class", "UNKNOWN")),
                baseline_seconds=baseline,
                capacity_slots=key[1],
            ),
        })

    gates = {
        "six_calibration_workloads": len(calibration_ids) == 6,
        "six_calibration_repositories": len(calibration_repositories) == 6,
        "two_heldout_workloads": len(heldout_ids) == 2,
        "two_heldout_repositories": len(heldout_repositories) == 2,
        "calibration_grid_complete": _grid_complete(
            calibration, calibration_ids, required_capacities
        ),
        "heldout_grid_complete": _grid_complete(
            heldout, heldout_ids, required_capacities
        ),
        "proposal_capacity_levels_measured": (
            sorted({int(row["capacity_slots"]) for row in calibration})
            == sorted(required_capacities)
            and sorted({int(row["capacity_slots"]) for row in heldout})
            == sorted(required_capacities)
        ),
        "repository_disjoint": (
            "" not in calibration_repositories
            and "" not in heldout_repositories
            and not bool(calibration_repositories & heldout_repositories)
        ),
        "model_identifiable": model.get("status") == "IDENTIFIABLE",
        "heldout_predictions_present": bool(predictions),
        "positive_workload_capacity_baselines": (
            len(proposal_parameters)
            == len(calibration_ids + heldout_ids) * len(required_capacities)
        ),
        "heldout_relative_mae_within_preregistered_limit": (
            relative_mae is not None and relative_mae <= max_heldout_relative_mae
        ),
    }
    final = all(gates.values())

    lineage: dict[str, Any] = {
        "calibration_summary": {
            "path": str(Path(calibration_summary_path).resolve()),
            "sha256": calibration_sha256,
        },
        "heldout_summary": {
            "path": str(Path(heldout_summary_path).resolve()),
            "sha256": heldout_sha256,
        },
        "calibration_lock": {
            "path": str(calibration_lock_path.resolve()),
            "sha256": sha256_file(calibration_lock_path),
        },
        "heldout_validation": {
            "path": str(heldout_validation_path.resolve()),
            "sha256": sha256_file(heldout_validation_path),
        },
    }
    for name, path in (
        ("historical_profile", historical_profile_path),
        ("workload_manifest", workload_manifest_path),
    ):
        if path is not None:
            lineage[name] = {"path": str(Path(path).resolve()), "sha256": sha256_file(path)}
    if capacity_evidence_path is not None:
        lineage["capacity_evidence"] = {
            "path": str(Path(capacity_evidence_path).resolve()),
            "sha256": sha256_file(capacity_evidence_path),
        }

    payload = {
        "schema": "pact.delay-parameters/v1",
        "status": "FINAL" if final else "NOT_FINAL",
        "generated_at": utc_now(),
        "no_final_parameters_claimed": not final,
        "historical_corpus_role": "workload prior and plausibility reference only",
        "measurement_source": "controlled concurrency pilot",
        "primary_metric": "turnaround_seconds",
        "model": model,
        "development_provenance": calibration_lock.get("development_provenance"),
        "calibration_execution_reused": calibration_lock.get(
            "calibration_execution_reused", False
        ),
        "proposal_affine_parameters": {
            "q_formula": "d_r(q)=alpha_r*q+beta_r; q=max(0,k/C-1)",
            "saturated_k_formula": "d_r(k,C)=saturated_alpha*k+saturated_beta for k>C",
            "parameters": sorted(
                proposal_parameters,
                key=lambda value: (value["workload_id"], value["capacity_slots"]),
            ),
        },
        "parameter_uncertainty": calibration_lock.get("parameter_uncertainty"),
        "capacity": {
            "C_max": cmax,
        "mode": "measured",
            "frozen_before_heldout": True,
            "literal_capacity_levels": {
                "0.5x": required_capacities[0],
                "1x": required_capacities[1],
                "2x": required_capacities[2],
            },
        },
        "valid_domain": {
            "k_min": min(int(row["k_requested"]) for row in calibration),
            "k_max": max(int(row["k_requested"]) for row in calibration),
            "capacity_slots": sorted(
                {int(row["capacity_slots"]) for row in calibration}
            ),
            "extrapolation_permitted": False,
            "integration_rule": "PACT must reject occupancy above k_max or a capacity outside capacity_slots unless a stress-validation artifact extends the domain",
        },
        "calibration_workloads": calibration_ids,
        "heldout_workloads": heldout_ids,
        "heldout_validation": {
            "mae_seconds": sum(absolute_errors) / len(absolute_errors) if absolute_errors else None,
            "relative_mae": relative_mae,
            "maximum_allowed_relative_mae": max_heldout_relative_mae,
            "monotonic_fraction": _monotonic_fraction(heldout),
            "predictions": predictions,
        },
        "gates": gates,
        "lineage": lineage,
        "sd_d": {
            "status": "NOT_ESTIMATED_BY_DELAY_PILOT",
            "note": "Estimate the paired repository-level throughput difference at the registered interim check; TravisTorrent duration variability is only a planning proxy.",
        },
    }
    write_json(output_path, payload)
    return payload
