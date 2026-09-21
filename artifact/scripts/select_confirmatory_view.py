"""Create a 20/40 confirmatory view by slicing a verified Candidate-G40 package."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.selection import (  # noqa: E402
    load_candidate_g40_manifest,
    load_pilot_gate,
    materialize_candidate_view,
)
from pact_artifact.data.confirmatory.candidate_verifier import verify_candidate_g40  # noqa: E402


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decision-record", required=True)
    parser.add_argument("--candidate-manifest", required=True)
    parser.add_argument("--pilot-gate", required=True)
    parser.add_argument("--inputs-root", required=True)
    parser.add_argument("--graph-root", required=True)
    parser.add_argument("--provenance", required=True)
    parser.add_argument("--release-descriptor", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    output = _path(args.output)
    if output.exists():
        raise FileExistsError(f"refusing to overwrite selected view: {output}")
    decision = json.loads(_path(args.decision_record).read_text(encoding="utf-8-sig"))
    candidate_manifest = _path(args.candidate_manifest)
    gate_path = _path(args.pilot_gate)
    rows = load_candidate_g40_manifest(candidate_manifest, decision)
    gate = load_pilot_gate(gate_path, decision)
    verified = verify_candidate_g40(
        decision_record=_path(args.decision_record),
        inputs_root=_path(args.inputs_root),
        graph_root=_path(args.graph_root),
        provenance_path=_path(args.provenance),
        release_descriptor=_path(args.release_descriptor),
    )
    view = materialize_candidate_view(
        rows,
        decision,
        gate,
        gate_sha256=_sha256(gate_path),
        parent_candidate_payload_root=verified["candidate_payload_root"],
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(view, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(view, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
