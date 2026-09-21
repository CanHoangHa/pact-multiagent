"""Validate the blinded pilot gate and materialize the final repository cohort."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Sequence

from .decision_identity import decision_semantic_sha256

GATE_SCHEMA = "pact.confirmatory-expansion-decision/v1"
SELECTION_SCHEMA = "pact.confirmatory-repository-selection/v1"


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


__all__ = [
    "ConfirmatorySelectionError",
    "GATE_SCHEMA",
    "SELECTION_SCHEMA",
    "load_pilot_gate",
    "materialize_selection",
    "sha256_file",
]
