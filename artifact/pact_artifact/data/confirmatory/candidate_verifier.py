"""Verify the one active Candidate-G40 payload against its external descriptor."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .candidate_release import (
    CandidateReleaseError,
    ordered_membership_sha256,
    verify_candidate_payload,
    verify_release_descriptor,
)
from .decision_identity import decision_semantic_sha256
from .selection import load_candidate_g40_manifest


class CandidateVerifierError(ValueError):
    """The Candidate-G40 package is incomplete or has changed semantics."""


VARIANTS = {
    "interaction_weights_primary.json": "primary",
    "interaction_weights_sensitivity_730d.json": "sensitivity_730d",
    "interaction_weights_sensitivity_include_large.json": "sensitivity_include_large",
}


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise CandidateVerifierError(f"cannot read {path}") from error
    if not isinstance(value, dict):
        raise CandidateVerifierError(f"{path} must be a JSON object")
    return value


def _rows(path: Path, columns: list[str]) -> list[dict[str, Any]]:
    try:
        available = set(pq.read_schema(path).names)
    except OSError as error:
        raise CandidateVerifierError(f"cannot read {path}") from error
    missing = set(columns) - available
    if missing:
        raise CandidateVerifierError(f"{path} misses columns: {sorted(missing)}")
    return [
        row
        for batch in pq.ParquetFile(path).iter_batches(columns=columns, batch_size=4096)
        for row in batch.to_pylist()
    ]


def verify_candidate_g40(
    *,
    decision_record: str | Path,
    inputs_root: str | Path,
    graph_root: str | Path,
    provenance_path: str | Path,
    release_descriptor: str | Path,
) -> dict[str, Any]:
    """Fail closed on payload mutation, cohort leakage, or graph mismatch."""

    decision = _json(Path(decision_record))
    inputs = Path(inputs_root)
    graph = Path(graph_root)
    if decision.get("status") != "FROZEN":
        raise CandidateVerifierError("scientific decision policy must be FROZEN")
    manifest_path = inputs / "confirmatory_40_manifest.json"
    candidate_rows = load_candidate_g40_manifest(manifest_path, decision)
    try:
        payload = verify_candidate_payload(
            {"inputs": inputs, "graph": graph}, provenance_path
        )
        descriptor = verify_release_descriptor(
            release_descriptor,
            candidate_payload_root=payload["candidate_payload_root"],
            ordered_membership_sha256=ordered_membership_sha256(candidate_rows),
            decision_semantic_sha256=decision_semantic_sha256(decision),
        )
    except CandidateReleaseError as error:
        raise CandidateVerifierError(str(error)) from error

    split = _rows(
        inputs / "repository_split.parquet",
        ["repository_id", "partition", "eligibility_status", "candidate_rank", "reserve_rank"],
    )
    if len(split) != 64:
        raise CandidateVerifierError("Frozen64 split must contain exactly 64 rows")
    counts = Counter(str(row["partition"]) for row in split)
    expected = {
        "pilot": 5,
        "confirmatory_initial": 20,
        "confirmatory_expansion": 20,
        "reserve": 15,
        "ineligible": 4,
    }
    if dict(counts) != expected:
        raise CandidateVerifierError("Frozen64 split counts differ from the policy")
    declared_ineligible = {
        str(row["repository_id"]): int(row["eligible_h_tasks"])
        for row in decision["repository_protocol"].get("ineligible_repository_records", [])
    }
    actual_ineligible = {
        str(row["repository_id"]): row
        for row in split
        if row["partition"] == "ineligible"
    }
    if set(actual_ineligible) != set(declared_ineligible) or any(
        actual_ineligible[repository].get("candidate_rank") is not None
        or actual_ineligible[repository].get("reserve_rank") is not None
        or actual_ineligible[repository].get("eligibility_status") != "INELIGIBLE_COMMON_SUPPORT"
        for repository in actual_ineligible
    ):
        raise CandidateVerifierError("Frozen64 ineligible rows differ from policy")
    selected_ids = {str(row["repository_id"]) for row in candidate_rows}
    split_by_id = {str(row["repository_id"]): row for row in split}
    if len(split_by_id) != 64 or any(
        split_by_id[repository]["partition"] not in {"confirmatory_initial", "confirmatory_expansion"}
        for repository in selected_ids
    ):
        raise CandidateVerifierError("Candidate-G40 leaks a forbidden repository partition")

    resources = _rows(inputs / "resource_projection.parquet", ["repository_id", "resource"])
    resources_by_repository: dict[str, set[str]] = {}
    for row in resources:
        repository = str(row["repository_id"])
        if repository in selected_ids:
            resources_by_repository.setdefault(repository, set()).add(str(row["resource"]))
    expected_bases = {
        str(row["repository_id"]): str(row["base_commit_full"]) for row in candidate_rows
    }
    for filename, variant in VARIANTS.items():
        interaction_path = graph / filename
        interaction = _json(interaction_path)
        if interaction.get("status") != "CANDIDATE" or interaction.get("variant") != variant:
            raise CandidateVerifierError(f"wrong graph variant: {filename}")
        sources = interaction.get("source_artifacts")
        if not isinstance(sources, list):
            raise CandidateVerifierError(f"graph source artifacts missing: {filename}")
        for source in sources:
            evidence = graph / str(source.get("path", ""))
            if not evidence.is_file() or source.get("sha256") != _sha256(evidence):
                raise CandidateVerifierError(f"graph evidence binding fails: {filename}")
        repositories = interaction.get("repositories")
        if not isinstance(repositories, list) or {
            str(row.get("repository_id", "")) for row in repositories
        } != selected_ids:
            raise CandidateVerifierError(f"graph membership differs: {filename}")
        for repository in repositories:
            repository_id = str(repository["repository_id"])
            if str(repository.get("revision", "")) != expected_bases[repository_id]:
                raise CandidateVerifierError(f"graph base commit differs: {filename}")
            allowed_resources = resources_by_repository.get(repository_id, set())
            for edge in repository.get("edges", []):
                if edge.get("left") not in allowed_resources or edge.get("right") not in allowed_resources:
                    raise CandidateVerifierError(f"graph endpoint escapes projection: {filename}")
    return {
        "schema": "pact.candidate-g40-verification/v1",
        "status": "PASS",
        "candidate_payload_root": payload["candidate_payload_root"],
        "ordered_membership_sha256": ordered_membership_sha256(candidate_rows),
        "release_descriptor_sha256": _sha256(Path(release_descriptor)),
        "bundle_sha256": descriptor["bundle_sha256"],
        "repositories": len(candidate_rows),
        "graph_variants": sorted(VARIANTS.values()),
    }


__all__ = ["CandidateVerifierError", "verify_candidate_g40"]
