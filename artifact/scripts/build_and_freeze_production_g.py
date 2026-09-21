"""Build the maximum-cohort workload and freeze production COCHANGE G.

This command is intentionally unavailable until the team decision and nested G
policy both say ``FROZEN``.  It creates new versioned candidate directories, runs
the Git-history projection, independently verifies the result and finally emits
``interaction_weights_frozen.json`` plus ``g_freeze_report.json``.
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="artifact/configs/confirmatory_data_v1.json",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="validate the frozen decision and fresh output paths without building",
    )
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    config_path = _path(args.config).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    decision_path = _path(config["decision_record"]).resolve()
    decision = json.loads(decision_path.read_text(encoding="utf-8-sig"))
    if decision.get("status") != "FROZEN":
        raise ValueError("team decision record must be FROZEN before production G")
    policy = decision.get("interaction_graph_v1")
    if not isinstance(policy, dict) or policy.get("status") != "FROZEN":
        raise ValueError("interaction-graph policy must be FROZEN before production G")
    for field in ("tasks", "h_nodes", "h_edges", "repositories", "parameters"):
        source = _path(config[field])
        if not source.is_file():
            raise FileNotFoundError(f"missing production-G input: {source}")
    output_root = _path(config["output_root"])
    graph_root = _path(config["g_output_root"])
    if output_root.exists() or graph_root.exists():
        raise FileExistsError(
            "production-G outputs already exist; use a new versioned config, never overwrite"
        )
    if args.check_only:
        print(
            json.dumps(
                {
                    "status": "READY",
                    "decision_record": decision_path.as_posix(),
                    "output_root": output_root.as_posix(),
                    "g_output_root": graph_root.as_posix(),
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    preparation_report = prepare(config_path)
    graph_report = build_candidate_g(config_path)
    freeze_report = freeze_projected_graph(
        graph_root,
        decision_path,
        inputs_root=output_root,
    )
    print(
        json.dumps(
            {
                "status": "PASS",
                "preparation": preparation_report,
                "projected_g": graph_report,
                "freeze": freeze_report,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
