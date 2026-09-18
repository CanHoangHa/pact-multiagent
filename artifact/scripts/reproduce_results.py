"""Regenerate statistics, LaTeX tables and figures from episode CSV files."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run(arguments: list[str]) -> int:
    completed = subprocess.run(arguments, cwd=REPO_ROOT, check=False)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument("--summary", default="artifact/results/statistics/summary.json")
    parser.add_argument("--table", default="manuscript/generated/primary_results.tex")
    parser.add_argument("--figures", default="manuscript/figures/generated")
    parser.add_argument("--gamma", type=float, default=1.0)
    parser.add_argument("--bootstrap-samples", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--adjusted-model", action="store_true")
    parser.add_argument("--allow-nonconfirmatory", action="store_true")
    parser.add_argument("--pilot-blinded", action="store_true")
    parser.add_argument(
        "--runlist-report",
        default=None,
        help="PASS frozen runlist report required for pilot/confirmatory analysis",
    )
    parser.add_argument(
        "--pilot-config", default="artifact/configs/pilot_gate.yaml"
    )
    args = parser.parse_args(argv)

    repeated_inputs = [item for path in args.input for item in ("--input", path)]
    analyze = [sys.executable, "artifact/scripts/analyze.py", *repeated_inputs]
    analyze.extend(
        [
            "--output",
            args.summary,
            "--gamma",
            str(args.gamma),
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
    if args.pilot_blinded:
        analyze.extend(["--pilot-blinded", "--pilot-config", args.pilot_config])
    if args.runlist_report:
        analyze.extend(["--runlist-report", args.runlist_report])
    if _run(analyze) != 0:
        return 2

    if args.pilot_blinded:
        # Tables and figures are unblinded presentation layers.  A blinded pilot
        # invocation must stop after persisting the blinded statistical artifact.
        return 0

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
        "--output-dir",
        args.figures,
    ]
    if args.allow_nonconfirmatory:
        table.append("--allow-nonconfirmatory")
        figures.append("--allow-nonconfirmatory")
    if _run(table) != 0:
        return 3
    if _run(figures) != 0:
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
