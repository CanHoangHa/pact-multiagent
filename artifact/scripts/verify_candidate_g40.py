"""Verify a materialized Candidate-G40 package before publication or selection."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.candidate_verifier import verify_candidate_g40  # noqa: E402


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decision-record", required=True)
    parser.add_argument("--inputs-root", required=True)
    parser.add_argument("--graph-root", required=True)
    parser.add_argument("--provenance", required=True)
    parser.add_argument("--release-descriptor", required=True)
    args = parser.parse_args(argv)
    result = verify_candidate_g40(
        decision_record=_path(args.decision_record),
        inputs_root=_path(args.inputs_root),
        graph_root=_path(args.graph_root),
        provenance_path=_path(args.provenance),
        release_descriptor=_path(args.release_descriptor),
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
