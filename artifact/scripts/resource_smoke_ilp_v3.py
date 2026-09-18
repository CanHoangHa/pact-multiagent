"""Bounded resource smoke for the compact runtime-confirmatory-v3 ILP."""

from __future__ import annotations

import dataclasses
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.coordination import IlpMethod, adapt_legacy, load_parameters  # noqa: E402
from pact_artifact.coordination.workload import (  # noqa: E402
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from pact_artifact.coordination.parameters import DEFAULT_PARAMETERS_PATH  # noqa: E402


def _rss_bytes() -> int | None:
    try:
        import psutil

        return int(psutil.Process().memory_info().rss)
    except Exception:
        return None


def _manifest(task_count: int, workspaces: int = 2, workers: int = 2):
    demands = [
        TaskDemand(
            task_id=f"task-{index}",
            granularity="file",
            repo_resources=(f"pkg/mod_{index}.py", "pkg/shared.py"),
            required_tests=(f"tests/test_{index}.py::case",),
        )
        for index in range(task_count)
    ]
    return build_manifest(
        episode_id=f"runtime-v3-smoke-n{task_count}",
        repository="example/repo",
        revision="0" * 40,
        demands=demands,
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(
                workspace_replicas=workspaces, validation_workers=workers
            ),
        ),
        interaction=AbstractInteraction(
            edges={}, collision={"pkg/shared.py": 2.0}, default_collision=1.0
        ),
        interaction_provenance="runtime-confirmatory-v3-smoke",
        seed=17,
        notes={"evidence_class": "builder_smoke", "task_count": task_count},
    )


def run_smoke() -> dict[str, object]:
    parameters = load_parameters(DEFAULT_PARAMETERS_PATH, gamma=1.0)
    config = {
        "backend": "highs",
        "solver_time_limit_seconds": 1.0,
        "process_time_limit_seconds": 2.0,
        "threads": 1,
        "logical_solver_seed": 17,
        "relative_gap": 0.0,
    }
    rows: list[dict[str, object]] = []
    for task_count in (4, 8, 16, 32):
        instance = adapt_legacy(_manifest(task_count), parameters).instance
        before = _rss_bytes()
        started = time.perf_counter()
        method = IlpMethod(
            backend="highs",
            solver_time_limit_seconds=1.0,
            process_time_limit_seconds=2.0,
            formulation="compact",
        )
        _allocation, report = method._solve_with_pulp(
            instance, config, compact_mode=True
        )
        elapsed = time.perf_counter() - started
        after = _rss_bytes()
        payload = dataclasses.asdict(report) if report is not None else {}
        payload.update(
            {
                "task_count": task_count,
                "workspace_count": 2,
                "worker_count": 2,
                "rss_before_bytes": before,
                "rss_after_bytes": after,
                "rss_delta_bytes": (after - before) if before is not None and after is not None else None,
                "smoke_elapsed_seconds": elapsed,
                "status": report.status if report is not None else "no_result",
                "variable_count": report.variable_count if report is not None else None,
                "constraint_count": report.constraint_count if report is not None else None,
            }
        )
        rows.append(payload)
    return {
        "schema": "pact.runtime-confirmatory-v3/resource-smoke/v1",
        "protocol_version": "runtime-confirmatory-v3",
        "protocol_checksum": "10861de3457f87e821d2894491b77336d8cc22b9ab802603082414550d3d9168",
        "solver_budget": {
            "solver_time_limit_seconds": 1.0,
            "process_time_limit_seconds": 2.0,
        },
        "rows": rows,
    }


if __name__ == "__main__":
    result = run_smoke()
    output = ROOT / "artifact/interaction_graph_v3/workload_revision_v3/runtime-confirmatory-v3_resource_smoke_20260918"
    output.mkdir(parents=True, exist_ok=True)
    (output / "resource_smoke_report.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, indent=2, sort_keys=True))
