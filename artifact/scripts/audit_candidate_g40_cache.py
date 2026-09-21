"""Fail-closed cache audit for the exact pre-pilot Candidate-G40 cohort."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.cache_audit import audit_candidate_g40_cache  # noqa: E402


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--decision-record",
        default="docs/protocol/static_allocation_v1/decision_record.json",
    )
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--cache-root", required=True)
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    result = audit_candidate_g40_cache(
        decision_record=_path(args.decision_record),
        manifest_path=_path(args.manifest),
        cache_root=_path(args.cache_root),
        output=_path(args.output) if args.output else None,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
