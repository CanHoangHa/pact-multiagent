"""Retired post-gate graph builder retained only to reject obsolete invocations.

``--phase candidate`` accepts a proposed policy plus the single-use method-blinded
pilot-gate decision.  It materializes the predeclared 20/40 cohort and builds G
without claiming confirmatory status.  ``--phase freeze`` is the later promotion
boundary and requires explicit team/GVHD ``FROZEN`` approval.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.preparation import prepare  # noqa: E402
from pact_artifact.interaction_graph.git_history.freeze_projected import (  # noqa: E402
    freeze_projected_graph,
)
from pact_artifact.interaction_graph.git_history.projected import (  # noqa: E402
    build_candidate_g,
)


def _path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def main(argv: list[str] | None = None) -> int:
    raise SystemExit(
        "obsolete flow: use build_candidate_g40.py before pilot, then "
        "select_confirmatory_view.py after the method-blinded gate"
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="artifact/configs/confirmatory_data_v1.json",
    )
    parser.add_argument(
        "--phase",
        choices=("candidate", "freeze"),
        required=True,
    )
    parser.add_argument(
        "--pilot-gate",
        help="method-blinded pilot-gate decision; required for candidate build",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="validate the selected phase without writing outputs",
    )
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    config_path = _path(args.config).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    decision_path = _path(config["decision_record"]).resolve()
    decision = json.loads(decision_path.read_text(encoding="utf-8-sig"))
    policy = decision.get("interaction_graph_v1")
    if not isinstance(policy, dict):
        raise ValueError("decision record has no interaction-graph policy")
    for field in ("tasks", "h_nodes", "h_edges", "repositories", "parameters"):
        source = _path(config[field])
        if not source.is_file():
            raise FileNotFoundError(f"missing production-G input: {source}")
    output_root = _path(config["output_root"])
    graph_root = _path(config["g_output_root"])
    if args.phase == "candidate":
        if decision.get("status") not in {"PROPOSED_FOR_TEAM_FREEZE", "FROZEN"}:
            raise ValueError("decision record is not an approved candidate-build input")
        if policy.get("status") not in {"PROPOSED_FOR_TEAM_FREEZE", "FROZEN"}:
            raise ValueError("interaction-graph policy is not an approved candidate-build input")
        if not args.pilot_gate:
            raise ValueError("--pilot-gate is required for candidate production G")
        gate_path = _path(args.pilot_gate).resolve()
        if not gate_path.is_file():
            raise FileNotFoundError(f"missing method-blinded pilot gate: {gate_path}")
        if output_root.exists() or graph_root.exists():
            raise FileExistsError(
                "candidate outputs already exist; use a new versioned config, never overwrite"
            )
        if args.check_only:
            print(
                json.dumps(
                    {
                        "status": "READY",
                        "phase": "candidate",
                        "decision_status": decision.get("status"),
                        "pilot_gate": gate_path.as_posix(),
                        "output_root": output_root.as_posix(),
                        "g_output_root": graph_root.as_posix(),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0
        preparation_report = prepare(config_path)
        graph_report = build_candidate_g(
            config_path,
            pilot_gate_path=gate_path,
        )
        print(
            json.dumps(
                {
                    "status": "CANDIDATE_NOT_FROZEN",
                    "phase": "candidate",
                    "preparation": preparation_report,
                    "projected_g": graph_report,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    if decision.get("status") != "FROZEN":
        raise ValueError("team decision record must be FROZEN before G promotion")
    if policy.get("status") != "FROZEN":
        raise ValueError("interaction-graph policy must be FROZEN before G promotion")
    if not output_root.is_dir() or not graph_root.is_dir():
        raise FileNotFoundError("candidate preparation/G outputs do not exist")
    for destination in (
        graph_root / "interaction_weights_frozen.json",
        graph_root / "g_freeze_report.json",
    ):
        if destination.exists():
            raise FileExistsError(f"refusing to overwrite frozen G artifact: {destination}")
    if args.check_only:
        print(
            json.dumps(
                {
                    "status": "READY",
                    "phase": "freeze",
                    "decision_record": decision_path.as_posix(),
                    "output_root": output_root.as_posix(),
                    "g_output_root": graph_root.as_posix(),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    freeze_report = freeze_projected_graph(
        graph_root,
        decision_path,
        inputs_root=output_root,
    )
    print(
        json.dumps(
            {
                "status": "PASS",
                "phase": "freeze",
                "freeze": freeze_report,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
