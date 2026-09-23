"""Canonical active-v5 manifest-index and source-eligibility validation.

The active contract has one JSONL index format.  This module intentionally
does not interpret historical index formats: an active source must provide the
fields required by this contract, including authoritative partition and
evidence metadata.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .release_contract import EVIDENCE_CLASSES, PARTITIONS, normalize_contract_path


ACTIVE_MANIFEST_INDEX_SCHEMA = "pact.active-v5-manifest-index/v1"
ACTIVE_SOURCE_SCHEMA = "pact.active-v5-source/v1"
ACTIVE_SOURCE_LIFECYCLES = ("development_rehearsal", "frozen_pilot", "confirmatory")


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _sha256(value: Any, field: str) -> str:
    value = _text(value, field).lower()
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _partition_evidence(partition: Any, evidence_class: Any) -> tuple[str, str]:
    partition = _text(partition, "partition")
    evidence_class = _text(evidence_class, "evidence_class")
    if partition not in PARTITIONS:
        raise ValueError("authoritative partition is not active-v5 eligible")
    if evidence_class not in EVIDENCE_CLASSES:
        raise ValueError("authoritative evidence_class is not active-v5 eligible")
    if partition != evidence_class:
        raise ValueError("authoritative partition/evidence_class disagree")
    return partition, evidence_class


@dataclass(frozen=True, slots=True)
class ManifestIndexRecord:
    manifest_id: str
    path: str
    sha256: str
    partition: str
    evidence_class: str


@dataclass(frozen=True, slots=True)
class ActiveManifestIndex:
    path: str
    sha256: str
    records: tuple[ManifestIndexRecord, ...]


@dataclass(frozen=True, slots=True)
class ManifestIndexBinding:
    records: tuple[ManifestIndexRecord, ...]
    partition: str
    evidence_class: str


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _record(raw: Mapping[str, Any], line_number: int) -> ManifestIndexRecord:
    if not isinstance(raw, Mapping):
        raise ValueError(f"manifest index line {line_number} must be an object")
    manifest_id = _text(raw.get("manifest_id"), f"manifest index line {line_number}.manifest_id")
    path = normalize_contract_path(
        raw.get("path"), f"manifest index line {line_number}.path"
    )
    checksum = _sha256(raw.get("sha256"), f"manifest index line {line_number}.sha256")
    partition, evidence_class = _partition_evidence(
        raw.get("partition"), raw.get("evidence_class")
    )
    return ManifestIndexRecord(manifest_id, path, checksum, partition, evidence_class)


def load_active_manifest_index(path: str | Path) -> ActiveManifestIndex:
    """Read and validate the one active-v5 JSONL index format."""

    source = Path(path).resolve()
    if not source.is_file():
        raise ValueError(f"active manifest index does not exist: {source}")
    records: list[ManifestIndexRecord] = []
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read active manifest index {source}") from error
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"manifest index line {line_number} is not JSON") from error
        records.append(_record(value, line_number))
    if not records:
        raise ValueError("active manifest index must contain at least one record")
    ids = [item.manifest_id for item in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate manifest_id in active manifest index")
    paths = [item.path for item in records]
    if len(paths) != len(set(paths)):
        raise ValueError("duplicate manifest path in active manifest index")
    return ActiveManifestIndex(
        path=source.as_posix(),
        sha256=_file_sha256(source),
        records=tuple(sorted(records, key=lambda item: item.manifest_id)),
    )


def validate_selected_manifest_records(
    index: ActiveManifestIndex,
    selected: Sequence[Mapping[str, Any]],
    *,
    partition: str,
    evidence_class: str,
) -> ManifestIndexBinding:
    """Validate selected bytes against authoritative index records.

    ``partition`` and ``evidence_class`` are assertions only.  The returned
    binding contains the values from the index, never caller values.
    """

    requested_partition, requested_evidence = _partition_evidence(
        partition, evidence_class
    )
    authoritative = {item.manifest_id: item for item in index.records}
    selected_ids: list[str] = []
    validated: list[ManifestIndexRecord] = []
    for item in selected:
        if not isinstance(item, Mapping):
            raise ValueError("selected manifest record must be an object")
        manifest_id = _text(item.get("manifest_id"), "selected manifest_id")
        if manifest_id in selected_ids:
            raise ValueError("duplicate selected manifest_id")
        selected_ids.append(manifest_id)
        expected = authoritative.get(manifest_id)
        if expected is None:
            raise ValueError(f"selected manifest {manifest_id!r} not found in authoritative index")
        selected_path = normalize_contract_path(item.get("path"), "selected manifest path")
        selected_checksum = _sha256(item.get("sha256"), "selected manifest checksum")
        if selected_path != expected.path:
            raise ValueError(f"selected manifest {manifest_id!r} path mismatch")
        if selected_checksum != expected.sha256:
            raise ValueError(f"selected manifest {manifest_id!r} checksum mismatch")
        if expected.partition != requested_partition:
            raise ValueError("caller partition conflicts with authoritative index")
        if expected.evidence_class != requested_evidence:
            raise ValueError("caller evidence_class conflicts with authoritative index")
        validated.append(expected)
    if not validated:
        raise ValueError("selected manifest set must not be empty")
    partitions = {item.partition for item in validated}
    evidences = {item.evidence_class for item in validated}
    if len(partitions) != 1 or len(evidences) != 1 or partitions != evidences:
        raise ValueError("selected manifests have conflicting authoritative metadata")
    return ManifestIndexBinding(
        records=tuple(sorted(validated, key=lambda item: item.manifest_id)),
        partition=next(iter(partitions)),
        evidence_class=next(iter(evidences)),
    )


def validate_active_v5_source_metadata(
    metadata: Mapping[str, Any],
    *,
    protocol_version: str,
    protocol_checksum: str,
    partition: str,
    evidence_class: str,
) -> dict[str, Any]:
    """Apply positive source eligibility independent of pathname spelling."""

    if not isinstance(metadata, Mapping):
        raise ValueError("active-v5 source metadata must be an object")
    result = dict(metadata)
    if result.get("schema") != ACTIVE_SOURCE_SCHEMA:
        raise ValueError("source metadata schema is not active-v5 eligible")
    if result.get("manifest_index_schema") != ACTIVE_MANIFEST_INDEX_SCHEMA:
        raise ValueError("source manifest-index schema is not active-v5 eligible")
    if result.get("protocol_version") != protocol_version:
        raise ValueError("source protocol version is not active-v5 eligible")
    if result.get("protocol_checksum") != protocol_checksum:
        raise ValueError("source protocol checksum is not active-v5 eligible")
    actual_partition, actual_evidence = _partition_evidence(
        result.get("partition"), result.get("evidence_class")
    )
    requested_partition, requested_evidence = _partition_evidence(
        partition, evidence_class
    )
    if (actual_partition, actual_evidence) != (requested_partition, requested_evidence):
        raise ValueError("source partition/evidence does not match authoritative selection")
    lifecycle = _text(result.get("lifecycle"), "source lifecycle")
    if lifecycle not in ACTIVE_SOURCE_LIFECYCLES:
        raise ValueError("source lifecycle is not active-v5 eligible")
    if result.get("eligibility") != "active_v5":
        raise ValueError("source is not explicitly eligible for active-v5")
    freeze_status = result.get("freeze_status")
    if freeze_status is not None and freeze_status not in {"REHEARSAL", "FROZEN"}:
        raise ValueError("source freeze status is not active-v5 eligible")
    return result
