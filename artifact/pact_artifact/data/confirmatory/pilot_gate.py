"""Apply the preregistered, method-blinded pilot expansion rules.

The input deliberately contains only variance-derived power and Monte Carlo error.
Method names, rankings, and comparative point estimates are rejected so this gate
cannot be used to tune the confirmatory data after looking at a winner.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from .decision_identity import decision_semantic_sha256

SUMMARY_SCHEMA = "pact.method-blinded-pilot-summary/v1"
DECISION_SCHEMA = "pact.static-allocation-data-protocol/v1"
OUTPUT_SCHEMA = "pact.confirmatory-expansion-decision/v1"


class PilotGateError(ValueError):
    """Pilot evidence cannot be used by the preregistered expansion gate."""


def evaluate_pilot_gate(
    decision: dict[str, Any], summary: dict[str, Any]
) -> dict[str, Any]:
    if decision.get("schema") != DECISION_SCHEMA:
        raise PilotGateError("unexpected decision-record schema")
    if summary.get("schema") != SUMMARY_SCHEMA:
        raise PilotGateError("unexpected method-blinded pilot-summary schema")
    forbidden = {
        "method",
        "method_name",
        "method_rank",
        "winner",
        "effect_estimate",
        "comparative_outcome",
    }
    leaked = sorted(forbidden.intersection(summary))
    if leaked:
        raise PilotGateError(f"pilot summary contains forbidden unblinded fields: {leaked}")
    allowed = {
        "schema",
        "method_blinded",
        "pilot_repository_count",
        "estimated_power_at_initial_repositories",
        "monte_carlo_error_to_between_repository_variation",
        "variance_estimator",
        "source_report_sha256",
        "runtime_protocol_checksum",
        "runtime_cells_per_episode",
    }
    unexpected = sorted(set(summary) - allowed)
    if unexpected:
        raise PilotGateError(f"pilot summary contains undeclared fields: {unexpected}")
    if summary.get("method_blinded") is not True:
        raise PilotGateError("pilot summary must declare method_blinded=true")

    protocol = decision["power_protocol"]
    repository_protocol = decision["repository_protocol"]
    episode_protocol = decision["episode_protocol"]
    power = float(summary["estimated_power_at_initial_repositories"])
    monte_carlo_ratio = float(
        summary["monte_carlo_error_to_between_repository_variation"]
    )
    if int(summary["pilot_repository_count"]) != int(
        repository_protocol["pilot_repositories"]
    ):
        raise PilotGateError("pilot repository count differs from the registered split")
    if not math.isfinite(power) or not 0 <= power <= 1:
        raise PilotGateError("estimated power must be in [0, 1]")
    if not math.isfinite(monte_carlo_ratio) or monte_carlo_ratio < 0:
        raise PilotGateError("Monte Carlo error ratio must be non-negative")
    source_checksum = summary.get("source_report_sha256")
    if not isinstance(source_checksum, str) or len(source_checksum) != 64:
        raise PilotGateError("pilot summary source checksum is missing or invalid")

    initial_repositories = int(repository_protocol["initial_confirmatory_repositories"])
    maximum_repositories = int(repository_protocol["maximum_confirmatory_repositories"])
    initial_seed_count = len(episode_protocol["activation_seeds"])
    maximum_seed_count = int(protocol["maximum_activation_seeds"])
    target_power = float(protocol["target_power"])
    monte_carlo_threshold = float(protocol["monte_carlo_error_ratio_threshold"])

    expand_repositories = power < target_power
    expand_seeds = monte_carlo_ratio > monte_carlo_threshold
    return {
        "schema": OUTPUT_SCHEMA,
        "status": "PILOT_GATE_DECISION",
        "method_blinded": True,
        "confirmatory_repositories": (
            maximum_repositories if expand_repositories else initial_repositories
        ),
        "activation_seed_count": maximum_seed_count if expand_seeds else initial_seed_count,
        "repository_expansion_triggered": expand_repositories,
        "seed_expansion_triggered": expand_seeds,
        "evidence": {
            "estimated_power_at_initial_repositories": power,
            "target_power": target_power,
            "monte_carlo_error_to_between_repository_variation": monte_carlo_ratio,
            "monte_carlo_error_ratio_threshold": monte_carlo_threshold,
        },
        "rule": "single_application_only_before_confirmatory_freeze",
        "source_report_sha256": source_checksum,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decision-record", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    decision_path = Path(args.decision_record)
    summary_path = Path(args.summary)
    output_path = Path(args.output)
    result = evaluate_pilot_gate(
        json.loads(decision_path.read_text(encoding="utf-8-sig")),
        json.loads(summary_path.read_text(encoding="utf-8-sig")),
    )
    result["input_bindings"] = {
        "decision_record_sha256": _sha256(decision_path),
        "decision_semantic_sha256": decision_semantic_sha256(
            json.loads(decision_path.read_text(encoding="utf-8-sig"))
        ),
        "method_blinded_summary_sha256": _sha256(summary_path),
        "source_report_sha256": result["source_report_sha256"],
    }
    if output_path.exists():
        raise FileExistsError(f"refusing to overwrite pilot decision: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
