import json

import pytest

from pact_artifact.data.benchmark.concurrent_swe.artifact_labels import (
    ArtifactLabels,
    audit_label_inventory,
    canonical_labels,
    validate_labels,
)


def test_official_frozen_graph_can_be_unexecuted():
    labels = ArtifactLabels(
        artifact_role="interaction_graph_release",
        evidence_class="official",
        validation_status="PASS",
        freeze_status="FROZEN",
        execution_status="NOT_RUN",
        supersedes=None,
    )

    assert validate_labels(labels) is None


def test_frozen_confirmatory_input_can_remain_not_run():
    labels = ArtifactLabels(
        artifact_role="episode_manifest_release",
        evidence_class="confirmatory",
        validation_status="PASS",
        freeze_status="FROZEN",
        execution_status="NOT_RUN",
        supersedes=None,
    )

    assert validate_labels(labels) is None


def test_confirmatory_release_must_be_frozen():
    labels = ArtifactLabels(
        artifact_role="episode_manifest_release",
        evidence_class="confirmatory",
        validation_status="PASS",
        freeze_status="UNFROZEN",
        execution_status="NOT_RUN",
        supersedes=None,
    )

    with pytest.raises(ValueError, match="confirmatory.*FROZEN"):
        validate_labels(labels)


def test_legacy_candidate_freeze_label_is_normalized():
    labels = canonical_labels(
        {
            "artifact_role": "interaction_graph_release",
            "evidence_class": "candidate",
            "status": "PASS",
            "freeze_status": "FROZEN_CANDIDATE",
            "execution_status": "NOT_RUN",
        }
    )

    assert labels.validation_status == "PASS"
    assert labels.freeze_status == "FROZEN"
    assert labels.evidence_class == "candidate"


def test_episode_manifest_notes_receive_canonical_labels():
    labels = canonical_labels({
        "episode_id": "episode-1",
        "candidate_generation": {"generator": "fixture"},
        "notes": {"evidence_class": "candidate"},
    })

    assert labels.artifact_role == "episode_manifest"
    assert labels.evidence_class == "candidate"
    assert labels.validation_status == "PASS"
    assert labels.freeze_status == "UNFROZEN"


def test_label_inventory_reports_invalid_json_labels(tmp_path):
    (tmp_path / "good.json").write_text(
        json.dumps(
            {
                "artifact_role": "closure_audit",
                "evidence_class": "audit_only",
                "validation_status": "PASS",
                "freeze_status": "NOT_APPLICABLE",
                "execution_status": "NOT_RUN",
                "supersedes": None,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "bad.json").write_text(
        json.dumps(
            {
                "artifact_role": "episode_manifest_release",
                "evidence_class": "confirmatory",
                "validation_status": "PASS",
                "freeze_status": "UNFROZEN",
                "execution_status": "NOT_RUN",
            }
        ),
        encoding="utf-8",
    )

    report = audit_label_inventory(tmp_path)

    assert report["files_scanned"] == 2
    assert report["status"] == "FAIL"
    assert report["invalid_files"] == ["bad.json"]
