from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import utc_now, write_json
from .analyze_pilot import analyze_pilot
from .design import build_main_design, build_micro_design, randomized_execution_order
from .harness import _code_commit_sha, run_cell
from .models import ExperimentCell, PilotDesign, WorkloadSpec
from .resource_probe import probe_resources
from .validate import instrumentation_gate, validate_attempt_rows, validate_cells
from .workload_select import check_workload_environment, load_workload_manifest, screen_k1_baselines


def inspect_resources(output_root: Path) -> dict[str, Any]:
    return probe_resources(output_root)


def _prepare_output_root(path: Path) -> Path:
    path = Path(path).expanduser().resolve()
    if path.exists() and any(path.iterdir()):
        raise ValueError(f"output root must be empty: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path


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
    ("workload_id", pa.string()), ("capacity_slots", pa.int64()), ("k_requested", pa.int64()), ("n", pa.int64()),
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
        design = build_micro_design(workloads, seed=args.seed) if args.phase == "micro" else build_main_design(workloads, seed=args.seed)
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
        design = build_main_design(workloads, seed=args.seed)
    except ValueError as exc:
        result = {"status": "blocked", "phase": "main", "reason": str(exc), "execution_started": False, "required_cells": 192, "required_request_rows": 720}
        write_json(output_root / "pilot_design_main.json", result)
        print(json.dumps(result, indent=2))
        return 0
    path = _write_design(design, output_root, "main")
    command = f"python -m pact_artifact.data.delay_calibration.run_pilot main-design --manifest {args.manifest} --output-root {args.output_root} --seed {args.seed}"
    write_json(output_root / "main_pilot_execution_config.json", {"status": "design_only", "cells": 192, "request_rows": 720, "literal_capacities": [1, 2], "command_to_review": command, "design_path": str(path), "execution_started": False})
    print(json.dumps({"status": "design_only", "design": str(path), "cells": 192, "request_rows": 720, "execution_started": False}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlled concurrency delay pilot")
    parser.add_argument("command", choices=("dry-run", "screen", "micro", "main-design"))
    parser.add_argument("--manifest", type=Path, default=Path("data/delay_pilot/workload_manifest.json"))
    parser.add_argument("--output-root", type=Path, default=Path("data/delay_pilot/runs"))
    parser.add_argument("--phase", choices=("micro", "main"), default="micro")
    parser.add_argument("--seed", type=int, default=20260911)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--warmup", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=1)
    parser.add_argument("--screening", type=Path, default=Path("data/delay_pilot/runs/phase0_screening.json"))
    args = parser.parse_args(argv)
    workloads = load_workload_manifest(args.manifest)
    if args.command == "dry-run":
        return _dry_run(args, workloads)
    if args.command == "main-design":
        return _main_design(args, workloads)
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
