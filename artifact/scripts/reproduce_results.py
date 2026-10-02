"""Regenerate statistics, LaTeX tables and figures from episode CSV files."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.analysis import ANALYSIS_SCOPES  # noqa: E402
from pact_artifact.reproduction.reporting import normalize_summary  # noqa: E402
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CORE_ABLATION_FAMILY,
    CELL_PLAN_FAMILIES,
    LOG_LINEAR_EXPLORATORY_FAMILY,
)


def _run(arguments: list[str]) -> int:
    completed = subprocess.run(arguments, cwd=REPO_ROOT, check=False)
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument("--core-ablation-input", action="append", default=[])
    parser.add_argument("--log-linear-input", action="append", default=[])
    parser.add_argument("--log-linear-lock", action="append", default=[])
    parser.add_argument("--workload-archive", action="append", default=[])
    parser.add_argument(
        "--protocol",
        required=True,
        help="explicit runtime/analysis protocol bound to the evaluator rows",
    )
    parser.add_argument("--summary", default="artifact/results/statistics/summary.json")
    parser.add_argument(
        "--core-ablation-summary",
        default="artifact/results/statistics/core_ablation.json",
    )
    parser.add_argument(
        "--log-linear-summary",
        default="artifact/results/statistics/log_linear.json",
    )
    parser.add_argument(
        "--pact-reference-report",
        default="artifact/results/statistics/pact_reference_consistency.json",
    )
    parser.add_argument("--table", default="manuscript/generated/primary_results.tex")
    parser.add_argument(
        "--ablation-table", default="manuscript/generated/ablation_results.tex"
    )
    parser.add_argument("--figures", default="manuscript/figures/generated")
    parser.add_argument("--generated-dir", default="manuscript/generated")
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
    parser.add_argument("--compact-rows", action="store_true")
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--selection-root")
    parser.add_argument("--reporting-lock", type=Path, help="package family reporting contract; statistics remain unchanged")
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
    if bool(args.core_ablation_input) != bool(args.log_linear_input):
        parser.error(
            "--core-ablation-input and --log-linear-input must be supplied together"
        )
    if args.log_linear_input and not args.log_linear_lock:
        parser.error("--log-linear-lock is required with --log-linear-input")
    if args.core_ablation_input and args.analysis_scope != "PRIMARY":
        parser.error("multi-family reproduction requires --analysis-scope PRIMARY")
    if args.core_ablation_input and not args.workload_archive:
        parser.error("full manuscript rendering requires --workload-archive")
    if args.core_ablation_input and args.allow_nonconfirmatory:
        parser.error("submission artifacts require reportable confirmatory evidence")

    repeated_inputs = [item for path in args.input for item in ("--input", path)]

    def analysis_command(
        inputs: list[str],
        output: str,
        scope: str,
        *,
        adjusted: bool = False,
        locks: list[str] | None = None,
        family: str | None = None,
        selection_root: str | None = None,
    ) -> list[str]:
        repeated = [item for path in inputs for item in ("--input", path)]
        command = [
            sys.executable,
            "artifact/scripts/analyze.py",
            *repeated,
            "--protocol",
            args.protocol,
            "--output",
            output,
            "--gamma",
            str(args.gamma),
            "--analysis-scope",
            scope,
            "--cell-plan-family",
            family or args.cell_plan_family,
            "--bootstrap-samples",
            str(args.bootstrap_samples),
            "--seed",
            str(args.seed),
        ]
        for lock in locks or []:
            command.extend(("--cell-plan-lock", lock))
        if args.compact_rows:
            command.append("--compact-rows")
        if selection_root:
            command.extend(("--selection-root", selection_root))
        if adjusted:
            command.append("--adjusted-model")
        if args.allow_nonconfirmatory:
            command.append("--allow-nonconfirmatory")
        return command

    analyses = [
        analysis_command(
            args.input,
            args.summary,
            args.analysis_scope,
            adjusted=args.adjusted_model,
            selection_root=args.selection_root,
        )
    ]
    if args.core_ablation_input:
        reference_check = [
            sys.executable,
            "artifact/scripts/validate_pact_references.py",
            *[
                item
                for path in args.input
                for item in ("--primary-input", path)
            ],
            *[
                item
                for path in args.core_ablation_input
                for item in ("--core-input", path)
            ],
            *[
                item
                for path in args.log_linear_input
                for item in ("--log-linear-input", path)
            ],
            "--output",
            args.pact_reference_report,
        ]
        if _run(reference_check) != 0:
            return 2
        analyses.extend(
            (
                analysis_command(
                    args.core_ablation_input,
                    args.core_ablation_summary,
                    "CORE_ABLATION",
                    family=CORE_ABLATION_FAMILY,
                ),
                analysis_command(
                    args.log_linear_input,
                    args.log_linear_summary,
                    "LOG_LINEAR",
                    locks=args.log_linear_lock,
                    family=LOG_LINEAR_EXPLORATORY_FAMILY,
                ),
            )
        )
    for command in analyses:
        if _run(command) != 0:
            return 2

    if args.reporting_lock:
        if not args.core_ablation_input:
            parser.error("--reporting-lock requires multi-family reproduction")
        lock = json.loads(args.reporting_lock.read_text(encoding="utf-8"))
        families = {item["family_id"]: item for item in lock["families"]}
        for path, family_id in ((args.summary, "primary-r2"),
                                (args.core_ablation_summary, "ablation-core-r2"),
                                (args.log_linear_summary, "log-linear-r2")):
            target = Path(path)
            historical = target.with_suffix(".legacy.json")
            with historical.open("xb") as sink:
                sink.write(target.read_bytes())
            normalized = normalize_summary(json.loads(target.read_text(encoding="utf-8")), families[family_id])
            target.write_text(json.dumps(normalized, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if args.core_ablation_input:
        manuscript = [sys.executable, "artifact/scripts/render_manuscript.py"]
        for option, paths in (
            ("--input", args.input),
            ("--core-ablation-input", args.core_ablation_input),
            ("--log-linear-input", args.log_linear_input),
            ("--workload-archive", args.workload_archive),
            ("--log-linear-lock", args.log_linear_lock),
        ):
            for path in paths:
                manuscript.extend((option, path))
        manuscript.extend((
            "--summary", args.summary,
            "--core-ablation-summary", args.core_ablation_summary,
            "--log-linear-summary", args.log_linear_summary,
            "--protocol", args.protocol,
            "--generated-dir", args.generated_dir,
            "--figures-dir", args.figures,
        ))
        return 0 if _run(manuscript) == 0 else 3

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
