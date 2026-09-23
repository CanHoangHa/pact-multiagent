"""Deterministic, synthetic fixtures for the bounded resource screen.

These fixtures are deliberately outside the scientific result path.  They exercise
the same manifest, method, solver, trace and result implementations that Batch B
uses, but their evidence class is ``synthetic`` and their identities are separate
from every registered pilot or confirmatory cell.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Mapping

from .adapter import adapt, adapt_legacy
from .calibration import (
    CALIBRATION_FIXTURE_VERSION,
    CalibrationCell,
    CalibrationRegime,
)
from .contracts import RunBudget
from .methods import IlpMethod, PactMethod
from .parameters import load_parameters
from .protocol import load_runtime_protocol
from .runtime import RuntimeRunSpec
from .trace import read_trace
from .workload import (
    AbstractInteraction,
    CandidateGeneration,
    EpisodeManifest,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)


FIXTURE_SCHEMA = "pact.resource-calibration-fixture/v1"
FIXTURE_VERSION = CALIBRATION_FIXTURE_VERSION
ROOT = Path(__file__).resolve().parents[3]
GOLDEN_RELEASE = ROOT / "artifact" / "configs" / "golden_active_v5"
PARAMETERS_PATH = ROOT / "artifact" / "configs" / "parameters.yaml"
PROTOCOL_PATH = ROOT / "artifact" / "configs" / "runtime_protocol_v5.yaml"


FIXTURE_SPECS: Mapping[str, Mapping[str, Any]] = {
    "golden_small": {
        "regime": CalibrationRegime.ORDINARY_SMALL.value,
        "path": "canonical golden active-v5 runner",
        "telemetry_scope": "cell_process",
    },
    "calibration_large_graph": {
        "regime": CalibrationRegime.LARGER_WORKING_SET.value,
        "path": "synthetic 32-task graph construction and PACT manipulation",
        "telemetry_scope": "cell_process",
    },
    "calibration_ilp": {
        "regime": CalibrationRegime.ILP_MODEL_CONSTRUCTION.value,
        "path": "v5 RuntimeProtocol HiGHS compact ILP",
        "telemetry_scope": "cell_process_with_solver_child",
    },
    "calibration_trace_io": {
        "regime": CalibrationRegime.MANIFEST_TRACE_IO.value,
        "path": "canonical manifest/trace/result lifecycle with repeated reads",
        "telemetry_scope": "cell_process",
    },
}


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def fixture_identity(fixture: str) -> str:
    """Return the versioned identity of one synthetic fixture definition."""

    try:
        spec = FIXTURE_SPECS[fixture]
    except KeyError as error:
        raise ValueError(f"unknown calibration fixture {fixture!r}") from error
    return hashlib.sha256(
        _canonical_json(
            {"schema": FIXTURE_SCHEMA, "version": FIXTURE_VERSION, "fixture": fixture, "spec": spec}
        )
    ).hexdigest()


def fixture_metadata(fixture: str) -> dict[str, Any]:
    """Return stable metadata suitable for a dry-run or worker payload."""

    if fixture not in FIXTURE_SPECS:
        raise ValueError(f"unknown calibration fixture {fixture!r}")
    return {
        "schema": FIXTURE_SCHEMA,
        "version": FIXTURE_VERSION,
        "fixture": fixture,
        "fixture_identity": fixture_identity(fixture),
        **dict(FIXTURE_SPECS[fixture]),
    }


def _synthetic_manifest(
    *, episode_id: str, task_count: int, parameters_file_checksum: str
) -> EpisodeManifest:
    """Build a deterministic calibration-only workload without benchmark data."""

    resources = tuple(f"pkg/calibration-{index:02d}.py" for index in range(24))
    demands = tuple(
        TaskDemand(
            task_id=f"calibration-task-{index:02d}",
            granularity="file",
            repo_resources=(resources[index % len(resources)], resources[(index + 1) % len(resources)]),
            required_tests=(f"tests/test_calibration_{index:02d}.py::case",),
        )
        for index in range(task_count)
    )
    edges = {
        (resources[index], resources[(index + 1) % len(resources)]): 0.125
        for index in range(len(resources))
    }
    manifest = build_manifest(
        episode_id=episode_id,
        repository="synthetic/resource-calibration",
        revision="0" * 40,
        demands=demands,
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
        ),
        interaction=AbstractInteraction(edges=edges, default_collision=0.25),
        interaction_provenance="synthetic-resource-calibration-v1",
        seed=17,
        parameters_file_checksum=parameters_file_checksum,
        notes={
            "evidence_class": "synthetic",
            "confirmatory": False,
            "resource_calibration_fixture": FIXTURE_VERSION,
        },
    )
    return manifest


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dict(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _run_golden(cell: CalibrationCell, output_root: Path) -> dict[str, Any]:
    run_id = f"calibration-{cell.identity[:16]}"
    runs_root = output_root / "runs"
    result_path = output_root / "episode.csv"
    manifest_path = GOLDEN_RELEASE / "manifests" / "golden-active-v5-0001.json"
    command = [
        sys.executable,
        str(ROOT / "artifact" / "scripts" / "run_slice.py"),
        "--release",
        str(GOLDEN_RELEASE / "release.json"),
        "--manifest",
        str(manifest_path),
        "--methods",
        cell.method,
        "--pilot-blinded",
        "--run-id",
        run_id,
        "--runs-root",
        str(runs_root),
        "--output",
        str(result_path),
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    trace_path = (
        runs_root
        / run_id
        / "golden-active-v5-0001"
        / cell.method
        / "gamma-1"
        / "slot-0"
        / "rep-0"
        / "events.jsonl"
    )
    valid = completed.returncode == 0 and result_path.is_file() and trace_path.is_file()
    if valid:
        tuple(read_trace(trace_path))
    return {
        "solver_status": "optimal" if valid else "error",
        "output_valid": valid,
        "worker_contamination": False,
        "fixture_artifacts": [str(result_path.relative_to(output_root)), str(trace_path.relative_to(output_root))]
        if valid
        else [],
        "runner_returncode": completed.returncode,
        "stderr_tail": completed.stderr[-500:],
    }


def _run_large_graph(output_root: Path) -> dict[str, Any]:
    parameters = load_parameters(PARAMETERS_PATH)
    task_count = 32
    manifest = _synthetic_manifest(
        episode_id="calibration-large-graph-v1",
        task_count=task_count,
        parameters_file_checksum=parameters.file_checksum,
    )
    episode = adapt_legacy(manifest, parameters)
    result = PactMethod().run(
        episode.instance,
        RunBudget(seed=17, max_decisions=64 * manifest.task_count),
    )
    graph_nodes = len(manifest.demands())
    graph_edges = 24
    _write_json(
        output_root / "large_graph_result.json",
        {
            "fixture": "calibration_large_graph",
            "episode_id": manifest.episode_id,
            "task_count": manifest.task_count,
            "graph_nodes": graph_nodes,
            "graph_edges": graph_edges,
            "decisions": result.decisions,
            "termination": result.termination.value,
        },
    )
    return {
        "solver_status": "not_applicable",
        "output_valid": len(result.final_allocation.agents) == task_count,
        "worker_contamination": False,
        "fixture_artifacts": ["large_graph_result.json"],
        "task_count": task_count,
        "graph_nodes": graph_nodes,
        "graph_edges": graph_edges,
    }


def _run_ilp(output_root: Path) -> dict[str, Any]:
    parameters = load_parameters(PARAMETERS_PATH)
    protocol = load_runtime_protocol(PROTOCOL_PATH)
    manifest = _synthetic_manifest(
        episode_id="calibration-ilp-v1",
        task_count=16,
        parameters_file_checksum=parameters.file_checksum,
    )
    runtime_spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(sorted(manifest.demands())),
        method_id="ilp",
        gamma=protocol.primary_gamma,
        seed_slot=0,
        repetition_index=0,
    )
    episode = adapt(manifest, parameters, runtime_spec=runtime_spec)
    result = IlpMethod(
        backend=str(protocol.ilp["backend"]),
        solver_time_limit_seconds=float(protocol.ilp["solver_time_limit_seconds"]),
        process_time_limit_seconds=float(protocol.ilp["process_time_limit_seconds"]),
        threads=int(protocol.ilp["threads"]),
        relative_gap=float(protocol.ilp["relative_gap"]),
        runtime_protocol=protocol,
        episode_id=manifest.episode_id,
        seed_slot=0,
        repetition_index=0,
        formulation="compact",
    ).run(
        episode.instance,
        RunBudget(
            seed=runtime_spec.effective_seed,
            solver_config=runtime_spec.solver_config,
            max_decisions=64 * manifest.task_count,
        ),
    )
    diagnostics = dict(result.diagnostics)
    status = str(diagnostics.get("solver_status_canonical", "ERROR"))
    valid = status in {"OPTIMAL", "FEASIBLE_TIMEOUT", "TIMEOUT_NO_SOLUTION"}
    _write_json(
        output_root / "ilp_result.json",
        {
            "fixture": "calibration_ilp",
            "episode_id": manifest.episode_id,
            "runtime_protocol_version": protocol.protocol_version,
            "protocol_checksum": protocol.checksum,
            "solver_config": dict(runtime_spec.solver_config),
            "solver_status": status,
            "diagnostics": diagnostics,
        },
    )
    return {
        "solver_status": status,
        "output_valid": valid,
        "worker_contamination": False,
        "fixture_artifacts": ["ilp_result.json"],
        "model_build_seconds": diagnostics.get("model_build_seconds"),
        "solver_seconds": diagnostics.get("solver_seconds"),
        "process_seconds": diagnostics.get("solver_process_wall_clock_seconds"),
        "solver_threads": diagnostics.get("solver_threads"),
        "solver_time_limit_seconds": diagnostics.get("solver_time_limit_seconds"),
        "process_time_limit_seconds": diagnostics.get("solver_process_time_limit_seconds"),
        "solver_status_canonical": status,
        "solver_config": dict(runtime_spec.solver_config),
    }


def _run_trace_io(cell: CalibrationCell, output_root: Path) -> dict[str, Any]:
    golden = _run_golden(cell, output_root)
    if not golden["output_valid"]:
        return golden
    trace_path = output_root / golden["fixture_artifacts"][1]
    source = trace_path.read_bytes()
    copies = []
    for index in range(4):
        destination = output_root / "trace_io" / f"trace-copy-{index}.jsonl"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source)
        copies.append(str(destination.relative_to(output_root)))
        tuple(read_trace(destination))
    result_bytes = (output_root / golden["fixture_artifacts"][0]).read_bytes()
    return {
        **golden,
        "fixture_artifacts": [*golden["fixture_artifacts"], *copies],
        "trace_bytes": len(source),
        "result_bytes": len(result_bytes),
    }


def execute_calibration_fixture(cell: CalibrationCell, output_root: str | Path) -> dict[str, Any]:
    """Materialize and execute exactly one deterministic synthetic fixture."""

    metadata = fixture_metadata(cell.fixture)
    if metadata["regime"] != cell.regime.value:
        raise ValueError(
            f"fixture {cell.fixture!r} belongs to {metadata['regime']!r}, "
            f"not {cell.regime.value!r}"
        )
    destination = Path(output_root).resolve()
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"calibration fixture output is not empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    if cell.regime is CalibrationRegime.ORDINARY_SMALL:
        result = _run_golden(cell, destination)
    elif cell.regime is CalibrationRegime.LARGER_WORKING_SET:
        result = _run_large_graph(destination)
    elif cell.regime is CalibrationRegime.ILP_MODEL_CONSTRUCTION:
        result = _run_ilp(destination)
    elif cell.regime is CalibrationRegime.MANIFEST_TRACE_IO:
        result = _run_trace_io(cell, destination)
    else:  # pragma: no cover - CalibrationRegime is exhaustive
        raise ValueError(f"unsupported calibration regime {cell.regime!r}")
    return {
        **metadata,
        "scientific_cell_identity": cell.scientific_identity,
        **result,
    }


def main() -> int:
    """Worker entry point used only by the explicit calibration harness."""

    cell = CalibrationCell(
        regime=CalibrationRegime(os.environ["PACT_CALIBRATION_REGIME"]),
        outer_workers=int(os.environ["PACT_CALIBRATION_OUTER_WORKERS"]),
        fixture=os.environ["PACT_CALIBRATION_FIXTURE"],
        method=os.environ["PACT_CALIBRATION_METHOD"],
        solver_threads=int(os.environ.get("PACT_CALIBRATION_SOLVER_THREADS", "1")),
    )
    output_root = Path(os.environ["PACT_CALIBRATION_OUTPUT_ROOT"])
    payload = execute_calibration_fixture(cell, output_root)
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload.get("output_valid") else 3


if __name__ == "__main__":  # pragma: no cover - exercised in a subprocess
    raise SystemExit(main())


__all__ = [
    "FIXTURE_SCHEMA",
    "FIXTURE_SPECS",
    "FIXTURE_VERSION",
    "execute_calibration_fixture",
    "fixture_identity",
    "fixture_metadata",
]
