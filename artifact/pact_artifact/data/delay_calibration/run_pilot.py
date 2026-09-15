from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json
from .analyze_pilot import analyze_pilot
from .capacity import (
    DEFAULT_MAX_HELDOUT_RELATIVE_MAE,
    DEFAULT_SATURATION_IMPROVEMENT_THRESHOLD,
    derive_capacity_evidence,
    production_capacity_levels,
    validate_capacity_evidence,
)
from .class_aware import bootstrap_parameter_intervals, fit_delay_models
from .design import (
    build_capacity_sweep_design,
    build_main_design,
    build_micro_design,
    randomized_execution_order,
)
from .harness import _code_commit_sha, run_cell
from .historical_profile import build_profile
from .finalize import freeze_parameters
from .models import ExperimentCell, PilotDesign, WorkloadSpec
from .resource_probe import probe_resources
from .validate import instrumentation_gate, validate_attempt_rows, validate_cells
from .workload_select import (
    check_workload_environment,
    load_workload_manifest,
    screen_k1_baselines,
    validate_workloads,
)


def inspect_resources(output_root: Path) -> dict[str, Any]:
    return probe_resources(output_root)


def _prepare_output_root(path: Path) -> Path:
    path = Path(path).expanduser().resolve()
    if path.exists() and any(path.iterdir()):
        raise ValueError(f"output root must be empty: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _prepare_blocked_output_root(path: Path, *, resume: bool) -> Path:
    path = Path(path).expanduser().resolve()
    if resume:
        path.mkdir(parents=True, exist_ok=True)
        return path
    return _prepare_output_root(path)


def _write_design(design: PilotDesign, output_root: Path, name: str) -> Path:
    path = output_root / f"pilot_design_{name}.json"
    payload = design.as_dict()
    payload.update({
        "generated_at": utc_now(),
        "output_root": str(output_root),
        "code_commit_sha": _code_commit_sha(),
        "execution_order": [cell.cell_id for cell in randomized_execution_order(design)],
    })
    write_json(path, payload)
    return path


SUMMARY_SCHEMA = pa.schema([
    ("workload_id", pa.string()), ("repository_id", pa.string()), ("resource_class", pa.string()), ("runtime_class", pa.string()),
    ("size_stratum", pa.string()), ("capacity_slots", pa.int64()), ("k_requested", pa.int64()), ("n", pa.int64()),
    ("median_queue_seconds", pa.float64()), ("median_service_seconds", pa.float64()), ("median_turnaround_seconds", pa.float64()),
    ("p95_queue_seconds", pa.float64()), ("p95_service_seconds", pa.float64()), ("p95_turnaround_seconds", pa.float64()),
    ("turnaround_mad_seconds", pa.float64()), ("baseline_seconds", pa.float64()), ("delta_delay_seconds", pa.float64()),
    ("slowdown", pa.float64()),
])


def _write_rows(rows: list[dict[str, Any]], path: Path, schema: pa.Schema | None = None) -> None:
    if not rows and schema is None:
        raise ValueError("cannot write an empty pilot run table without a schema")
    table = pa.Table.from_pylist(rows, schema=schema) if schema is not None else pa.Table.from_pylist(rows)
    pq.write_table(table, path, compression="zstd")


def _blocked_micro(output_root: Path, reason: str, workloads: list[WorkloadSpec], block_reason: str) -> int:
    output_root = _prepare_output_root(output_root)
    result = {
        "schema": "pact.delay_calibration.validation/v1",
        "status": "blocked_before_execution",
        "reason": reason,
        "EXECUTION_STATUS": "BLOCKED",
        "BLOCK_REASON": block_reason,
        "INSTRUMENTATION_GATE": "NOT_EVALUATED",
        "MAIN_PILOT_READY": "NOT_EVALUATED",
        "expected_cells": 16,
        "completed_cells": 0,
        "request_rows": 0,
        "failed_requests": 0,
        "retries": 0,
        "k_levels": [1, 2, 4, 8],
        "capacity_levels": [1],
        "workloads": [workload.workload_id for workload in workloads],
        "subprocesses_started": False,
    }
    write_json(output_root / "micro_pilot_validation.json", result)
    print(json.dumps(result, indent=2))
    return 2


def _screen(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    output_root = _prepare_output_root(args.output_root)
    environment_errors = check_workload_environment(workloads)
    if environment_errors:
        result = {"status": "blocked_before_execution", "reason": "; ".join(environment_errors), "EXECUTION_STATUS": "BLOCKED", "BLOCK_REASON": "REPOSITORY_PREFLIGHT_FAILED", "INSTRUMENTATION_GATE": "NOT_EVALUATED", "MAIN_PILOT_READY": "NOT_EVALUATED", "measured_repetitions": args.repetitions, "subprocesses_started": False}
        write_json(output_root / "phase0_screening.json", result)
        print(json.dumps(result, indent=2))
        return 2
    resources = inspect_resources(output_root)
    if not resources["measured_execution_allowed"]:
        result = {
            "status": "blocked_before_execution",
            "reason": resources.get("reason", "resource preflight did not permit measured execution"),
            "EXECUTION_STATUS": "BLOCKED",
            "BLOCK_REASON": "MERGEBENCH_CONTAMINATION" if resources.get("mergebench_load_warning") else "RESOURCE_PREFLIGHT_FAILED",
            "INSTRUMENTATION_GATE": "NOT_EVALUATED",
            "MAIN_PILOT_READY": "NOT_EVALUATED",
            "measured_repetitions": args.repetitions,
            "resources": resources,
            "subprocesses_started": False,
        }
        write_json(output_root / "phase0_screening.json", result)
        print(json.dumps(result, indent=2))
        return 2

    def runner(workload: WorkloadSpec, repetition: int, warmup: bool) -> dict[str, Any]:
        cell = ExperimentCell(
            f"screen:{workload.workload_id}:r{repetition}", f"screen:{workload.workload_id}:r{repetition}", "screen",
            workload.workload_id, workload.repository_id, workload.repository_commit, 1, 1, repetition,
            workload.fold, args.seed, (1,),
        )
        rows = run_cell(cell, workload, output_root / "screen", max_attempts=1)
        return rows[0]

    result = screen_k1_baselines(workloads, runner, measured_repetitions=args.repetitions, warmup=args.warmup)
    result.update({"phase": "screen", "seed": args.seed, "resources": resources, "generated_at": utc_now(), "EXECUTION_STATUS": "COMPLETED", "BLOCK_REASON": None, "INSTRUMENTATION_GATE": "NOT_EVALUATED", "MAIN_PILOT_READY": "NOT_EVALUATED"})
    write_json(output_root / "phase0_screening.json", result)
    print(json.dumps(result, indent=2))
    return 0


def _micro(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    if len(workloads) != 2:
        return _blocked_micro(args.output_root, "micro pilot requires exactly two validated workloads", workloads, "MICRO_REQUIRES_TWO_WORKLOADS")
    environment_errors = check_workload_environment(workloads)
    if environment_errors:
        return _blocked_micro(args.output_root, "; ".join(environment_errors), workloads, "REPOSITORY_PREFLIGHT_FAILED")
    resources = inspect_resources(args.output_root)
    if not resources["measured_execution_allowed"]:
        return _blocked_micro(args.output_root, resources.get("reason", "resource preflight did not permit measured execution"), workloads, "MERGEBENCH_CONTAMINATION" if resources.get("mergebench_load_warning") else "RESOURCE_PREFLIGHT_FAILED")
    if not args.screening.exists():
        return _blocked_micro(args.output_root, f"Phase 0 screening is required before micro pilot: {args.screening}", workloads, "PHASE0_REQUIRED")
    screening = json.loads(args.screening.read_text(encoding="utf-8"))
    screening_workloads = screening.get("workloads", {})
    if not all(screening_workloads.get(workload.workload_id, {}).get("stable") for workload in workloads):
        return _blocked_micro(args.output_root, "micro pilot requires stable measured k=1 baselines for every workload", workloads, "PHASE0_NOT_ACCEPTED")
    output_root = _prepare_output_root(args.output_root)
    design = build_micro_design(workloads, seed=args.seed)
    _write_design(design, output_root, "micro")
    lookup = {workload.workload_id: workload for workload in workloads}
    rows: list[dict[str, Any]] = []
    for cell in randomized_execution_order(design):
        rows.extend(run_cell(cell, lookup[cell.workload_id], output_root / "requests", max_attempts=args.max_attempts))
    _write_rows(rows, output_root / "micro_pilot_runs.parquet")
    gate = instrumentation_gate(rows, design, screening_workloads)
    analysis = analyze_pilot(rows, design)
    _write_rows(analysis["summary"], output_root / "micro_pilot_summary.parquet", SUMMARY_SCHEMA)
    write_json(output_root / "micro_pilot_validation.json", {**gate, "resources": resources, "design": design.as_dict()})
    write_json(output_root / "micro_pilot_fit.json", analysis)
    print(json.dumps({**gate, "resources": resources}, indent=2))
    return 0


def _dry_run(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    output_root = _prepare_output_root(args.output_root)
    try:
        if args.phase == "micro":
            design = build_micro_design(workloads, seed=args.seed)
        else:
            _, cmax = _load_capacity_evidence(args.capacity_evidence)
            design = build_main_design(
                workloads,
                capacities=production_capacity_levels(cmax),
                seed=args.seed,
            )
    except ValueError as exc:
        result = {"status": "blocked", "phase": args.phase, "reason": str(exc), "subprocesses_started": False, "workloads_found": len(workloads)}
        write_json(output_root / f"pilot_design_{args.phase}.json", result)
        print(json.dumps(result, indent=2))
        return 0
    _write_design(design, output_root, args.phase)
    print(json.dumps({"status": "dry_run", "phase": args.phase, "cell_count": len(design.cells), "request_row_count": sum(len(cell.request_indices) for cell in design.cells)}, indent=2))
    return 0


def _main_design(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    output_root = _prepare_output_root(args.output_root)
    try:
        evidence, cmax = _load_capacity_evidence(args.capacity_evidence)
        capacities = production_capacity_levels(cmax)
        design = build_main_design(workloads, capacities=capacities, seed=args.seed)
    except ValueError as exc:
        result = {"status": "blocked", "phase": "main", "reason": str(exc), "execution_started": False, "required_cells": 288, "required_request_rows": 1080}
        write_json(output_root / "pilot_design_main.json", result)
        print(json.dumps(result, indent=2))
        return 0
    path = _write_design(design, output_root, "main")
    command = f"python -m pact_artifact.data.delay_calibration.run_pilot main-design --manifest {args.manifest} --capacity-evidence {args.capacity_evidence} --output-root {args.output_root} --seed {args.seed}"
    config = {
        "status": "design_only",
        "cells": len(design.cells),
        "request_rows": sum(len(cell.request_indices) for cell in design.cells),
        "C_max": cmax,
        "cmax_mode": "measured",
        "literal_capacities": list(capacities),
        "capacity_evidence_sha256": sha256_file(args.capacity_evidence),
        "capacity_selection_rule": evidence.get("selection_rule"),
        "command_to_review": command,
        "design_path": str(path),
        "execution_started": False,
    }
    write_json(output_root / "main_pilot_execution_config.json", config)
    print(json.dumps({**config, "design": str(path)}, indent=2))
    return 0


def _capacity_design(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    output_root = _prepare_output_root(args.output_root)
    calibration = [workload for workload in workloads if workload.fold == "calibration"]
    try:
        design = build_capacity_sweep_design(
            calibration, repetitions=args.repetitions, seed=args.seed
        )
    except ValueError as exc:
        result = {
            "status": "blocked",
            "phase": "capacity-sweep",
            "reason": str(exc),
            "execution_started": False,
            "required_cells": 288,
            "required_request_rows": 1080,
        }
        write_json(output_root / "pilot_design_capacity_sweep.json", result)
        print(json.dumps(result, indent=2))
        return 0
    path = _write_design(design, output_root, "capacity_sweep")
    payload = {
        "schema": "pact.delay-calibration.capacity-preregistration/v1",
        "status": "design_only",
        "design": str(path),
        "cells": len(design.cells),
        "request_rows": sum(len(cell.request_indices) for cell in design.cells),
        "literal_capacities": list(design.capacities),
        "k_levels": list(design.k_levels),
        "heldout_workloads_included": False,
        "saturation_improvement_threshold": args.saturation_improvement_threshold,
        "workload_manifest_sha256": sha256_file(args.manifest),
        "seed": args.seed,
        "repetitions": args.repetitions,
        "execution_started": False,
    }
    write_json(output_root / "capacity_sweep_execution_config.json", payload)
    print(json.dumps(payload, indent=2))
    return 0


def _subset_design(design: PilotDesign, fold: str) -> PilotDesign:
    cells = tuple(cell for cell in design.cells if cell.fold == fold)
    workload_ids = tuple(dict.fromkeys(cell.workload_id for cell in cells))
    return PilotDesign(
        phase=f"main-{fold}",
        seed=design.seed,
        k_levels=design.k_levels,
        capacities=design.capacities,
        repetitions=design.repetitions,
        cells=cells,
        workload_ids=workload_ids,
    )


def _read_json_gate(path: Path, *, field: str, expected: Any) -> dict[str, Any]:
    if not path.exists():
        raise ValueError(f"required gate artifact does not exist: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get(field) != expected:
        raise ValueError(f"gate {path} requires {field}={expected!r}; observed {payload.get(field)!r}")
    return payload


def _load_capacity_evidence(path: Path | None) -> tuple[dict[str, Any], int]:
    if path is None or not path.exists():
        raise ValueError("production design requires an existing --capacity-evidence artifact")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload, validate_capacity_evidence(payload)


def _capacity_sweep(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    errors = validate_workloads(workloads, expected_count=8)
    calibration = [workload for workload in workloads if workload.fold == "calibration"]
    heldout = [workload for workload in workloads if workload.fold == "held_out"]
    if len(calibration) != 6 or len(heldout) != 2:
        errors.append("capacity sweep requires a six-calibration/two-held-out manifest")
    if len({workload.repository_id for workload in calibration}) != 6:
        errors.append("capacity sweep requires six distinct calibration repositories")
    for workload in calibration:
        if not re.fullmatch(r"[0-9a-fA-F]{40}", workload.repository_commit):
            errors.append(
                f"{workload.workload_id}: capacity sweep requires a full 40-hex commit SHA"
            )
    capacity_preregistration: dict[str, Any] = {}
    if (
        args.capacity_preregistration is None
        or not args.capacity_preregistration.exists()
    ):
        errors.append(
            "capacity sweep requires --capacity-preregistration generated by capacity-design"
        )
    else:
        capacity_preregistration = json.loads(
            args.capacity_preregistration.read_text(encoding="utf-8")
        )
        if capacity_preregistration.get("schema") != (
            "pact.delay-calibration.capacity-preregistration/v1"
        ):
            errors.append("capacity preregistration schema is invalid")
        if capacity_preregistration.get("workload_manifest_sha256") != sha256_file(
            args.manifest
        ):
            errors.append("manifest differs from the capacity preregistration")
        if capacity_preregistration.get("seed") != args.seed:
            errors.append("seed differs from the capacity preregistration")
        if capacity_preregistration.get("repetitions") != args.repetitions:
            errors.append("repetitions differ from the capacity preregistration")
        if capacity_preregistration.get("saturation_improvement_threshold") != (
            args.saturation_improvement_threshold
        ):
            errors.append("saturation threshold differs from the capacity preregistration")
    try:
        _read_json_gate(args.micro_validation, field="MAIN_PILOT_READY", expected="YES")
        screening = _read_json_gate(
            args.screening, field="EXECUTION_STATUS", expected="COMPLETED"
        )
    except ValueError as exc:
        errors.append(str(exc))
        screening = {"workloads": {}}
    for workload in calibration:
        if not screening.get("workloads", {}).get(workload.workload_id, {}).get("stable"):
            errors.append(f"{workload.workload_id}: stable phase-0 baseline is required")
    if args.historical_profile is None or not args.historical_profile.exists():
        errors.append("capacity sweep requires --historical-profile generated from TravisTorrent")
    else:
        profile = json.loads(args.historical_profile.read_text(encoding="utf-8"))
        if profile.get("schema") != "pact.travistorrent.historical-profile/v1":
            errors.append("historical profile schema is invalid")
    errors.extend(check_workload_environment(calibration))
    if errors:
        output_root = _prepare_blocked_output_root(args.output_root, resume=args.resume)
        payload = {
            "schema": "pact.delay_calibration.validation/v1",
            "EXECUTION_STATUS": "BLOCKED",
            "BLOCK_REASON": "CAPACITY_SWEEP_PREFLIGHT_FAILED",
            "errors": errors,
            "heldout_workloads_executed": False,
            "subprocesses_started": False,
        }
        write_json(output_root / "capacity_sweep_validation.json", payload)
        print(json.dumps(payload, indent=2))
        return 2

    resources = inspect_resources(args.output_root)
    if not resources["measured_execution_allowed"]:
        output_root = _prepare_blocked_output_root(args.output_root, resume=args.resume)
        payload = {
            "schema": "pact.delay_calibration.validation/v1",
            "EXECUTION_STATUS": "BLOCKED",
            "BLOCK_REASON": "RESOURCE_PREFLIGHT_FAILED",
            "resources": resources,
            "heldout_workloads_executed": False,
            "subprocesses_started": False,
        }
        write_json(output_root / "capacity_sweep_validation.json", payload)
        print(json.dumps(payload, indent=2))
        return 2

    output_root = Path(args.output_root).expanduser().resolve()
    if output_root.exists() and any(output_root.iterdir()) and not args.resume:
        raise ValueError(f"output root must be empty unless --resume is supplied: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    design = build_capacity_sweep_design(
        calibration, repetitions=args.repetitions, seed=args.seed
    )
    design_path = output_root / "pilot_design_capacity_sweep.json"
    if design_path.exists():
        previous = json.loads(design_path.read_text(encoding="utf-8"))
        if previous.get("cells") != design.as_dict()["cells"]:
            raise ValueError("resume design does not match the capacity sweep")
    else:
        _write_design(design, output_root, "capacity_sweep")

    lookup = {workload.workload_id: workload for workload in calibration}
    checkpoints = output_root / "checkpoints"
    checkpoints.mkdir(exist_ok=True)
    rows: list[dict[str, Any]] = []
    for cell in randomized_execution_order(design):
        checkpoint = checkpoints / (
            hashlib.sha256(cell.cell_id.encode("utf-8")).hexdigest()[:24] + ".parquet"
        )
        if checkpoint.exists():
            cell_rows = pq.read_table(checkpoint).to_pylist()
            cell_design = PilotDesign(
                design.phase, design.seed, design.k_levels, design.capacities,
                design.repetitions, (cell,), (cell.workload_id,),
            )
            attempt_validation = validate_attempt_rows(cell_rows, cell_design)
            cell_validation = validate_cells(cell_rows, cell_design)
            if not attempt_validation.valid or not cell_validation.valid:
                checkpoint_errors = attempt_validation.errors + cell_validation.errors
                raise ValueError(f"invalid checkpoint {checkpoint}: {checkpoint_errors}")
        else:
            cell_rows = run_cell(
                cell, lookup[cell.workload_id], output_root / "requests",
                max_attempts=args.max_attempts,
            )
            _write_rows(cell_rows, checkpoint)
        rows.extend(cell_rows)

    runs_path = output_root / "capacity_sweep_runs.parquet"
    summary_path = output_root / "capacity_sweep_summary.parquet"
    _write_rows(rows, runs_path)
    screening_subset = {
        workload.workload_id: screening.get("workloads", {}).get(workload.workload_id, {})
        for workload in calibration
    }
    gate = instrumentation_gate(rows, design, screening_subset)
    analysis = analyze_pilot(rows, design)
    _write_rows(analysis["summary"], summary_path, SUMMARY_SCHEMA)
    write_json(output_root / "capacity_sweep_fit.json", analysis)

    evidence: dict[str, Any] = {
        "status": "NOT_EVALUATED",
        "C_max": None,
    }
    if gate["INSTRUMENTATION_GATE"] == "PASS":
        evidence = derive_capacity_evidence(
            analysis["summary"],
            saturation_improvement_threshold=args.saturation_improvement_threshold,
        )
        evidence.update({
            "generated_at": utc_now(),
            "runs_sha256": sha256_file(runs_path),
            "summary_sha256": sha256_file(summary_path),
            "design_sha256": sha256_file(design_path),
            "workload_manifest_sha256": sha256_file(args.manifest),
            "historical_profile_sha256": sha256_file(args.historical_profile),
            "micro_validation_sha256": sha256_file(args.micro_validation),
            "screening_sha256": sha256_file(args.screening),
            "capacity_preregistration_sha256": sha256_file(
                args.capacity_preregistration
            ),
        })
        write_json(output_root / "capacity_evidence.json", evidence)
    validation = {
        **gate,
        "resources": resources,
        "design": design.as_dict(),
        "capacity_evidence_status": evidence.get("status"),
        "measured_C_max": evidence.get("C_max"),
        "heldout_workloads_executed": False,
        "runs_sha256": sha256_file(runs_path),
        "summary_sha256": sha256_file(summary_path),
        "design_sha256": sha256_file(design_path),
    }
    write_json(output_root / "capacity_sweep_validation.json", validation)
    print(json.dumps(validation, indent=2))
    return 0 if (
        gate["INSTRUMENTATION_GATE"] == "PASS"
        and evidence.get("status") == "MEASURED"
    ) else 2


def _main_run(args: argparse.Namespace, workloads: list[WorkloadSpec], fold: str) -> int:
    errors = validate_workloads(workloads, expected_count=8)
    capacity_evidence: dict[str, Any] = {}
    measured_cmax: int | None = None
    try:
        capacity_evidence, measured_cmax = _load_capacity_evidence(args.capacity_evidence)
    except ValueError as exc:
        errors.append(str(exc))
    if args.cmax is not None and measured_cmax is not None and args.cmax != measured_cmax:
        errors.append("--cmax differs from the measured capacity evidence")
    if measured_cmax is not None:
        args.cmax = measured_cmax
    if args.cmax_mode != "measured":
        errors.append("production calibration requires --cmax-mode measured")
    calibration_count = sum(workload.fold == "calibration" for workload in workloads)
    heldout_count = sum(workload.fold == "held_out" for workload in workloads)
    if calibration_count != 6 or heldout_count != 2:
        errors.append("main pilot requires exactly six calibration and two held_out workloads")
    calibration_repositories = {workload.repository_id for workload in workloads if workload.fold == "calibration"}
    heldout_repositories = {workload.repository_id for workload in workloads if workload.fold == "held_out"}
    if calibration_repositories & heldout_repositories:
        errors.append("calibration and held_out workloads must be repository-disjoint")
    if len(heldout_repositories) != 2:
        errors.append("the two held_out workloads must use two distinct repositories")
    if len(calibration_repositories) != 6:
        errors.append("the six calibration workloads must use six distinct repositories")
    for workload in workloads:
        if not re.fullmatch(r"[0-9a-fA-F]{40}", workload.repository_commit):
            errors.append(f"{workload.workload_id}: main pilot requires a full 40-hex commit SHA")
    if {workload.runtime_class for workload in workloads} != {"short", "medium", "long"}:
        errors.append("main workloads must cover short, medium and long runtime classes")
    if {workload.size_stratum for workload in workloads} != {"small", "medium", "large"}:
        errors.append("main workloads must cover small, medium and large repository strata")
    if fold == "calibration":
        if args.cmax is None or args.cmax < 2 or args.cmax % 2:
            errors.append("main calibration requires an even --cmax >= 2")
        if (
            args.max_heldout_relative_mae is None
            or not 0 < args.max_heldout_relative_mae < 1
        ):
            errors.append(
                "main calibration requires --max-heldout-relative-mae between zero and one"
            )
    profile: dict[str, Any] = {}
    if args.historical_profile is None or not args.historical_profile.exists():
        errors.append("main pilot requires --historical-profile generated from TravisTorrent")
    else:
        profile = json.loads(args.historical_profile.read_text(encoding="utf-8"))
        if profile.get("schema") != "pact.travistorrent.historical-profile/v1":
            errors.append("historical profile schema is invalid")
    profile_strata = set(profile.get("strata", {}))
    profile_quantiles = set(profile.get("weighted_duration_quantiles", {}))
    if capacity_evidence:
        expected_capacity_workloads = sorted(
            workload.workload_id for workload in workloads
            if workload.fold == "calibration"
        )
        if capacity_evidence.get("calibration_workload_ids") not in (
            None, expected_capacity_workloads
        ):
            errors.append("calibration workloads differ from the capacity evidence")
        # Capacity selection used calibration rows only. A replacement held-out set
        # and a fresh screening artifact must not invalidate that measurement.
        for key, path in (
            ("historical_profile_sha256", args.historical_profile),
            ("micro_validation_sha256", args.micro_validation),
        ):
            if path is not None and capacity_evidence.get(key) != sha256_file(path):
                errors.append(
                    f"{key.removesuffix('_sha256')} differs from the capacity evidence"
                )
    for workload in workloads:
        if not workload.travis_profile_stratum or not workload.travis_runtime_quantile:
            errors.append(
                f"{workload.workload_id}: main pilot requires Travis profile stratum and runtime quantile"
            )
        elif workload.travis_profile_stratum not in profile_strata:
            errors.append(f"{workload.workload_id}: Travis profile stratum is not present in the frozen profile")
        elif workload.travis_runtime_quantile not in profile_quantiles:
            errors.append(f"{workload.workload_id}: Travis runtime quantile is not present in the frozen profile")
        elif workload.travis_runtime_quantile not in set(
            profile.get("strata", {})
            .get(workload.travis_profile_stratum, {})
            .get("weighted_duration_quantiles", {})
        ):
            errors.append(
                f"{workload.workload_id}: Travis runtime quantile is not present in its frozen stratum"
            )
    try:
        _read_json_gate(args.micro_validation, field="MAIN_PILOT_READY", expected="YES")
        screening = _read_json_gate(args.screening, field="EXECUTION_STATUS", expected="COMPLETED")
    except ValueError as exc:
        errors.append(str(exc))
        screening = {"workloads": {}}
    for workload in workloads:
        if workload.fold == fold and not screening.get("workloads", {}).get(
            workload.workload_id, {}
        ).get("stable"):
            errors.append(f"{workload.workload_id}: stable phase-0 baseline is required")
    if fold == "held_out":
        try:
            calibration_lock = _read_json_gate(
                args.calibration_lock, field="locked", expected=True
            )
            preregistration = calibration_lock.get("preregistration", {})
            expected_ids = sorted(
                workload.workload_id for workload in workloads if workload.fold == "held_out"
            )
            expected_repositories = sorted(
                workload.repository_id for workload in workloads if workload.fold == "held_out"
            )
            if preregistration.get("heldout_workload_ids") != expected_ids:
                errors.append("held-out workload IDs differ from the calibration lock")
            if preregistration.get("heldout_repository_ids") != expected_repositories:
                errors.append("held-out repository IDs differ from the calibration lock")
            if preregistration.get("C_max") != measured_cmax:
                errors.append("measured C_max differs from the calibration lock")
            if preregistration.get("cmax_mode") != "measured":
                errors.append("calibration lock does not contain measured C_max")
            if args.capacity_evidence is not None and (
                preregistration.get("capacity_evidence_sha256")
                != sha256_file(args.capacity_evidence)
            ):
                errors.append("capacity evidence differs from the calibration lock")
            for key, path in (
                ("workload_manifest_sha256", args.manifest),
                ("historical_profile_sha256", args.historical_profile),
                ("micro_validation_sha256", args.micro_validation),
                ("screening_sha256", args.screening),
            ):
                if calibration_lock.get(key) != sha256_file(path):
                    errors.append(f"{key.removesuffix('_sha256')} differs from the calibration lock")
        except ValueError as exc:
            errors.append(str(exc))
    environment_errors = check_workload_environment(workloads)
    errors.extend(environment_errors)
    if errors:
        output_root = _prepare_blocked_output_root(args.output_root, resume=args.resume)
        result = {
            "schema": "pact.delay_calibration.validation/v1",
            "EXECUTION_STATUS": "BLOCKED",
            "BLOCK_REASON": "MAIN_PREFLIGHT_FAILED",
            "fold": fold,
            "errors": errors,
            "subprocesses_started": False,
        }
        write_json(output_root / f"main_{fold}_validation.json", result)
        print(json.dumps(result, indent=2))
        return 2
    resources = inspect_resources(args.output_root)
    if not resources["measured_execution_allowed"]:
        output_root = _prepare_blocked_output_root(args.output_root, resume=args.resume)
        result = {
            "schema": "pact.delay_calibration.validation/v1",
            "EXECUTION_STATUS": "BLOCKED",
            "BLOCK_REASON": "RESOURCE_PREFLIGHT_FAILED",
            "fold": fold,
            "resources": resources,
            "subprocesses_started": False,
        }
        write_json(output_root / f"main_{fold}_validation.json", result)
        print(json.dumps(result, indent=2))
        return 2

    output_root = Path(args.output_root).expanduser().resolve()
    if output_root.exists() and any(output_root.iterdir()) and not args.resume:
        raise ValueError(f"output root must be empty unless --resume is supplied: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    capacities = production_capacity_levels(args.cmax)
    full_design = build_main_design(
        workloads,
        capacities=capacities,
        repetitions=args.repetitions,
        seed=args.seed,
    )
    design = _subset_design(full_design, fold)
    design_path = output_root / f"pilot_design_main_{fold}.json"
    if design_path.exists():
        previous = json.loads(design_path.read_text(encoding="utf-8"))
        if previous.get("cells") != design.as_dict()["cells"]:
            raise ValueError("resume design does not match the current manifest/seed/repetitions")
    else:
        _write_design(design, output_root, f"main_{fold}")

    lookup = {workload.workload_id: workload for workload in workloads}
    checkpoints = output_root / "checkpoints"
    checkpoints.mkdir(exist_ok=True)
    rows: list[dict[str, Any]] = []
    for cell in randomized_execution_order(design):
        checkpoint = checkpoints / (
            hashlib.sha256(cell.cell_id.encode("utf-8")).hexdigest()[:24] + ".parquet"
        )
        if checkpoint.exists():
            cell_rows = pq.read_table(checkpoint).to_pylist()
            cell_design = PilotDesign(
                design.phase, design.seed, design.k_levels, design.capacities,
                design.repetitions, (cell,), (cell.workload_id,),
            )
            attempt_validation = validate_attempt_rows(cell_rows, cell_design)
            cell_validation = validate_cells(cell_rows, cell_design)
            if not attempt_validation.valid or not cell_validation.valid:
                errors = attempt_validation.errors + cell_validation.errors
                raise ValueError(f"invalid checkpoint {checkpoint}: {errors}")
        else:
            cell_rows = run_cell(
                cell, lookup[cell.workload_id], output_root / "requests",
                max_attempts=args.max_attempts,
            )
            _write_rows(cell_rows, checkpoint)
        rows.extend(cell_rows)

    prefix = f"main_{fold}"
    runs_path = output_root / f"{prefix}_pilot_runs.parquet"
    summary_path = output_root / f"{prefix}_pilot_summary.parquet"
    _write_rows(rows, runs_path)
    workload_screening = {
        workload_id: screening.get("workloads", {}).get(workload_id, {})
        for workload_id in design.workload_ids
    }
    gate = instrumentation_gate(rows, design, workload_screening)
    analysis = analyze_pilot(rows, design)
    _write_rows(analysis["summary"], summary_path, SUMMARY_SCHEMA)
    write_json(output_root / f"{prefix}_pilot_fit.json", analysis)
    write_json(output_root / f"{prefix}_pilot_validation.json", {
        **gate,
        "resources": resources,
        "design": design.as_dict(),
        "fold": fold,
        "runs_sha256": sha256_file(runs_path),
        "summary_sha256": sha256_file(summary_path),
        "design_sha256": sha256_file(design_path),
    })
    if fold == "calibration" and gate["INSTRUMENTATION_GATE"] == "PASS":
        model = analysis["diagnostics"].get("capacity_aware_model", {})
        lock = {
            "schema": "pact.delay-calibration.model-lock/v1",
            "locked": model.get("status") == "IDENTIFIABLE",
            "locked_at": utc_now(),
            "model": model,
            "parameter_uncertainty": bootstrap_parameter_intervals(
                analysis["summary"], seed=args.seed
            ),
            "runs_sha256": sha256_file(runs_path),
            "summary_sha256": sha256_file(summary_path),
            "design_sha256": sha256_file(design_path),
            "code_commit_sha": _code_commit_sha(),
            "workload_manifest_sha256": sha256_file(args.manifest),
            "historical_profile_sha256": sha256_file(args.historical_profile),
            "micro_validation_sha256": sha256_file(args.micro_validation),
            "screening_sha256": sha256_file(args.screening),
            "preregistration": {
                "C_max": args.cmax,
                "cmax_mode": "measured",
                "production_capacity_levels": list(capacities),
                "max_heldout_relative_mae": args.max_heldout_relative_mae,
                "capacity_evidence_sha256": sha256_file(args.capacity_evidence),
                "capacity_selection_rule": capacity_evidence.get("selection_rule"),
                "heldout_workload_ids": sorted(
                    workload.workload_id
                    for workload in workloads if workload.fold == "held_out"
                ),
                "heldout_repository_ids": sorted(
                    workload.repository_id
                    for workload in workloads if workload.fold == "held_out"
                ),
            },
        }
        write_json(output_root / "calibration_model_lock.json", lock)
    print(json.dumps({**gate, "fold": fold, "runs": str(runs_path)}, indent=2))
    return 0 if gate["INSTRUMENTATION_GATE"] == "PASS" else 2


def _relock_calibration(args: argparse.Namespace, workloads: list[WorkloadSpec]) -> int:
    """Lock the revised model against existing calibration measurements.

    This command is intentionally non-executing. It supports a clean confirmatory
    run after a model defect is found on a consumed held-out set: calibration rows
    may be reused, but the revised model and a brand-new held-out set are frozen
    before any new held-out concurrency cell is run.
    """
    required = {
        "calibration_summary": args.calibration_summary,
        "calibration_validation": args.calibration_validation,
        "historical_profile": args.historical_profile,
        "capacity_evidence": args.capacity_evidence,
        "superseded_lock": args.superseded_lock,
        "output": args.output,
    }
    missing = [name for name, value in required.items() if value is None]
    if missing:
        raise ValueError("relock-calibration requires: " + ", ".join(missing))

    errors = validate_workloads(workloads, expected_count=8)
    calibration_specs = [value for value in workloads if value.fold == "calibration"]
    heldout_specs = [value for value in workloads if value.fold == "held_out"]
    if len(calibration_specs) != 6 or len(heldout_specs) != 2:
        errors.append("relock requires exactly six calibration and two held_out workloads")
    if len({value.repository_id for value in calibration_specs}) != 6:
        errors.append("relock requires six distinct calibration repositories")
    if len({value.repository_id for value in heldout_specs}) != 2:
        errors.append("relock requires two distinct held-out repositories")
    if {value.repository_id for value in calibration_specs} & {
        value.repository_id for value in heldout_specs
    }:
        errors.append("calibration and held-out repositories must be disjoint")
    for workload in workloads:
        if not re.fullmatch(r"[0-9a-fA-F]{40}", workload.repository_commit):
            errors.append(f"{workload.workload_id}: a full 40-hex commit SHA is required")

    try:
        capacity_evidence, cmax = _load_capacity_evidence(args.capacity_evidence)
        expected_ids = sorted(value.workload_id for value in calibration_specs)
        if capacity_evidence.get("calibration_workload_ids") != expected_ids:
            errors.append("calibration workloads differ from the capacity evidence")
    except ValueError as exc:
        errors.append(str(exc))
        capacity_evidence, cmax = {}, 0

    try:
        _read_json_gate(args.micro_validation, field="MAIN_PILOT_READY", expected="YES")
        screening = _read_json_gate(
            args.screening, field="EXECUTION_STATUS", expected="COMPLETED"
        )
        for workload in workloads:
            if not screening.get("workloads", {}).get(workload.workload_id, {}).get("stable"):
                errors.append(f"{workload.workload_id}: stable phase-0 baseline is required")
    except ValueError as exc:
        errors.append(str(exc))

    profile = json.loads(args.historical_profile.read_text(encoding="utf-8"))
    if profile.get("schema") != "pact.travistorrent.historical-profile/v1":
        errors.append("historical profile schema is invalid")
    if capacity_evidence.get("historical_profile_sha256") != sha256_file(
        args.historical_profile
    ):
        errors.append("historical profile differs from the capacity evidence")
    if capacity_evidence.get("micro_validation_sha256") != sha256_file(
        args.micro_validation
    ):
        errors.append("micro validation differs from the capacity evidence")

    calibration_rows = pq.read_table(args.calibration_summary).to_pylist()
    calibration_ids = sorted({str(row["workload_id"]) for row in calibration_rows})
    calibration_repositories = sorted({
        str(row.get("repository_id") or "") for row in calibration_rows
    })
    expected_ids = sorted(value.workload_id for value in calibration_specs)
    expected_repositories = sorted(value.repository_id for value in calibration_specs)
    if calibration_ids != expected_ids:
        errors.append("calibration summary workload IDs differ from the new manifest")
    if calibration_repositories != expected_repositories:
        errors.append("calibration summary repositories differ from the new manifest")
    measured_capacities = production_capacity_levels(cmax) if cmax else ()
    required_pairs = {
        (capacity, k)
        for capacity in measured_capacities
        for k in (1, 2, 4, 8)
    }
    observed_by_workload = {
        workload_id: {
            (int(row["capacity_slots"]), int(row["k_requested"]))
            for row in calibration_rows if row["workload_id"] == workload_id
        }
        for workload_id in calibration_ids
    }
    if any(values != required_pairs for values in observed_by_workload.values()):
        errors.append("calibration summary does not contain the complete measured grid")
    if any(float(row.get("baseline_seconds") or 0.0) <= 0 for row in calibration_rows):
        errors.append("calibration summary contains a non-positive workload baseline")

    calibration_validation = json.loads(
        args.calibration_validation.read_text(encoding="utf-8")
    )
    if calibration_validation.get("INSTRUMENTATION_GATE") != "PASS":
        errors.append("source calibration instrumentation gate did not pass")
    calibration_sha256 = sha256_file(args.calibration_summary)
    if calibration_validation.get("summary_sha256") != calibration_sha256:
        errors.append("calibration summary differs from its validation artifact")

    superseded_lock = json.loads(args.superseded_lock.read_text(encoding="utf-8"))
    if superseded_lock.get("schema") != "pact.delay-calibration.model-lock/v1":
        errors.append("superseded model lock schema is invalid")
    if superseded_lock.get("summary_sha256") != calibration_sha256:
        errors.append("superseded lock does not refer to the reused calibration summary")
    old_preregistration = superseded_lock.get("preregistration", {})
    old_heldout_ids = set(old_preregistration.get("heldout_workload_ids", []))
    old_heldout_repositories = set(old_preregistration.get("heldout_repository_ids", []))
    if old_heldout_ids & {value.workload_id for value in heldout_specs}:
        errors.append("new held-out workload IDs overlap the consumed held-out set")
    if old_heldout_repositories & {value.repository_id for value in heldout_specs}:
        errors.append("new held-out repositories overlap the consumed held-out set")

    if not 0 < args.max_heldout_relative_mae < 1:
        errors.append("held-out relative MAE threshold must be between zero and one")
    output_path = Path(args.output).expanduser().resolve()
    if output_path.exists():
        errors.append(f"output already exists: {output_path}")
    if errors:
        raise ValueError("; ".join(errors))

    model = fit_delay_models(calibration_rows)
    lock = {
        "schema": "pact.delay-calibration.model-lock/v1",
        "locked": model.get("status") == "IDENTIFIABLE",
        "locked_at": utc_now(),
        "model": model,
        "parameter_uncertainty": bootstrap_parameter_intervals(
            calibration_rows, seed=args.seed
        ),
        "calibration_execution_reused": True,
        "posthoc_model_revision": True,
        "confirmatory_heldout_required": True,
        "development_provenance": {
            "reason": "run03 exposed a shared-baseline model misspecification",
            "superseded_lock": str(Path(args.superseded_lock).resolve()),
            "superseded_lock_sha256": sha256_file(args.superseded_lock),
            "consumed_heldout_workload_ids": sorted(old_heldout_ids),
            "consumed_heldout_repository_ids": sorted(old_heldout_repositories),
        },
        "runs_sha256": superseded_lock.get("runs_sha256"),
        "summary_sha256": calibration_sha256,
        "design_sha256": superseded_lock.get("design_sha256"),
        "calibration_validation_sha256": sha256_file(args.calibration_validation),
        "code_commit_sha": _code_commit_sha(),
        "workload_manifest_sha256": sha256_file(args.manifest),
        "historical_profile_sha256": sha256_file(args.historical_profile),
        "micro_validation_sha256": sha256_file(args.micro_validation),
        "screening_sha256": sha256_file(args.screening),
        "preregistration": {
            "C_max": cmax,
            "cmax_mode": "measured",
            "production_capacity_levels": list(production_capacity_levels(cmax)),
            "max_heldout_relative_mae": args.max_heldout_relative_mae,
            "capacity_evidence_sha256": sha256_file(args.capacity_evidence),
            "capacity_selection_rule": capacity_evidence.get("selection_rule"),
            "heldout_workload_ids": sorted(
                value.workload_id for value in heldout_specs
            ),
            "heldout_repository_ids": sorted(
                value.repository_id for value in heldout_specs
            ),
            "evaluation_baseline_policy": (
                "for each held-out workload/capacity, beta_r is estimated only "
                "from its k=1 control cells; the normalized contention alpha is frozen"
            ),
        },
    }
    if not lock["locked"]:
        raise ValueError("revised normalized model is not identifiable")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(output_path, lock)
    print(json.dumps({
        "status": "LOCKED",
        "execution_started": False,
        "calibration_execution_reused": True,
        "model_schema": model.get("schema"),
        "heldout_workload_ids": lock["preregistration"]["heldout_workload_ids"],
        "output": str(output_path),
    }, indent=2))
    return 0


def _profile(args: argparse.Namespace) -> int:
    payload = build_profile(
        args.sample, language=args.language, expected_rows=args.expected_sample_rows
    )
    write_json(args.output, payload)
    print(json.dumps({"status": "complete", "output": str(args.output)}, indent=2))
    return 0


def _finalize(args: argparse.Namespace) -> int:
    _, measured_cmax = _load_capacity_evidence(args.capacity_evidence)
    if args.cmax is not None and args.cmax != measured_cmax:
        raise ValueError("--cmax differs from the measured capacity evidence")
    args.cmax = measured_cmax
    payload = freeze_parameters(
        args.calibration_summary,
        args.heldout_summary,
        args.output,
        cmax=args.cmax,
        cmax_mode="measured",
        max_heldout_relative_mae=args.max_heldout_relative_mae,
        calibration_lock_path=args.calibration_lock,
        heldout_validation_path=args.heldout_validation,
        historical_profile_path=args.historical_profile,
        workload_manifest_path=args.manifest,
        capacity_evidence_path=args.capacity_evidence,
    )
    print(json.dumps({"status": payload["status"], "output": str(args.output)}, indent=2))
    return 0 if payload["status"] == "FINAL" else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlled concurrency delay pilot")
    parser.add_argument("command", choices=(
        "dry-run", "profile", "screen", "micro", "capacity-design",
        "capacity-sweep", "main-design",
        "main-calibration", "relock-calibration", "main-heldout", "finalize",
    ))
    parser.add_argument("--manifest", type=Path, default=Path("data/delay_pilot/workload_manifest.json"))
    parser.add_argument("--output-root", type=Path, default=Path("data/delay_pilot/runs"))
    parser.add_argument("--phase", choices=("micro", "main"), default="micro")
    parser.add_argument("--seed", type=int, default=20260911)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--warmup", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=1)
    parser.add_argument("--screening", type=Path, default=Path("data/delay_pilot/runs/phase0_screening.json"))
    parser.add_argument("--micro-validation", type=Path, default=Path("data/delay_pilot/micro/micro_pilot_validation.json"))
    parser.add_argument("--calibration-lock", type=Path, default=Path("data/delay_pilot/main_calibration/calibration_model_lock.json"))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--sample", type=Path, default=Path("data/normalized/travis_delay_sample.parquet"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--language", default="python")
    parser.add_argument("--expected-sample-rows", type=int, default=50_000)
    parser.add_argument("--calibration-summary", type=Path)
    parser.add_argument("--calibration-validation", type=Path)
    parser.add_argument("--superseded-lock", type=Path)
    parser.add_argument("--heldout-summary", type=Path)
    parser.add_argument("--heldout-validation", type=Path)
    parser.add_argument("--historical-profile", type=Path)
    parser.add_argument("--cmax", type=int)
    parser.add_argument("--cmax-mode", choices=("declared", "measured"), default="measured")
    parser.add_argument("--capacity-evidence", type=Path)
    parser.add_argument("--capacity-preregistration", type=Path)
    parser.add_argument(
        "--max-heldout-relative-mae",
        type=float,
        default=DEFAULT_MAX_HELDOUT_RELATIVE_MAE,
    )
    parser.add_argument(
        "--saturation-improvement-threshold",
        type=float,
        default=DEFAULT_SATURATION_IMPROVEMENT_THRESHOLD,
    )
    args = parser.parse_args(argv)
    if args.command == "profile":
        if args.output is None:
            args.output = Path("data/delay_pilot/travis_historical_profile.json")
        return _profile(args)
    if args.command == "finalize":
        required = {
            "calibration_summary": args.calibration_summary,
            "heldout_summary": args.heldout_summary,
            "heldout_validation": args.heldout_validation,
            "historical_profile": args.historical_profile,
            "capacity_evidence": args.capacity_evidence,
            "output": args.output,
        }
        missing = [name for name, value in required.items() if value is None]
        if missing:
            parser.error("finalize requires: " + ", ".join(missing))
        return _finalize(args)
    workloads = load_workload_manifest(args.manifest)
    if args.command == "relock-calibration":
        return _relock_calibration(args, workloads)
    if args.command == "dry-run":
        return _dry_run(args, workloads)
    if args.command == "capacity-design":
        return _capacity_design(args, workloads)
    if args.command == "capacity-sweep":
        return _capacity_sweep(args, workloads)
    if args.command == "main-design":
        return _main_design(args, workloads)
    if args.command == "main-calibration":
        return _main_run(args, workloads, "calibration")
    if args.command == "main-heldout":
        return _main_run(args, workloads, "held_out")
    if args.command == "screen":
        if not workloads:
            output_root = _prepare_output_root(args.output_root)
            result = {"status": "blocked_before_execution", "reason": "Phase 0 requires at least one validated workload", "EXECUTION_STATUS": "BLOCKED", "BLOCK_REASON": "PHASE0_REQUIRES_WORKLOAD", "INSTRUMENTATION_GATE": "NOT_EVALUATED", "MAIN_PILOT_READY": "NOT_EVALUATED", "measured_repetitions": args.repetitions, "subprocesses_started": False}
            write_json(output_root / "phase0_screening.json", result)
            print(json.dumps(result, indent=2))
            return 2
        return _screen(args, workloads)
    return _micro(args, workloads)


if __name__ == "__main__":
    raise SystemExit(main())
