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
    adjusted_robustness_model,
    analyze,
    blind_summary,
    read_episode_rows,
    write_summary,
)
from pact_artifact.pilot_gate import (  # noqa: E402
    DEFAULT_PILOT_GATE_PATH,
    load_pilot_gate,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    DEFAULT_RUNTIME_PROTOCOL_PATH,
    load_runtime_protocol,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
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
    parser.add_argument("--bootstrap-samples", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--pilot-blinded",
        action="store_true",
        help="write only the registered method-blinded pilot summary",
    )
    parser.add_argument(
        "--pilot-config",
        default=str(DEFAULT_PILOT_GATE_PATH),
        help="registered pilot-gate configuration",
    )
    parser.add_argument(
        "--runlist-report",
        default=None,
        help="PASS frozen runlist report required for pilot/confirmatory analysis",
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
        protocol = load_runtime_protocol(args.protocol)
        rows = read_episode_rows(args.input)
        evidence = {str(row.get("evidence_class", "")) for row in rows}
        requires_frozen_grid = bool(evidence & {"pilot", "confirmatory"})
        if requires_frozen_grid and not args.runlist_report:
            raise ValueError(
                "pilot/confirmatory analysis requires --runlist-report"
            )
        pilot_config = load_pilot_gate(args.pilot_config) if args.pilot_blinded else None
        if pilot_config is not None:
            if args.adjusted_model:
                raise ValueError("adjusted robustness output is not permitted while blinded")
            if protocol.protocol_version != pilot_config.protocol_version:
                raise ValueError("pilot gate is bound to a different runtime protocol")
            if evidence != {pilot_config.required_evidence_class}:
                raise ValueError(
                    "pilot-blinded analysis requires only "
                    f"{pilot_config.required_evidence_class!r} evidence, got {sorted(evidence)}"
                )
        summary = analyze(
            rows,
            protocol=protocol,
            gamma=args.gamma,
            bootstrap_samples=args.bootstrap_samples,
            seed=args.seed,
            allow_nonconfirmatory=args.allow_nonconfirmatory or args.pilot_blinded,
            runlist_report=args.runlist_report,
        )
        if pilot_config is not None:
            summary = blind_summary(
                summary, protocol=protocol, commitment=pilot_config.commitment
            )
            summary["pilot_gate"] = {
                "config_checksum": pilot_config.checksum,
                "gate_rule_version": pilot_config.gate_rule_version,
            }
            summary["input_artifact_digests"] = [
                hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in args.input
            ]
        else:
            summary["input_files"] = [
                {
                    "path": str(Path(path).resolve()),
                    "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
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
