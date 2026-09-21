from __future__ import annotations

import json

import pytest

from pact_artifact.data.confirmatory.decision_identity import (
    decision_semantic_sha256,
)
from pact_artifact.data.confirmatory.selection import (
    ConfirmatorySelectionError,
    load_pilot_gate,
    materialize_selection,
)


def _decision() -> dict:
    return {
        "schema": "pact.static-allocation-data-protocol/v1",
        "status": "PROPOSED_FOR_TEAM_FREEZE",
        "repository_protocol": {
            "initial_confirmatory_repositories": 2,
            "maximum_confirmatory_repositories": 4,
        },
        "interaction_graph_v1": {"status": "PROPOSED_FOR_TEAM_FREEZE"},
    }


def _split() -> list[dict]:
    return [
        {
            "repository_id": "owner/a",
            "base_commit_full": "a" * 40,
            "partition": "confirmatory_initial",
            "reserve_rank": None,
        },
        {
            "repository_id": "owner/b",
            "base_commit_full": "b" * 40,
            "partition": "confirmatory_initial",
            "reserve_rank": None,
        },
        {
            "repository_id": "owner/c",
            "base_commit_full": "c" * 40,
            "partition": "confirmatory_expansion",
            "reserve_rank": 1,
        },
        {
            "repository_id": "owner/d",
            "base_commit_full": "d" * 40,
            "partition": "confirmatory_expansion",
            "reserve_rank": 2,
        },
        {
            "repository_id": "owner/pilot",
            "base_commit_full": "e" * 40,
            "partition": "pilot",
            "reserve_rank": None,
        },
    ]


def _gate(decision: dict, count: int) -> dict:
    return {
        "schema": "pact.confirmatory-expansion-decision/v1",
        "status": "PILOT_GATE_DECISION",
        "method_blinded": True,
        "confirmatory_repositories": count,
        "repository_expansion_triggered": count == 4,
        "input_bindings": {
            "decision_semantic_sha256": decision_semantic_sha256(decision),
        },
    }


def test_selection_materializes_only_gate_authorized_confirmatory_repositories(tmp_path):
    decision = _decision()
    gate_path = tmp_path / "gate.json"
    gate_path.write_text(json.dumps(_gate(decision, 4)), encoding="utf-8")

    gate = load_pilot_gate(gate_path, decision)
    selection = materialize_selection(
        _split(), decision, gate, gate_sha256="f" * 64
    )

    assert selection["confirmatory_repository_count"] == 4
    assert [row["repository_id"] for row in selection["repositories"]] == [
        "owner/a",
        "owner/b",
        "owner/c",
        "owner/d",
    ]
    assert all(
        row["repository_id"] != "owner/pilot"
        for row in selection["repositories"]
    )


def test_selection_rejects_gate_bound_to_different_policy(tmp_path):
    decision = _decision()
    gate = _gate(decision, 2)
    gate["input_bindings"]["decision_semantic_sha256"] = "0" * 64
    gate_path = tmp_path / "gate.json"
    gate_path.write_text(json.dumps(gate), encoding="utf-8")

    with pytest.raises(ConfirmatorySelectionError, match="policy differs"):
        load_pilot_gate(gate_path, decision)
