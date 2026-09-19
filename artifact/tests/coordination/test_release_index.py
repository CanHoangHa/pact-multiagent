from __future__ import annotations

import hashlib
import json

import pytest

from pact_artifact.coordination.release_index import (
    ACTIVE_MANIFEST_INDEX_SCHEMA,
    ACTIVE_SOURCE_SCHEMA,
    load_active_manifest_index,
    validate_active_v5_source_metadata,
    validate_selected_manifest_records,
)


def _metadata(*, partition: str = "pilot", evidence_class: str = "pilot") -> dict[str, str]:
    return {
        "schema": ACTIVE_SOURCE_SCHEMA,
        "manifest_index_schema": ACTIVE_MANIFEST_INDEX_SCHEMA,
        "protocol_version": "runtime-confirmatory-v5",
        "protocol_checksum": "p" * 64,
        "partition": partition,
        "evidence_class": evidence_class,
        "lifecycle": "development_rehearsal",
        "eligibility": "active_v5",
    }


def _write_index(tmp_path, rows):
    path = tmp_path / "manifest_index.jsonl"
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return path


def _row(manifest_id="episode-1", *, partition="pilot", evidence_class="pilot"):
    raw = json.dumps({"episode_id": manifest_id}, sort_keys=True).encode()
    return {
        "manifest_id": manifest_id,
        "path": f"manifests/{manifest_id}.json",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "partition": partition,
        "evidence_class": evidence_class,
    }


def _selected(row):
    return [{"manifest_id": row["manifest_id"], "path": row["path"], "sha256": row["sha256"]}]


def test_authoritative_index_selection_derives_metadata(tmp_path):
    row = _row()
    index = load_active_manifest_index(_write_index(tmp_path, [row]))
    binding = validate_selected_manifest_records(
        index, _selected(row), partition="pilot", evidence_class="pilot"
    )
    assert binding.partition == "pilot"
    assert binding.evidence_class == "pilot"
    assert binding.records[0].manifest_id == "episode-1"


@pytest.mark.parametrize(
    "mutator,match",
    [
        (lambda selected: selected.__setitem__(0, {**selected[0], "manifest_id": "absent"}), "not found"),
        (lambda selected: selected.__setitem__(0, {**selected[0], "sha256": "0" * 64}), "checksum"),
    ],
)
def test_selected_manifest_membership_and_checksum_fail_closed(tmp_path, mutator, match):
    row = _row()
    index = load_active_manifest_index(_write_index(tmp_path, [row]))
    selected = _selected(row)
    mutator(selected)
    with pytest.raises(ValueError, match=match):
        validate_selected_manifest_records(index, selected, partition="pilot", evidence_class="pilot")


def test_duplicate_manifest_id_in_index_fails_closed(tmp_path):
    row = _row()
    with pytest.raises(ValueError, match="duplicate"):
        load_active_manifest_index(_write_index(tmp_path, [row, row]))


@pytest.mark.parametrize("field", ["partition", "evidence_class"])
def test_missing_authoritative_metadata_fails_closed(tmp_path, field):
    row = _row()
    row.pop(field)
    with pytest.raises(ValueError, match=field):
        load_active_manifest_index(_write_index(tmp_path, [row]))


@pytest.mark.parametrize(
    "partition,evidence_class,requested_partition,requested_evidence",
    [
        ("pilot", "pilot", "confirmatory", "pilot"),
        ("pilot", "pilot", "pilot", "confirmatory"),
    ],
)
def test_caller_metadata_is_only_an_assertion(
    tmp_path, partition, evidence_class, requested_partition, requested_evidence
):
    row = _row(partition=partition, evidence_class=evidence_class)
    index = load_active_manifest_index(_write_index(tmp_path, [row]))
    with pytest.raises(ValueError, match="authoritative"):
        validate_selected_manifest_records(
            index,
            _selected(row),
            partition=requested_partition,
            evidence_class=requested_evidence,
        )


@pytest.mark.parametrize(
    "partition,evidence_class",
    [("pilot", "pilot"), ("confirmatory", "confirmatory")],
)
def test_valid_partitions_and_evidence_classes_are_independent(
    tmp_path, partition, evidence_class
):
    row = _row(partition=partition, evidence_class=evidence_class)
    index = load_active_manifest_index(_write_index(tmp_path, [row]))
    binding = validate_selected_manifest_records(
        index,
        _selected(row),
        partition=partition,
        evidence_class=evidence_class,
    )
    assert (binding.partition, binding.evidence_class) == (partition, evidence_class)


@pytest.mark.parametrize(
    "metadata,match",
    [
        ({"schema": "pact.pilot-data-compile/v1", "protocol_version": "runtime-confirmatory-v4"}, "schema"),
        ({"schema": ACTIVE_SOURCE_SCHEMA, "manifest_index_schema": ACTIVE_MANIFEST_INDEX_SCHEMA,
          "protocol_version": "runtime-confirmatory-v5", "protocol_checksum": "p" * 64,
          "partition": "pilot", "evidence_class": "pilot", "lifecycle": "development_rehearsal",
          "eligibility": "active_v5", "freeze_status": "UNFROZEN"}, "freeze"),
    ],
)
def test_historical_or_unfrozen_source_metadata_is_ineligible(metadata, match):
    with pytest.raises(ValueError, match=match):
        validate_active_v5_source_metadata(
            metadata,
            protocol_version="runtime-confirmatory-v5",
            protocol_checksum="p" * 64,
            partition="pilot",
            evidence_class="pilot",
        )


def test_valid_source_eligibility_ignores_path_spelling():
    metadata = _metadata()
    assert validate_active_v5_source_metadata(
        metadata,
        protocol_version="runtime-confirmatory-v5",
        protocol_checksum="p" * 64,
        partition="pilot",
        evidence_class="pilot",
    )["eligibility"] == "active_v5"
