"""Fail-closed promotion of a projected COCHANGE candidate to frozen G evidence.

The extractor always emits candidate evidence.  This module is the only supported
promotion boundary: it requires an already-frozen team decision, re-hashes every
declared artifact, checks the maximum 5+40 repository cohort and validates every
edge against the frozen resource projection before writing a new immutable spec.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import pyarrow.parquet as pq

from .projected import INTERACTION_SCHEMA, REPORT_SCHEMA

FREEZE_REPORT_SCHEMA = "pact.projected-cochange-freeze/v1"
DECISION_SCHEMA = "pact.static-allocation-data-protocol/v1"


class ProjectedGraphFreezeError(ValueError):
    """Candidate projected G does not satisfy the frozen policy."""


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _load_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ProjectedGraphFreezeError(f"cannot read {label}: {path}") from error
    if not isinstance(value, dict):
        raise ProjectedGraphFreezeError(f"{label} must be a JSON object")
    return value


def _timestamp(value: Any, label: str) -> datetime:
    if not isinstance(value, str):
        raise ProjectedGraphFreezeError(f"{label} must be an ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ProjectedGraphFreezeError(f"{label} must be an ISO timestamp") from error
    if parsed.tzinfo is None:
        raise ProjectedGraphFreezeError(f"{label} must include a timezone")
    return parsed


def freeze_projected_graph(
    candidate_root: str | Path,
    decision_record: str | Path,
    *,
    inputs_root: str | Path | None = None,
    output: str | Path | None = None,
    report_output: str | Path | None = None,
) -> dict[str, Any]:
    root = Path(candidate_root).resolve()
    decision_path = Path(decision_record).resolve()
    candidate_path = root / "interaction_weights_candidate.json"
    build_report_path = root / "projected_g_report.json"
    input_root = (
        Path(inputs_root).resolve()
        if inputs_root is not None
        else root.parent / root.name.replace("confirmatory_g_", "confirmatory_inputs_")
    )
    split_path = input_root / "repository_split.parquet"
    projection_path = split_path.parent / "resource_projection.parquet"
    frozen_path = (
        Path(output).resolve()
        if output is not None
        else root / "interaction_weights_frozen.json"
    )
    freeze_report_path = (
        Path(report_output).resolve()
        if report_output is not None
        else root / "g_freeze_report.json"
    )
    for destination in (frozen_path, freeze_report_path):
        if destination.exists():
            raise FileExistsError(f"refusing to overwrite frozen G artifact: {destination}")

    decision = _load_json(decision_path, "decision record")
    if decision.get("schema") != DECISION_SCHEMA or decision.get("status") != "FROZEN":
        raise ProjectedGraphFreezeError("decision record must be FROZEN")
    policy = decision.get("interaction_graph_v1")
    if not isinstance(policy, dict) or policy.get("status") != "FROZEN":
        raise ProjectedGraphFreezeError("interaction policy must be FROZEN")

    candidate = _load_json(candidate_path, "candidate interaction specification")
    if candidate.get("schema") != INTERACTION_SCHEMA or candidate.get("status") != "CANDIDATE":
        raise ProjectedGraphFreezeError("interaction input must be a CANDIDATE specification")
    report = _load_json(build_report_path, "projected G build report")
    if report.get("schema") != REPORT_SCHEMA or report.get("status") != "CANDIDATE_NOT_FROZEN":
        raise ProjectedGraphFreezeError("projected G report is not a candidate build report")
    decision_sha = _sha256(decision_path)
    if report.get("decision_record", {}).get("sha256") != decision_sha:
        raise ProjectedGraphFreezeError("projected G was not built from this frozen decision")

    report_outputs = report.get("outputs")
    if not isinstance(report_outputs, dict):
        raise ProjectedGraphFreezeError("projected G report has no output checksums")
    for name, expected in report_outputs.items():
        source = root / str(name)
        if not source.is_file() or _sha256(source) != expected:
            raise ProjectedGraphFreezeError(f"projected G output checksum mismatch: {name}")

    inputs_root = split_path.parent
    report_inputs = report.get("inputs")
    if not isinstance(report_inputs, dict):
        raise ProjectedGraphFreezeError("projected G report has no input checksums")
    for name, expected in report_inputs.items():
        source = inputs_root / str(name)
        if not source.is_file() or _sha256(source) != expected:
            raise ProjectedGraphFreezeError(f"projected G input checksum mismatch: {name}")

    split_rows = pq.read_table(split_path).to_pylist()
    active_rows = [row for row in split_rows if row["partition"] != "reserve"]
    repository_policy = decision["repository_protocol"]
    expected_count = int(repository_policy["pilot_repositories"]) + int(
        repository_policy["maximum_confirmatory_repositories"]
    )
    if len(active_rows) != expected_count:
        raise ProjectedGraphFreezeError("maximum authorized repository cohort is incomplete")
    expected_revisions = {
        str(row["repository_id"]): str(row["base_commit_full"])
        for row in active_rows
    }
    resources: dict[str, set[str]] = {}
    for row in pq.read_table(projection_path).to_pylist():
        resources.setdefault(str(row["repository_id"]), set()).add(str(row["resource"]))

    repositories = candidate.get("repositories")
    if not isinstance(repositories, list) or len(repositories) != expected_count:
        raise ProjectedGraphFreezeError("candidate G does not cover the maximum cohort")
    seen_repositories: set[str] = set()
    edge_count = 0
    for entry in repositories:
        if not isinstance(entry, dict):
            raise ProjectedGraphFreezeError("invalid candidate G repository entry")
        repository = str(entry.get("repository_id", ""))
        if repository in seen_repositories or repository not in expected_revisions:
            raise ProjectedGraphFreezeError(f"unexpected or duplicate G repository: {repository}")
        seen_repositories.add(repository)
        if entry.get("revision") != expected_revisions[repository]:
            raise ProjectedGraphFreezeError(f"G revision mismatch: {repository}")
        if entry.get("windows_disjoint") is not True:
            raise ProjectedGraphFreezeError(f"G windows must be disjoint: {repository}")
        seen_edges: set[tuple[str, str]] = set()
        for edge in entry.get("edges", []):
            left, right = edge.get("left"), edge.get("right")
            if not isinstance(left, str) or not isinstance(right, str) or left >= right:
                raise ProjectedGraphFreezeError(f"invalid canonical G edge: {repository}")
            if left not in resources.get(repository, set()) or right not in resources.get(repository, set()):
                raise ProjectedGraphFreezeError(f"G edge escapes resource projection: {repository}")
            key = (left, right)
            if key in seen_edges:
                raise ProjectedGraphFreezeError(f"duplicate G edge: {repository}:{key}")
            seen_edges.add(key)
            weight = edge.get("weight")
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or not 0 <= float(weight) <= 1
            ):
                raise ProjectedGraphFreezeError(f"invalid G weight: {repository}:{key}")
            if edge.get("evidence_types") != ["COCHANGE"] or edge.get("future_leakage") is not False:
                raise ProjectedGraphFreezeError(f"invalid G evidence contract: {repository}:{key}")
            if _timestamp(edge.get("evidence_timestamp"), "evidence timestamp") >= _timestamp(
                edge.get("cutoff_timestamp"), "cutoff timestamp"
            ):
                raise ProjectedGraphFreezeError(f"future G evidence: {repository}:{key}")
            edge_count += 1
    if seen_repositories != set(expected_revisions):
        raise ProjectedGraphFreezeError("candidate G repository membership is incomplete")

    source_artifacts = candidate.get("source_artifacts")
    if not isinstance(source_artifacts, list) or not source_artifacts:
        raise ProjectedGraphFreezeError("candidate G has no source artifacts")
    for artifact in source_artifacts:
        source = root / str(artifact.get("path", ""))
        if not source.is_file() or _sha256(source) != artifact.get("sha256"):
            raise ProjectedGraphFreezeError("candidate G source artifact checksum mismatch")

    frozen = json.loads(json.dumps(candidate))
    frozen["status"] = "FROZEN"
    frozen["freeze"] = {
        "decision_record_sha256": decision_sha,
        "candidate_interaction_sha256": _sha256(candidate_path),
        "projected_g_report_sha256": _sha256(build_report_path),
        "repository_count": expected_count,
        "edge_count": edge_count,
    }
    frozen_path.parent.mkdir(parents=True, exist_ok=True)
    frozen_path.write_text(
        json.dumps(frozen, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    freeze_report = {
        "schema": FREEZE_REPORT_SCHEMA,
        "status": "PASS",
        "decision_record_sha256": decision_sha,
        "candidate_interaction_sha256": _sha256(candidate_path),
        "projected_g_report_sha256": _sha256(build_report_path),
        "frozen_interaction_sha256": _sha256(frozen_path),
        "repositories": expected_count,
        "edges": edge_count,
        "source_artifacts": frozen["source_artifacts"],
    }
    freeze_report_path.write_text(
        json.dumps(
            freeze_report,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return freeze_report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-root", required=True)
    parser.add_argument("--decision-record", required=True)
    parser.add_argument("--inputs-root")
    parser.add_argument("--output")
    parser.add_argument("--report-output")
    args = parser.parse_args(argv)
    result = freeze_projected_graph(
        args.candidate_root,
        args.decision_record,
        inputs_root=args.inputs_root,
        output=args.output,
        report_output=args.report_output,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
