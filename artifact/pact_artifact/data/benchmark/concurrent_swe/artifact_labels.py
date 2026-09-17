"""Canonical, orthogonal labels for benchmark and audit artifacts."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping


EVIDENCE_CLASSES = frozenset(
    {"candidate", "official", "confirmatory", "audit_only", "builder_smoke"}
)
VALIDATION_STATUSES = frozenset({"PASS", "FAIL"})
FREEZE_STATUSES = frozenset({"UNFROZEN", "FROZEN", "NOT_APPLICABLE"})
EXECUTION_STATUSES = frozenset({"NOT_RUN", "RUNNING", "COMPLETE", "FAILED"})


@dataclass(frozen=True)
class ArtifactLabels:
    artifact_role: str
    evidence_class: str
    validation_status: str
    freeze_status: str
    execution_status: str
    supersedes: str | None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def validate_labels(labels: ArtifactLabels) -> None:
    if not labels.artifact_role:
        raise ValueError("artifact_role must be non-empty")
    if labels.evidence_class not in EVIDENCE_CLASSES:
        raise ValueError(f"unknown evidence_class: {labels.evidence_class!r}")
    if labels.validation_status not in VALIDATION_STATUSES:
        raise ValueError(
            f"unknown validation_status: {labels.validation_status!r}"
        )
    if labels.freeze_status not in FREEZE_STATUSES:
        raise ValueError(f"unknown freeze_status: {labels.freeze_status!r}")
    if labels.execution_status not in EXECUTION_STATUSES:
        raise ValueError(
            f"unknown execution_status: {labels.execution_status!r}"
        )
    if labels.evidence_class == "confirmatory" and labels.freeze_status != "FROZEN":
        raise ValueError("confirmatory evidence requires freeze_status=FROZEN")
    if labels.evidence_class == "official" and labels.freeze_status != "FROZEN":
        raise ValueError("official evidence requires freeze_status=FROZEN")
    if labels.supersedes is not None and not labels.supersedes:
        raise ValueError("supersedes must be a non-empty identifier or null")


def _source_payload(payload: Mapping[str, object]) -> dict[str, object]:
    source: dict[str, object] = dict(payload)
    nested = payload.get("labels")
    if isinstance(nested, Mapping):
        source.update(nested)
    notes = payload.get("notes")
    if isinstance(notes, Mapping):
        source.update(notes)
    return source


def _freeze_status(value: object) -> str:
    if value in (None, "", "UNFROZEN"):
        return "UNFROZEN"
    if value == "FROZEN_CANDIDATE":
        return "FROZEN"
    return str(value)


def canonical_labels(payload: Mapping[str, object]) -> ArtifactLabels:
    """Map current and legacy report fields into the canonical label axes."""

    source = _source_payload(payload)
    schema = str(source.get("schema", ""))
    # Historical reports predate the orthogonal label contract.  These mappings are
    # deliberately read-only: the inventory records the canonical interpretation while
    # the original report bytes remain untouched.
    if "artifact_role" not in source:
        if "workload-input-closure-audit" in schema:
            source["artifact_role"] = "closure_audit"
            source["evidence_class"] = "audit_only"
            source["freeze_status"] = "NOT_APPLICABLE"
        elif "runlist" in schema:
            source["artifact_role"] = "runlist_partition"
            source["evidence_class"] = "audit_only"
            source["freeze_status"] = "NOT_APPLICABLE"
        elif "episode_id" in source and "candidate_generation" in source:
            # Episode manifests carry their evidence label under notes because the
            # manifest schema predates the report-label contract.  Recognize that
            # shape explicitly so a label inventory does not classify every frozen
            # manifest as an invalid report.
            source["artifact_role"] = "episode_manifest"
            source.setdefault("validation_status", "PASS")
            source.setdefault("freeze_status", "UNFROZEN")
    labels = ArtifactLabels(
        artifact_role=str(source.get("artifact_role", "unclassified")),
        evidence_class=str(source.get("evidence_class", "unlabelled")),
        validation_status=str(source.get("validation_status", source.get("status", ""))),
        freeze_status=_freeze_status(source.get("freeze_status")),
        execution_status=str(source.get("execution_status", "NOT_RUN")),
        supersedes=(
            None
            if source.get("supersedes") in (None, "")
            else str(source["supersedes"])
        ),
    )
    validate_labels(labels)
    return labels


def audit_label_inventory(root: Path) -> dict[str, Any]:
    """Audit JSON artifact reports without rewriting any source file."""

    root = Path(root).resolve()
    invalid: list[str] = []
    mappings: list[dict[str, Any]] = []
    scanned = 0
    for path in sorted(root.rglob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            invalid.append(path.relative_to(root).as_posix())
            scanned += 1
            continue
        if not isinstance(payload, Mapping):
            continue
        source = _source_payload(payload)
        if not any(
            key in source
            for key in (
                "artifact_role",
                "evidence_class",
                "status",
                "validation_status",
                "freeze_status",
                "execution_status",
                "notes",
            )
        ):
            continue
        scanned += 1
        try:
            labels = canonical_labels(payload)
        except ValueError:
            invalid.append(path.relative_to(root).as_posix())
            continue
        mappings.append(
            {
                "path": path.relative_to(root).as_posix(),
                "labels": labels.to_json(),
            }
        )
    labels = ArtifactLabels("artifact_label_inventory", "audit_only", "PASS" if not invalid else "FAIL",
                            "NOT_APPLICABLE", "NOT_RUN", None)
    validate_labels(labels)
    return {
        "schema": "pact.artifact-label-audit/v1",
        "status": "PASS" if not invalid else "FAIL",
        **labels.to_json(),
        "root": root.as_posix(),
        "files_scanned": scanned,
        "valid_files": len(mappings),
        "invalid_files": invalid,
        "mappings": mappings,
    }
