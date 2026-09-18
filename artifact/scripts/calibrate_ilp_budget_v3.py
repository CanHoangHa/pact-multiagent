"""Outcome-blind ILP budget calibration on real N=16/N=32 pilot manifests."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.coordination import IlpMethod, adapt_legacy, load_parameters  # noqa: E402
from pact_artifact.coordination.workload import EpisodeManifest  # noqa: E402


N_LEVELS = (16, 32)


def choose_cases(pilot_root: Path) -> list[dict[str, object]]:
    """Select one maximum-topology case per repository and N, outcome-blind."""

    index = pilot_root / "manifest_index.jsonl"
    if not index.is_file():
        raise FileNotFoundError(f"pilot manifest index is unavailable: {index}")
    grouped: dict[tuple[int, str], list[dict[str, object]]] = {}
    for raw in index.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        task_count = int(row["N"])
        if task_count not in N_LEVELS:
            continue
        key = (task_count, str(row["repository_id"]))
        grouped.setdefault(key, []).append(row)

    selected: list[dict[str, object]] = []
    for (task_count, repository), rows in sorted(grouped.items()):
        row = max(
            rows,
            key=lambda item: (
                int(item["validation_workers"]),
                int(item["workspace_replicas"]),
                int(item["interaction_edges_in_episode"]),
                float(item["delta"]),
                str(item["manifest_path"]),
            ),
        )
        manifest = (pilot_root / str(row["manifest_path"])).resolve()
        if pilot_root.resolve() not in manifest.parents or not manifest.is_file():
            raise FileNotFoundError(f"selected pilot manifest is unavailable: {manifest}")
        selected.append(
            {
                **row,
                "N": task_count,
                "repository_id": repository,
                "resolved_path": str(manifest),
            }
        )
    expected = len(N_LEVELS) * len({str(row["repository_id"]) for row in selected})
    if len(selected) != expected:
        raise ValueError("pilot index does not cover every repository at N=16 and N=32")
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pilot-root",
        type=Path,
        default=ROOT / "artifact/data/pilot_manifests_v7",
    )
    parser.add_argument(
        "--budgets",
        type=float,
        nargs="+",
        default=(2.0, 5.0, 10.0),
        help="solver budgets in seconds",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifact/results/resource_smoke/ilp-budget-calibration-v3.json",
    )
    args = parser.parse_args(argv)
    budgets = tuple(sorted(set(float(value) for value in args.budgets)))
    if not budgets or any(value <= 0 for value in budgets):
        raise ValueError("budgets must contain positive seconds")

    parameters = load_parameters()
    rows: list[dict[str, object]] = []
    selected = choose_cases(args.pilot_root.resolve())
    for case in selected:
        manifest = EpisodeManifest.from_path(str(case["resolved_path"]))
        manifest.require_parameters_binding(parameters.file_checksum)
        instance = adapt_legacy(manifest, parameters).instance
        for budget in budgets:
            process_budget = budget + 1.0
            config = {
                "backend": "highs",
                "solver_time_limit_seconds": budget,
                "process_time_limit_seconds": process_budget,
                "threads": 1,
                "logical_solver_seed": 17,
                "relative_gap": 0.0,
            }
            _allocation, report = IlpMethod(
                backend="highs",
                solver_time_limit_seconds=budget,
                process_time_limit_seconds=process_budget,
                formulation="compact",
            )._solve_with_pulp(instance, config, compact_mode=True)
            if report is None:
                raise RuntimeError("ILP calibration returned no solver report")
            rows.append(
                {
                    "N": int(case["N"]),
                    "repository": case["repository_id"],
                    "episode_id": case["episode_id"],
                    "manifest_checksum": case["manifest_checksum"],
                    "validation_workers": case["validation_workers"],
                    "workspace_replicas": case["workspace_replicas"],
                    "solver_budget_seconds": budget,
                    "process_budget_seconds": process_budget,
                    "status": report.status,
                    "solution_verified": report.solution_verified,
                    "optimality_proven": report.optimality_proven,
                    "incumbent_available": report.objective is not None,
                    "bound_available": report.best_bound is not None,
                    "model_build_seconds": report.model_build_seconds,
                    "solver_seconds": report.solver_seconds,
                    "total_wall_seconds": report.total_wall_seconds,
                    "variable_count": report.variable_count,
                    "constraint_count": report.constraint_count,
                    "process_gone": report.process_gone,
                }
            )

    summary: dict[str, dict[str, int]] = {}
    for task_count in N_LEVELS:
        for budget in budgets:
            counts = Counter(
                str(row["status"])
                for row in rows
                if row["N"] == task_count
                and row["solver_budget_seconds"] == budget
            )
            summary[f"N={task_count}/budget={budget:g}s"] = dict(sorted(counts.items()))
    payload = {
        "schema": "pact.runtime-confirmatory-v3/ilp-budget-calibration/v1",
        "evidence_class": "audit_only",
        "outcome_blinding": "no PACT or baseline outcomes are read",
        "budgets_seconds": budgets,
        "selected_cases": len(selected),
        "rows": rows,
        "summary": summary,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps({**payload, "rows": len(rows)}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
