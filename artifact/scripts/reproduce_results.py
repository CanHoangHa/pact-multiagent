"""Regenerate statistics, LaTeX tables and figures from episode CSV files."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.analysis import ANALYSIS_SCOPES  # noqa: E402
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CELL_PLAN_FAMILIES,
)


def _run(arguments: list[str]) -> int:
    completed = subprocess.run(arguments, cwd=REPO_ROOT, check=False)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument(
        "--protocol",
        required=True,
        help="explicit runtime/analysis protocol bound to the evaluator rows",
    )
    parser.add_argument("--summary", default="artifact/results/statistics/summary.json")
    parser.add_argument("--table", default="manuscript/generated/primary_results.tex")
    parser.add_argument("--figures", default="manuscript/figures/generated")
    parser.add_argument("--gamma", type=float, default=1.0)
    parser.add_argument(
        "--cell-plan-family",
        choices=CELL_PLAN_FAMILIES,
        default="primary_gamma",
    )
    parser.add_argument(
        "--analysis-scope",
        choices=ANALYSIS_SCOPES,
        required=True,
        help="explicit method population for the canonical analysis run",
    )
    parser.add_argument("--bootstrap-samples", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--selection-root")
    parser.add_argument("--adjusted-model", action="store_true")
    parser.add_argument("--allow-nonconfirmatory", action="store_true")
    parser.add_argument("--pilot-blinded", action="store_true")
    args = parser.parse_args(argv)

    if args.pilot_blinded:
        print(
            "legacy reproduce_results --pilot-blinded workflow is retired; use "
            "python -m pact_artifact.data.confirmatory.pilot_summary",
            file=sys.stderr,
        )
        return 2

    repeated_inputs = [item for path in args.input for item in ("--input", path)]
    analyze = [sys.executable, "artifact/scripts/analyze.py", *repeated_inputs]
    analyze.extend(
        [
            "--protocol",
            args.protocol,
            "--output",
            args.summary,
            "--gamma",
            str(args.gamma),
            "--analysis-scope",
            args.analysis_scope,
            "--cell-plan-family",
            args.cell_plan_family,
            "--bootstrap-samples",
            str(args.bootstrap_samples),
            "--seed",
            str(args.seed),
        ]
    )
    if args.adjusted_model:
        analyze.append("--adjusted-model")
    if args.allow_nonconfirmatory:
        analyze.append("--allow-nonconfirmatory")
    if args.selection_root:
        analyze.extend(["--selection-root", args.selection_root])
    if _run(analyze) != 0:
        return 2

    table = [
        sys.executable,
        "artifact/scripts/render_results.py",
        "--input",
        args.summary,
        "--output",
        args.table,
    ]
    figures = [
        sys.executable,
        "artifact/scripts/render_figures.py",
        *repeated_inputs,
        "--summary",
        args.summary,
        "--protocol",
        args.protocol,
        "--analysis-scope",
        args.analysis_scope,
        "--cell-plan-family",
        args.cell_plan_family,
        "--output-dir",
        args.figures,
    ]
    if args.allow_nonconfirmatory:
        table.append("--allow-nonconfirmatory")
        figures.append("--allow-nonconfirmatory")
    if args.selection_root:
        figures.extend(["--selection-root", args.selection_root])
    if _run(table) != 0:
        return 3
    if _run(figures) != 0:
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
