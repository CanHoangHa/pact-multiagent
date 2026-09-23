from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pact_artifact.interaction_graph.git_history.freeze_projected import (
    ProjectedGraphFreezeError,
    freeze_projected_graph,
)
from pact_artifact.data.confirmatory.decision_identity import (
    decision_semantic_sha256,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path, value: dict) -> Path:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    return path


def _parquet(path: Path, rows: list[dict]) -> Path:
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def _fixture(tmp_path: Path, *, frozen: bool = True) -> tuple[Path, Path]:
    inputs = tmp_path / "confirmatory_inputs_v6_candidate"
    graph = tmp_path / "confirmatory_g_v6_candidate"
    inputs.mkdir()
    graph.mkdir()
    split = _parquet(
        inputs / "repository_split.parquet",
        [
            {
                "repository_id": "owner/pilot",
                "base_commit_full": "a" * 40,
                "partition": "pilot",
            },
            {
                "repository_id": "owner/confirmatory",
                "base_commit_full": "b" * 40,
                "partition": "confirmatory_initial",
            },
        ],
    )
    projection = _parquet(
        inputs / "resource_projection.parquet",
        [
            {"repository_id": repo, "resource": resource}
            for repo in ("owner/pilot", "owner/confirmatory")
            for resource in ("src/a.py", "src/b.py")
        ],
    )
    for name in (
        "selected_tasks.parquet",
        "episodes_all_candidate.parquet",
    ):
        _parquet(inputs / name, [{"value": name}])
    evidence = _parquet(
        graph / "projected_cochange_edges.parquet",
        [{"repository_id": "owner/confirmatory", "weight": 0.5}],
    )
    repositories = []
    for repository, revision in (("owner/confirmatory", "b" * 40),):
        repositories.append(
            {
                "repository_id": repository,
                "revision": revision,
                "default_collision": 1.0,
                "collision": {},
                "windows_disjoint": True,
                "edges": [
                    {
                        "left": "src/a.py",
                        "right": "src/b.py",
                        "weight": 0.5,
                        "evidence_types": ["COCHANGE"],
                        "evidence_refs": ["fixture"],
                        "evidence_timestamp": "2024-01-01T00:00:00+00:00",
                        "cutoff_timestamp": "2025-01-01T00:00:00+00:00",
                        "future_leakage": False,
                    }
                ],
            }
        )
    candidate = _json(
        graph / "interaction_weights_candidate.json",
        {
            "schema": "pact.confirmatory-interaction/v1",
            "status": "CANDIDATE",
            "weight_policy": {
                "name": "cochange_jaccard",
                "version": 1,
                "normalization": "jaccard",
                "truncation": "exclude_commits_over_100_files",
                "collision_policy": "unit_same_file",
                "independent_of_h": True,
                "zero_independent_edge_policy": "retain_as_declared_control",
            },
            "source_artifacts": [
                {"path": evidence.name, "sha256": _sha(evidence)}
            ],
            "repositories": repositories,
        },
    )
    decision_payload = {
            "schema": "pact.static-allocation-data-protocol/v1",
            "status": "FROZEN" if frozen else "PROPOSED_FOR_TEAM_FREEZE",
            "repository_protocol": {
                "pilot_repositories": 1,
                "initial_confirmatory_repositories": 1,
                "maximum_confirmatory_repositories": 1,
            },
            "interaction_graph_v1": {
                "status": "FROZEN" if frozen else "PROPOSED_FOR_TEAM_FREEZE"
            },
        }
    decision = _json(
        tmp_path / "decision.json",
        decision_payload,
    )
    selection = _json(
        graph / "confirmatory_selection.json",
        {
            "schema": "pact.confirmatory-repository-selection/v1",
            "status": "CANDIDATE_NOT_FROZEN",
            "method_blinded": True,
            "confirmatory_repository_count": 1,
            "repository_expansion_triggered": False,
            "pilot_gate_sha256": "c" * 64,
            "decision_semantic_sha256": decision_semantic_sha256(decision_payload),
            "repositories": [
                {
                    "repository_id": "owner/confirmatory",
                    "base_commit_full": "b" * 40,
                    "source_partition": "confirmatory_initial",
                    "reserve_rank": None,
                }
            ],
        },
    )
    inputs_by_name = {
        path.name: _sha(path)
        for path in (
            split,
            projection,
            inputs / "selected_tasks.parquet",
            inputs / "episodes_all_candidate.parquet",
        )
    }
    _json(
        graph / "projected_g_report.json",
        {
            "schema": "pact.projected-cochange-report/v1",
            "status": "CANDIDATE_NOT_FROZEN",
            "decision_record": {
                "sha256": _sha(decision),
                "semantic_sha256": decision_semantic_sha256(decision_payload),
            },
            "inputs": inputs_by_name,
            "outputs": {
                evidence.name: _sha(evidence),
                candidate.name: _sha(candidate),
                selection.name: _sha(selection),
            },
        },
    )
    return graph, decision


def test_freeze_projected_graph_binds_maximum_cohort_and_checksums(tmp_path):
    graph, decision = _fixture(tmp_path)

    report = freeze_projected_graph(graph, decision)

    frozen = json.loads((graph / "interaction_weights_frozen.json").read_text())
    assert report["status"] == "PASS"
    assert report["repositories"] == 1
    assert report["edges"] == 1
    assert frozen["status"] == "FROZEN"
    assert frozen["freeze"]["decision_record_sha256"] == _sha(decision)


def test_freeze_projected_graph_refuses_unapproved_decision(tmp_path):
    graph, decision = _fixture(tmp_path, frozen=False)

    with pytest.raises(ProjectedGraphFreezeError, match="decision record must be FROZEN"):
        freeze_projected_graph(graph, decision)
