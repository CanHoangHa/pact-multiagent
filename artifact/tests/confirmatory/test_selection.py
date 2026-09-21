from __future__ import annotations

import json
import inspect

import pytest

from pact_artifact.data.confirmatory.decision_identity import (
    decision_semantic_sha256,
)
from pact_artifact.data.confirmatory.selection import (
    ConfirmatorySelectionError,
    load_candidate_g40_manifest,
    load_pilot_gate,
    materialize_candidate_view,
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
        "candidate_graph_timing": "PRE_PILOT_EXACT_MAXIMUM_COHORT",
        "post_gate_graph_operation": "SLICE_ONLY_NO_EXTRACTION",
        "git_history_view": "RAW_ANCESTRY",
        "git_replace_policy": "IGNORE_REPLACE_REFS",
        "git_invocation_requirement": "NO_REPLACE_OBJECTS_FOR_ALL_SCIENTIFIC_READS",
        "history_window_policy": "CLAMP_TO_OBSERVABLE_RAW_ANCESTRY",
        "candidate_g40_order": {
            "initial": "repository_id_lexicographic_ascending",
            "expansion": "reserve_rank_ascending",
            "composition": "initial_then_expansion",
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


def test_decision_identity_binds_candidate_g40_science_but_not_governance_status():
    decision = _decision()
    baseline = decision_semantic_sha256(decision)

    frozen = json.loads(json.dumps(decision))
    frozen["status"] = "FROZEN"
    frozen["interaction_graph_v1"]["status"] = "FROZEN"
    assert decision_semantic_sha256(frozen) == baseline

    for field, changed in (
        ("candidate_graph_timing", "POST_PILOT"),
        ("post_gate_graph_operation", "REBUILD_G"),
        ("git_history_view", "FIRST_PARENT"),
        ("git_replace_policy", "ALLOW_REPLACE_REFS"),
        ("history_window_policy", "NOMINAL_ONLY"),
    ):
        mutated = json.loads(json.dumps(decision))
        mutated[field] = changed
        assert decision_semantic_sha256(mutated) != baseline

    mutated_order = json.loads(json.dumps(decision))
    mutated_order["candidate_g40_order"]["composition"] = "EXPANSION_THEN_INITIAL"
    assert decision_semantic_sha256(mutated_order) != baseline


def test_post_gate_view_is_a_rank_prefix_without_git_or_preparation(tmp_path):
    decision = _decision()
    manifest = {
        "schema": "pact.confirmatory-g40-manifest/v1",
        "status": "CANDIDATE_NOT_FROZEN",
        "decision_semantic_sha256": decision_semantic_sha256(decision),
        "repositories": [
            {
                "candidate_rank": index,
                "repository_id": f"owner/{chr(96 + index)}",
                "base_commit_full": chr(96 + index) * 40,
                "source_partition": (
                    "confirmatory_initial" if index <= 2 else "confirmatory_expansion"
                ),
                "reserve_rank": None if index <= 2 else index - 2,
            }
            for index in range(1, 5)
        ],
    }
    manifest_path = tmp_path / "g40.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    rows = load_candidate_g40_manifest(manifest_path, decision)
    view = materialize_candidate_view(
        rows,
        decision,
        _gate(decision, 2),
        gate_sha256="a" * 64,
        parent_candidate_payload_root="b" * 64,
    )

    assert [row["candidate_rank"] for row in view["repositories"]] == [1, 2]
    assert view["parent_candidate_payload_root"] == "b" * 64
    source = inspect.getsource(materialize_candidate_view)
    assert "subprocess" not in source
    assert "prepare" not in source
