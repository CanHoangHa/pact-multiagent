"""Run the pre-registered repository-level paired analysis."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.analysis import (  # noqa: E402
    ANALYSIS_SCOPES,
    adjusted_robustness_model,
    analyze,
    log_linear_selection_provenance,
    read_episode_rows,
    read_locked_analysis_cells,
    write_summary,
)
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CELL_PLAN_FAMILIES,
    LOG_LINEAR_EXPLORATORY_FAMILY,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    DEFAULT_RUNTIME_PROTOCOL_PATH,
    load_runtime_protocol,
)


def _streaming_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _portable_input_label(path: str | Path) -> str:
    """Record an artifact-relative label, never a submitter's host location."""
    return f"artifact/results/{Path(path).name}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument("--compact-rows", action="store_true", help="lossless shared-header CSV storage; analysis is unchanged")
    parser.add_argument("--cell-plan-lock", action="append", default=[])
    parser.add_argument(
        "--protocol",
        default=str(DEFAULT_RUNTIME_PROTOCOL_PATH),
        help="checked-in runtime/analysis protocol YAML",
    )
    parser.add_argument(
        "--output",
        default="artifact/results/statistics/summary.json",
        help="statistics JSON",
    )
    parser.add_argument("--gamma", type=float, default=None)
    parser.add_argument(
        "--cell-plan-family",
        choices=CELL_PLAN_FAMILIES,
        default="primary_gamma",
        help="cell-plan family bound to every input row",
    )
    parser.add_argument(
        "--analysis-scope",
        choices=ANALYSIS_SCOPES,
        default="ALL",
        help="registered method scope required by this analysis run",
    )
    parser.add_argument("--bootstrap-samples", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--selection-root",
        help="locked pre-outcome selection package; required for log-linear sensitivity",
    )
    parser.add_argument(
        "--pilot-blinded",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--allow-nonconfirmatory",
        action="store_true",
        help="smoke-test only; output remains labelled by evidence class",
    )
    parser.add_argument(
        "--adjusted-model",
        action="store_true",
        help="also fit PLAN 6.5's repository random-intercept robustness model",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.pilot_blinded:
            raise ValueError(
                "legacy analyze --pilot-blinded workflow is retired; use "
                "python -m pact_artifact.data.confirmatory.pilot_summary"
            )
        protocol = load_runtime_protocol(args.protocol)
        if args.compact_rows:
            from pact_artifact.reproduction.compact_rows import read_compact_episode_rows
            rows = read_compact_episode_rows(args.input)
        else:
            rows = read_episode_rows(args.input)
        locked_cells = (
            read_locked_analysis_cells(args.cell_plan_lock)
            if args.cell_plan_lock
            else None
        )
        # Historical LOG_LINEAR reproduction is bound by the exact released
        # cell-plan locks. The newer exploratory contract additionally requires
        # the frozen selection package; do not weaken that separate path.
        locked_log_linear = (
            args.cell_plan_family == LOG_LINEAR_EXPLORATORY_FAMILY
            and args.analysis_scope == "LOG_LINEAR"
            and locked_cells is not None
            and not args.selection_root
        )
        if args.cell_plan_family == LOG_LINEAR_EXPLORATORY_FAMILY and not locked_log_linear:
            if not args.selection_root:
                raise ValueError(
                    "log-linear sensitivity analysis requires --selection-root"
                )
            selection = log_linear_selection_provenance(
                rows, args.selection_root
            )
            selection_identity = str(selection["selection_identity_sha256"])
            selection_lock_checksum = str(selection["selection_lock_checksum"])
            selection_coverage = selection["coverage"]
        else:
            if args.selection_root:
                raise ValueError(
                    "--selection-root is only valid for log-linear sensitivity"
                )
            selection_identity = None
            selection_lock_checksum = None
            selection_coverage = None
        summary = analyze(
            rows,
            protocol=protocol,
            gamma=args.gamma,
            bootstrap_samples=args.bootstrap_samples,
            seed=args.seed,
            allow_nonconfirmatory=args.allow_nonconfirmatory,
            cell_plan_family=args.cell_plan_family,
            analysis_scope=args.analysis_scope,
            locked_cells=locked_cells,
            selection_identity_sha256=selection_identity,
            selection_lock_checksum=selection_lock_checksum,
            selection_coverage=selection_coverage,
        )
        summary["input_files"] = [
            {
                "path": _portable_input_label(path),
                "sha256": _streaming_sha256(Path(path)),
            }
            for path in args.input
        ]
        if args.adjusted_model:
            summary["adjusted_robustness_model"] = adjusted_robustness_model(
                rows, gamma=summary["gamma"]
            )
    except (RuntimeError, ValueError) as error:
        print(f"analysis refused: {error}", file=sys.stderr)
        return 2
    destination = write_summary(summary, args.output)
    print(json.dumps(summary.get("primary", summary.get("primary_comparison", {})), indent=2, sort_keys=True))
    print(f"statistics -> {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
