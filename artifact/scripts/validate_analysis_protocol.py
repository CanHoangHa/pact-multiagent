"""Validate episode rows against the frozen analysis protocol without computing results."""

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
    _analysis_protocol_checksum,
    log_linear_selection_provenance,
    read_episode_rows,
    read_locked_analysis_cells,
    validate_analysis_inputs,
)
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CELL_PLAN_FAMILIES,
    CONFIRMATORY_INFERENCE_CLASS,
    LOG_LINEAR_EXPLORATORY_FAMILY,
    family_inference_class,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    DEFAULT_RUNTIME_PROTOCOL_PATH,
    load_runtime_protocol,
    method_registry_checksum,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument("--cell-plan-lock", action="append", default=[])
    parser.add_argument(
        "--protocol",
        default=str(DEFAULT_RUNTIME_PROTOCOL_PATH),
        help="checked-in runtime/analysis protocol YAML",
    )
    parser.add_argument(
        "--analysis-scope",
        choices=ANALYSIS_SCOPES,
        default="ALL",
        help="method population to validate",
    )
    parser.add_argument(
        "--cell-plan-family",
        choices=CELL_PLAN_FAMILIES,
        default="primary_gamma",
        help="cell-plan family bound to every input row",
    )
    parser.add_argument("--output", help="optional validation report JSON")
    parser.add_argument(
        "--selection-root",
        help="locked pre-outcome selection package; required for log-linear sensitivity",
    )
    parser.add_argument(
        "--allow-nonconfirmatory",
        action="store_true",
        help="explicit smoke-only validation; report is non-reportable",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        protocol = load_runtime_protocol(args.protocol)
        rows = read_episode_rows(args.input)
        locked_cells = (
            read_locked_analysis_cells(args.cell_plan_lock)
            if args.cell_plan_lock
            else None
        )
        if args.cell_plan_family == LOG_LINEAR_EXPLORATORY_FAMILY:
            if not args.selection_root:
                raise ValueError(
                    "log-linear sensitivity validation requires --selection-root"
                )
            selection = log_linear_selection_provenance(
                rows, args.selection_root
            )
            selection_identity = str(selection["selection_identity_sha256"])
            selection_lock_checksum = str(
                selection["selection_lock_checksum"]
            )
            selection_coverage = selection["coverage"]
        else:
            if args.selection_root:
                raise ValueError(
                    "--selection-root is only valid for log-linear sensitivity"
                )
            selection_identity = None
            selection_lock_checksum = None
            selection_coverage = None
        validate_analysis_inputs(
            rows,
            protocol,
            allow_nonconfirmatory=args.allow_nonconfirmatory,
            analysis_scope=args.analysis_scope,
            locked_cells=locked_cells,
            cell_plan_family=args.cell_plan_family,
            selection_identity_sha256=selection_identity,
            selection_lock_checksum=selection_lock_checksum,
        )
        evidence = sorted({row["evidence_class"] for row in rows})
        inference_class = family_inference_class(args.cell_plan_family)
        report = {
            "schema_version": "1.0.0",
            "status": "PASS",
            "reportable": (
                evidence == ["confirmatory"]
                and inference_class == CONFIRMATORY_INFERENCE_CLASS
            ),
            "evidence_classes": evidence,
            "analysis_scope": args.analysis_scope,
            "cell_plan_family": args.cell_plan_family,
            "analysis_classification": (
                "exploratory"
                if args.cell_plan_family == LOG_LINEAR_EXPLORATORY_FAMILY
                else "confirmatory"
            ),
            "inference_class": inference_class,
            "selection_identity_sha256": selection_identity,
            "selection_lock_checksum": selection_lock_checksum,
            "selection_coverage": selection_coverage,
            "analysis_protocol_checksum": _analysis_protocol_checksum(
                protocol, analysis_scope=args.analysis_scope
            ),
            "protocol_checksum": protocol.checksum,
            "method_registry_checksum": method_registry_checksum(protocol),
            "parameters_checksums": sorted(
                {row["parameters_checksum"] for row in rows}
            ),
            "inputs": [
                {
                    "path": str(Path(path).resolve()),
                    "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                }
                for path in args.input
            ],
            "row_count": len(rows),
            "locked_cell_count": 0 if locked_cells is None else len(locked_cells),
        }
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        print(f"analysis protocol refused: {error}", file=sys.stderr)
        return 2
    output = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
