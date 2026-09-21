"""Bind a completed Candidate-G40 bundle to a small external release descriptor."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.data.confirmatory.candidate_release import (  # noqa: E402
    build_release_descriptor,
    ordered_membership_sha256,
    sha256_file,
    tracked_tree_sha256,
    verify_candidate_payload,
    write_release_descriptor,
)
from pact_artifact.data.confirmatory.decision_identity import decision_semantic_sha256  # noqa: E402
from pact_artifact.data.confirmatory.selection import load_candidate_g40_manifest  # noqa: E402


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout.strip()


def _source_hashes(inputs: Path) -> dict[str, str]:
    report = json.loads((inputs / "preparation_report.json").read_text(encoding="utf-8-sig"))
    values = report.get("inputs")
    if not isinstance(values, dict):
        raise ValueError("preparation report does not bind source inputs")
    hashes = {str(key): str(value.get("sha256", "")) for key, value in values.items() if isinstance(value, dict)}
    if not hashes or any(len(value) != 64 for value in hashes.values()):
        raise ValueError("preparation report source checksums are incomplete")
    return hashes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decision-record", required=True)
    parser.add_argument("--inputs-root", required=True)
    parser.add_argument("--graph-root", required=True)
    parser.add_argument("--provenance", required=True)
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--output", default="docs/protocol/static_allocation_v1/CANDIDATE_40_RELEASE.json")
    args = parser.parse_args(argv)
    output = _path(args.output)
    if output.exists():
        raise FileExistsError(f"refusing to overwrite release descriptor: {output}")
    if _git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("tracked tree must be clean before publishing Candidate-G40")
    inputs, graph = _path(args.inputs_root), _path(args.graph_root)
    provenance, bundle, decision_path = _path(args.provenance), _path(args.bundle), _path(args.decision_record)
    if not bundle.is_file():
        raise FileNotFoundError(f"bundle does not exist: {bundle}")
    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())
        if any(name.endswith("CANDIDATE_40_RELEASE.json") for name in names):
            raise ValueError("external descriptor must not be placed inside its bundle")
        if not any(name.endswith("candidate_provenance.json") for name in names):
            raise ValueError("bundle does not contain Candidate provenance")
    payload = verify_candidate_payload({"inputs": inputs, "graph": graph}, provenance)
    decision = json.loads(decision_path.read_text(encoding="utf-8-sig"))
    membership = load_candidate_g40_manifest(inputs / "confirmatory_40_manifest.json", decision)
    descriptor = build_release_descriptor(
        candidate_payload_root=payload["candidate_payload_root"],
        bundle_sha256=sha256_file(bundle),
        ordered_membership_sha256=ordered_membership_sha256(membership),
        decision_semantic_sha256=decision_semantic_sha256(decision),
        builder_revision=_git("rev-parse", "HEAD"),
        builder_tracked_tree_sha256=tracked_tree_sha256(ROOT),
        git_version=_git("--version"),
        source_input_sha256=_source_hashes(inputs),
        algorithm_versions={
            "payload_inventory": "pact.candidate-g40-payload-inventory/v1",
            "raw_ancestry": "raw-ancestry-set/v1",
        },
    )
    write_release_descriptor(output, descriptor)
    print(json.dumps(descriptor, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
