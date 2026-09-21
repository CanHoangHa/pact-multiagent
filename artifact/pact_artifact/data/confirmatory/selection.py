"""Validate the blinded pilot gate and materialize the final repository cohort."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

from .decision_identity import decision_semantic_sha256

GATE_SCHEMA = "pact.confirmatory-expansion-decision/v1"
SELECTION_SCHEMA = "pact.confirmatory-repository-selection/v1"
G40_MANIFEST_SCHEMA = "pact.confirmatory-g40-manifest/v1"
VIEW_SCHEMA = "pact.confirmatory-repository-view/v1"


class ConfirmatorySelectionError(ValueError):
    """The pilot gate cannot authorize a deterministic confirmatory cohort."""


def sha256_file(path: str | Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_pilot_gate(path: str | Path, decision: dict[str, Any]) -> dict[str, Any]:
    gate_path = Path(path)
    gate = json.loads(gate_path.read_text(encoding="utf-8-sig"))
    if not isinstance(gate, dict) or gate.get("schema") != GATE_SCHEMA:
        raise ConfirmatorySelectionError("unexpected pilot-gate schema")
    if gate.get("status") != "PILOT_GATE_DECISION" or gate.get("method_blinded") is not True:
        raise ConfirmatorySelectionError("confirmatory selection requires a method-blinded pilot gate")
    repository_policy = decision["repository_protocol"]
    allowed_counts = {
        int(repository_policy["initial_confirmatory_repositories"]),
        int(repository_policy["maximum_confirmatory_repositories"]),
    }
    count = gate.get("confirmatory_repositories")
    if isinstance(count, bool) or not isinstance(count, int) or count not in allowed_counts:
        raise ConfirmatorySelectionError("pilot gate selected an undeclared repository count")
    bindings = gate.get("input_bindings")
    if not isinstance(bindings, dict):
        raise ConfirmatorySelectionError("pilot gate has no input bindings")
    if bindings.get("decision_semantic_sha256") != decision_semantic_sha256(decision):
        raise ConfirmatorySelectionError("pilot gate policy differs from the current decision record")
    return gate


def materialize_selection(
    split_rows: Sequence[dict[str, Any]],
    decision: dict[str, Any],
    gate: dict[str, Any],
    *,
    gate_sha256: str,
) -> dict[str, Any]:
    repository_policy = decision["repository_protocol"]
    initial_count = int(repository_policy["initial_confirmatory_repositories"])
    maximum_count = int(repository_policy["maximum_confirmatory_repositories"])
    selected_count = int(gate["confirmatory_repositories"])
    initial = sorted(
        (row for row in split_rows if row["partition"] == "confirmatory_initial"),
        key=lambda row: str(row["repository_id"]),
    )
    expansion = sorted(
        (row for row in split_rows if row["partition"] == "confirmatory_expansion"),
        key=lambda row: (int(row["reserve_rank"]), str(row["repository_id"])),
    )
    if len(initial) != initial_count:
        raise ConfirmatorySelectionError("initial confirmatory cohort is incomplete")
    if len(expansion) != maximum_count - initial_count:
        raise ConfirmatorySelectionError("predeclared expansion cohort is incomplete")
    expected_ranks = list(range(1, len(expansion) + 1))
    if [int(row["reserve_rank"]) for row in expansion] != expected_ranks:
        raise ConfirmatorySelectionError("expansion cohort is not the predeclared reserve prefix")
    selected = initial + (expansion if selected_count == maximum_count else [])
    if len(selected) != selected_count:
        raise ConfirmatorySelectionError("pilot gate and selected repository count differ")
    return {
        "schema": SELECTION_SCHEMA,
        "status": "CANDIDATE_NOT_FROZEN",
        "method_blinded": True,
        "confirmatory_repository_count": selected_count,
        "repository_expansion_triggered": bool(gate["repository_expansion_triggered"]),
        "pilot_gate_sha256": gate_sha256,
        "decision_semantic_sha256": decision_semantic_sha256(decision),
        "repositories": [
            {
                "repository_id": str(row["repository_id"]),
                "base_commit_full": str(row["base_commit_full"]),
                "source_partition": str(row["partition"]),
                "reserve_rank": row.get("reserve_rank"),
            }
            for row in selected
        ],
    }


def load_candidate_g40_manifest(
    path: str | Path, decision: dict[str, Any]
) -> list[dict[str, Any]]:
    """Load the pre-pilot ordered maximum cohort without touching Git or inputs."""

    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ConfirmatorySelectionError("cannot read Candidate-G40 manifest") from error
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != G40_MANIFEST_SCHEMA
        or payload.get("status") != "CANDIDATE_NOT_FROZEN"
        or payload.get("decision_semantic_sha256") != decision_semantic_sha256(decision)
    ):
        raise ConfirmatorySelectionError("Candidate-G40 manifest is not bound to policy")
    rows = payload.get("repositories")
    policy = decision["repository_protocol"]
    initial = int(policy["initial_confirmatory_repositories"])
    maximum = int(policy["maximum_confirmatory_repositories"])
    if not isinstance(rows, list) or len(rows) != maximum:
        raise ConfirmatorySelectionError("Candidate-G40 manifest has wrong repository count")
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for rank, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ConfirmatorySelectionError("invalid Candidate-G40 row")
        repository = str(row.get("repository_id", ""))
        partition = str(row.get("source_partition", ""))
        expected_partition = (
            "confirmatory_initial" if rank <= initial else "confirmatory_expansion"
        )
        if (
            not repository
            or repository in seen
            or int(row.get("candidate_rank", 0)) != rank
            or partition != expected_partition
        ):
            raise ConfirmatorySelectionError("Candidate-G40 rank or partition is invalid")
        if rank > initial and int(row.get("reserve_rank", 0)) != rank - initial:
            raise ConfirmatorySelectionError("Candidate-G40 expansion is not the frozen prefix")
        seen.add(repository)
        normalized.append(
            {
                "candidate_rank": rank,
                "repository_id": repository,
                "base_commit_full": str(row.get("base_commit_full", "")),
                "source_partition": partition,
                "reserve_rank": row.get("reserve_rank"),
            }
        )
    return normalized


def materialize_candidate_view(
    candidate_rows: Sequence[dict[str, Any]],
    decision: dict[str, Any],
    gate: dict[str, Any],
    *,
    gate_sha256: str,
    parent_candidate_payload_root: str,
) -> dict[str, Any]:
    """Select the immutable 20/40 view; this boundary never extracts Git history."""

    if len(parent_candidate_payload_root) != 64:
        raise ConfirmatorySelectionError("Candidate payload root must be a SHA-256")
    count = int(gate["confirmatory_repositories"])
    policy = decision["repository_protocol"]
    allowed = {
        int(policy["initial_confirmatory_repositories"]),
        int(policy["maximum_confirmatory_repositories"]),
    }
    if count not in allowed:
        raise ConfirmatorySelectionError("pilot gate selected an undeclared repository count")
    rows = list(candidate_rows)
    if [int(row.get("candidate_rank", 0)) for row in rows] != list(
        range(1, len(rows) + 1)
    ):
        raise ConfirmatorySelectionError("Candidate-G40 rows are not rank ordered")
    selected = rows[:count]
    if len(selected) != count:
        raise ConfirmatorySelectionError("Candidate-G40 has too few repositories")
    return {
        "schema": VIEW_SCHEMA,
        "status": "SELECTED_NOT_FROZEN",
        "method_blinded": True,
        "confirmatory_repository_count": count,
        "repository_expansion_triggered": bool(gate["repository_expansion_triggered"]),
        "pilot_gate_sha256": gate_sha256,
        "decision_semantic_sha256": decision_semantic_sha256(decision),
        "parent_candidate_payload_root": parent_candidate_payload_root,
        "repositories": selected,
    }


__all__ = [
    "ConfirmatorySelectionError",
    "GATE_SCHEMA",
    "G40_MANIFEST_SCHEMA",
    "SELECTION_SCHEMA",
    "VIEW_SCHEMA",
    "load_candidate_g40_manifest",
    "load_pilot_gate",
    "materialize_candidate_view",
    "materialize_selection",
    "sha256_file",
]
