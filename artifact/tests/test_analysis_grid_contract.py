from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pact_artifact.analysis import analyze
from pact_artifact.analysis_grid import (
    build_expected_universe,
    load_frozen_runlist_report,
    validate_complete_grid,
)
from pact_artifact.analysis import validate_analysis_inputs
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.protocol import method_registry_checksum
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from pact_artifact.coordination.protocol import load_runtime_protocol


def _fixture(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    manifest_object = build_manifest(
        episode_id="episode-a",
        repository="repo-a",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-0",
                granularity="file",
                repo_resources=("pkg/mod.py",),
                required_tests=(),
            ),
        ),
        generation=CandidateGeneration(
            "uniform_workspace_worker_product",
            1,
            ReplicaTopology(workspace_replicas=1, validation_workers=1),
        ),
        interaction=AbstractInteraction(),
        interaction_provenance="fixture",
        seed=17,
        notes={"evidence_class": "confirmatory"},
    )
    manifest = manifest_dir / "episode-a.json"
    manifest.write_text(manifest_object.serialize(), encoding="utf-8")
    checksum = manifest_object.checksum()
    runlist = tmp_path / "runlist.txt"
    runlist.write_text("manifests/episode-a.json\n", encoding="utf-8")
    report = tmp_path / "report.json"
    report.write_text(
        json.dumps(
            {
                "status": "PASS",
                "exhaustive_union": True,
                "disjoint_union": True,
                "total_manifests": 1,
                "runlists": [
                    {
                        "runlist": "runlist.txt",
                        "runlist_sha256": hashlib.sha256(runlist.read_bytes()).hexdigest(),
                        "manifest_count": 1,
                        "manifest_ids": [checksum],
                        "manifest_sha256": [checksum],
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return report, {"manifest_checksum": checksum, "episode_id": "episode-a", "repository": "repo-a"}


def _rows(protocol, identity: dict[str, str]) -> list[dict[str, str]]:
    rows = []
    parameters = load_parameters(gamma=protocol.primary_gamma)
    registry = method_registry_checksum(protocol)
    for method in protocol.primary_methods + protocol.ablation_methods:
        for slot in protocol.seed_slots:
            for repetition in range(protocol.repetitions):
                rows.append(
                    {
                        **identity,
                        "method": method,
                        "gamma": str(protocol.primary_gamma),
                        "seed_slot": str(slot),
                        "repetition_index": str(repetition),
                        "evidence_class": "confirmatory",
                        "runtime_protocol_version": protocol.protocol_version,
                        "protocol_checksum": protocol.checksum,
                        "parameters_checksum": parameters.checksum,
                        "parameters_file_checksum": parameters.file_checksum,
                        "method_registry_checksum": registry,
                        "modeled_social_cost": "80.0" if method == "pact" else "100.0",
                        "termination": "completed",
                    }
                )
    return rows


def test_complete_grid_binds_runlist_identity_and_recommendation(tmp_path):
    protocol = load_runtime_protocol()
    report, identity = _fixture(tmp_path)
    frozen = load_frozen_runlist_report(report)
    summary = validate_complete_grid(
        _rows(protocol, identity),
        protocol,
        frozen,
        gamma=protocol.primary_gamma,
        evidence_class="confirmatory",
    )

    assert summary["expected_row_count"] == 10 * 6 * 6
    assert summary["observed_row_count"] == summary["expected_row_count"]
    assert summary["seed_slots"] == [0, 1, 2, 3, 4, 5]
    assert "confirmatory_seed_slot_recommendation" not in summary
    assert "confirmatory_repository_recommendation" not in summary
    assert summary["runlist_universe_digest"]
    assert len(build_expected_universe(frozen, protocol, gamma=protocol.primary_gamma)) == 360


def test_ten_methods_in_one_cell_are_not_a_complete_grid(tmp_path):
    protocol = load_runtime_protocol()
    report, identity = _fixture(tmp_path)
    frozen = load_frozen_runlist_report(report)

    with pytest.raises(ValueError, match="not exhaustive"):
        validate_complete_grid(
            _rows(protocol, identity)[:10],
            protocol,
            frozen,
            gamma=protocol.primary_gamma,
            evidence_class="confirmatory",
        )


def test_changed_runlist_is_rejected_by_report_digest(tmp_path):
    report, _ = _fixture(tmp_path)
    (tmp_path / "runlist.txt").write_text("manifests/episode-a.json\n# changed\n", encoding="utf-8")

    with pytest.raises(ValueError, match="checksum mismatch"):
        load_frozen_runlist_report(report)


def test_windows_transport_separator_is_normalized_for_source_shards(tmp_path):
    report, _ = _fixture(tmp_path)
    manifest_path = "manifests/episode-a.json"
    shard = tmp_path / "physical" / "shard-00.jsonl"
    shard.parent.mkdir()
    shard.write_text(manifest_path + "\n", encoding="utf-8")
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["runlists"][0]["source_shards"] = {
        "shard-00": {
            "path": "physical\\shard-00.jsonl",
            "sha256": hashlib.sha256(shard.read_bytes()).hexdigest(),
            "manifest_count": 1,
        }
    }
    report.write_text(json.dumps(payload), encoding="utf-8")

    frozen = load_frozen_runlist_report(report)
    assert frozen.runlists[0]["source_shards"][0]["manifest_count"] == 1


def test_malformed_manifest_is_not_accepted_as_a_semantic_identity(tmp_path):
    report, _ = _fixture(tmp_path)
    malformed = tmp_path / "manifests" / "malformed.json"
    malformed.write_text(
        json.dumps(
            {
                "episode_id": "malformed",
                "repository": "repo-a",
                "evidence_class": "confirmatory",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    runlist = tmp_path / "runlist.txt"
    runlist.write_text("manifests/malformed.json\n", encoding="utf-8")
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["runlists"][0]["runlist_sha256"] = hashlib.sha256(runlist.read_bytes()).hexdigest()
    payload["runlists"][0]["manifest_ids"] = ["malformed"]
    fallback_checksum = hashlib.sha256(
        (json.dumps(json.loads(malformed.read_text()), sort_keys=True, indent=2) + "\n").encode()
    ).hexdigest()
    payload["runlists"][0]["manifest_sha256"] = [fallback_checksum]
    report.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="schema|manifest"):
        load_frozen_runlist_report(report)


def test_direct_confirmatory_analysis_requires_frozen_runlist(tmp_path):
    protocol = load_runtime_protocol()
    identity = _fixture(tmp_path)[1]
    with pytest.raises(ValueError, match="requires a frozen runlist report"):
        analyze(
            _rows(protocol, identity),
            protocol=protocol,
        )


def test_direct_pilot_analysis_cannot_bypass_grid_with_smoke_flag(tmp_path):
    protocol = load_runtime_protocol()
    identity = _fixture(tmp_path)[1]
    rows = _rows(protocol, identity)
    for row in rows:
        row["evidence_class"] = "pilot"
    with pytest.raises(ValueError, match="requires a frozen runlist report"):
        analyze(rows, protocol=protocol, allow_nonconfirmatory=True)


def test_candidate_smoke_remains_lightweight_without_frozen_runlist(tmp_path):
    protocol = load_runtime_protocol()
    identity = _fixture(tmp_path)[1]
    rows = _rows(protocol, identity)
    for row in rows:
        row["evidence_class"] = "candidate"
    summary = analyze(rows, protocol=protocol, allow_nonconfirmatory=True)
    assert summary["reportable"] is False


def test_path_traversal_and_symlink_escape_are_rejected(tmp_path):
    report, _ = _fixture(tmp_path)
    outside = tmp_path.parent / "outside.json"
    outside.write_text("{}\n", encoding="utf-8")
    runlist = tmp_path / "runlist.txt"
    runlist.write_text("../outside.json\n", encoding="utf-8")
    payload = json.loads(report.read_text(encoding="utf-8"))
    payload["runlists"][0]["runlist_sha256"] = hashlib.sha256(runlist.read_bytes()).hexdigest()
    report.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="escapes"):
        load_frozen_runlist_report(report)

    link = tmp_path / "linked.txt"
    link.symlink_to(tmp_path / "runlist.txt")
    runlist.write_text("manifests/episode-a.json\n", encoding="utf-8")
    payload["runlists"][0]["runlist"] = "linked.txt"
    payload["runlists"][0]["runlist_sha256"] = hashlib.sha256(runlist.read_bytes()).hexdigest()
    report.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="symlink"):
        load_frozen_runlist_report(report)


def test_extra_manifest_or_semantic_identity_is_rejected(tmp_path):
    protocol = load_runtime_protocol()
    report, identity = _fixture(tmp_path)
    frozen = load_frozen_runlist_report(report)
    rows = _rows(protocol, identity)
    rows.append({**rows[0], "manifest_checksum": "f" * 64})

    with pytest.raises(ValueError, match="outside frozen runlist"):
        validate_complete_grid(
            rows,
            protocol,
            frozen,
            gamma=protocol.primary_gamma,
            evidence_class="confirmatory",
        )

    wrong = {**rows[0], "repository": "repo-other"}
    with pytest.raises(ValueError, match="repository"):
        validate_complete_grid(
            rows[:-1] + [wrong],
            protocol,
            frozen,
            gamma=protocol.primary_gamma,
            evidence_class="confirmatory",
        )


def test_production_rows_must_carry_method_registry_checksum():
    protocol = load_runtime_protocol()
    parameters = load_parameters(gamma=protocol.primary_gamma)
    rows = []
    for method in protocol.primary_methods + protocol.ablation_methods:
        rows.append(
            {
                "manifest_checksum": "a" * 64,
                "repository": "repo-a",
                "method": method,
                "gamma": str(protocol.primary_gamma),
                "seed_slot": "0",
                "repetition_index": "0",
                "runtime_protocol_version": protocol.protocol_version,
                "protocol_checksum": protocol.checksum,
                "parameters_checksum": parameters.checksum,
                "parameters_file_checksum": parameters.file_checksum,
                "method_registry_checksum": "",
                "evidence_class": "confirmatory",
            }
        )
    with pytest.raises(ValueError, match="mismatched method registries"):
        validate_analysis_inputs(rows, protocol)
