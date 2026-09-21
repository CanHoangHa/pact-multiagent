"""Write the one non-self-referential provenance root for a Candidate-G40 payload."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.candidate_release import (  # noqa: E402
    write_provenance_manifest,
)


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs-root", required=True)
    parser.add_argument("--graph-root", required=True)
    parser.add_argument("--output", default="artifact/data/confirmatory_g40_v6_candidate/candidate_provenance.json")
    args = parser.parse_args(argv)
    result = write_provenance_manifest(
        _path(args.output),
        {"inputs": _path(args.inputs_root), "graph": _path(args.graph_root)},
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
