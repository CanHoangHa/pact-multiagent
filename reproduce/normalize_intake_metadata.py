#!/usr/bin/env python3
"""Receive the v0 metadata handoff immutably and emit a v1 intake proposal."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

EXPECTED_ENTRIES = {
    "INTAKE_README.md",
    "MISSING_INPUTS.json",
    "PACKAGE_LOCK.proposed.json",
    "RAW_AVAILABILITY.proposed.json",
    "RECEIPT_TEMPLATE.json",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _read_json(path: Path) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"expected JSON object: {path}")
    return payload


def _safe_entry(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        name != ""
        and "\\" not in name
        and not path.is_absolute()
        and all(part not in {"", ".", ".."} for part in path.parts)
    )


def _receive_archive(archive: Path, expected_sha256: str, output_root: Path) -> Path:
    if output_root.exists():
        raise ValueError(f"intake output already exists: {output_root}")
    actual_sha = _sha256(archive)
    if actual_sha != expected_sha256:
        raise ValueError(f"handoff SHA-256 mismatch: {actual_sha} != {expected_sha256}")
    with zipfile.ZipFile(archive) as source:
        names = [item.filename for item in source.infolist() if not item.is_dir()]
        if len(names) != len(set(names)) or set(names) != EXPECTED_ENTRIES:
            raise ValueError(f"handoff entries differ from contract: {sorted(names)}")
        if any(not _safe_entry(name) for name in names):
            raise ValueError("handoff contains an unsafe path")
        if sum(item.file_size for item in source.infolist()) > 1024 * 1024:
            raise ValueError("metadata handoff exceeds the 1 MiB extraction limit")

        original = output_root / "original"
        validation = output_root / "validation" / "v0"
        normalized = output_root / "normalized"
        original.mkdir(parents=True)
        validation.mkdir(parents=True)
        normalized.mkdir(parents=True)
        shutil.copyfile(archive, original / archive.name)
        for item in source.infolist():
            if not item.is_dir():
                target = validation / item.filename
                target.write_bytes(source.read(item))

    receipt = {
        "schema": "pact.replication-metadata-handoff-receipt/v1",
        "status": "RECEIVED_BYTES_VERIFIED",
        "received_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "original_filename": archive.name,
        "received_size_bytes": archive.stat().st_size,
        "received_sha256": actual_sha,
        "operator_transmitted_sha256": expected_sha256,
        "checksum_match": True,
        "entries": sorted(EXPECTED_ENTRIES),
        "normalization_rule": "Original archive is immutable; v1 proposal is a derived validation view.",
    }
    _write_json(output_root / "RECEIPT.json", receipt)
    (output_root / "RECEIPT.SHA256.txt").write_text(
        f"{actual_sha}  original/{archive.name}\n", encoding="utf-8", newline="\n"
    )
    return validation


def _normalize_lock(v0: Mapping[str, Any], archive_sha256: str) -> dict[str, Any]:
    shared = v0["shared_inputs"]
    protocol = v0["common_protocol"]
    submission = v0["submission"]
    families: list[dict[str, Any]] = []
    for family_id, raw_value in v0["families"].items():
        family = dict(raw_value)
        expected = family["expected"]
        metadata = family["metadata_contract"]
        image = family["image"]
        release_package = family["release_package"]
        methods = list(expected["methods"])
        cells_per_shard = expected.get(
            "cells_per_shard", expected.get("result_rows_per_shard")
        )
        total_cells = expected.get("total_cells", expected.get("total_result_rows"))
        release_checksums = release_package.get("release_checksums") or {}
        shard_contracts = {
            f"{shard:02d}": {
                "release_id": "TBD",
                "release_checksum": release_checksums.get(f"shard-{shard:02d}", "TBD"),
                "cell_plan_checksum": "TBD",
                "manifest_list_checksum": "TBD",
                "runlist_file_sha256": "TBD",
            }
            for shard in range(1, 5)
        }
        normalized: dict[str, Any] = {
            "family_id": family_id,
            "release_directory": family["release_directory"],
            "cell_plan_family": family["cell_plan_family"],
            "evidence_class": metadata["evidence_class"],
            "inference_class": metadata.get("inference_class") or "confirmatory",
            "shards": expected["shards"],
            "manifests_per_shard": expected["manifests_per_shard"],
            "cells_per_shard": cells_per_shard,
            "total_cells": total_cells,
            "methods": methods,
            "source_revision": family["execution_revision"],
            "execution_revision": family["execution_revision"],
            "protocol_checksum": protocol["protocol_semantic_checksum"],
            "manifest_index_sha256": shared["manifest_index_sha256"],
            "parameters_checksum": protocol["parameters_effective_checksum"],
            "repo_tree_sha256": family["repo_tree_sha256"],
            "shard_contracts": shard_contracts,
            "image": {
                "image_id": image.get("docker_config_digest") or "TBD",
                "image_config_digest": image.get("docker_config_digest") or "TBD",
                "image_manifest_digest": image.get("docker_manifest_digest") or "TBD",
                "release_execution_image": image.get("release_execution_image") or "TBD",
                "tar_sha256": image.get("tar_sha256") or "TBD",
                "tar_size_bytes": image.get("tar_size_bytes"),
            },
            "legacy_metadata": {
                "release_package": release_package,
                "selection_identity_sha256": family.get("selection_identity_sha256"),
                "selection_lock_sha256": family.get("selection_lock_sha256"),
            },
        }
        release_set_checksum = release_package.get("release_set_sha256")
        if family_id in {"log-linear-r2", "established-baseline-r1"}:
            normalized["release_set_checksum"] = release_set_checksum or "TBD"
        families.append(normalized)
    return {
        "schema": "pact.replication-package-lock/v1",
        "status": "PROPOSED",
        "proposal_version": "reproducibility-freeze-v1-normalized-from-v0",
        "comparison_policy_version": "pact.replication-comparison-policy/v1",
        "raw_missing_policy": {
            "analysis_reproduction_minimum": "JOURNAL_CSV_ONLY",
            "raw_replay_requires": "RAW_COMPLETE",
            "missing_raw_is_analysis_pass": True,
        },
        "submission_source": {
            "commit": submission["candidate_commit"],
            "tree_sha256": "TBD",
            "status": submission["candidate_status"],
            "planned_final_tag": submission["planned_final_tag"],
        },
        "families": families,
        "source_handoff": {
            "schema": v0["schema"],
            "archive_sha256": archive_sha256,
        },
        "supersession_policy": v0.get("supersession_policy"),
        "unresolved_blockers": v0.get("unresolved_blockers", []),
    }


def _normalize_raw(v0: Mapping[str, Any], archive_sha256: str) -> dict[str, Any]:
    records = []
    for item in v0["shards"]:
        records.append(
            {
                "family_id": item["family"],
                "shard": item["shard"],
                "status": item["status"],
                "verification": "reported",
                "reported_status": item.get("reported_status"),
                "raw_available": item.get("raw_available"),
                "released_rows_available": item.get("released_rows_available"),
                "journal_available": item.get("journal_available"),
                "closure_available": item.get("closure_available"),
                "deletion_seal_available": item.get("deletion_seal_available"),
                "rerun_required_for_raw_replay": item.get("rerun_required_for_raw_replay"),
            }
        )
    return {
        "schema": "pact.replication-raw-availability/v1",
        "status": "PROPOSED_PENDING_IMMUTABLE_INTAKE",
        "records": records,
        "source_handoff": {
            "schema": v0["schema"],
            "archive_sha256": archive_sha256,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--output-root", required=True, type=Path)
    args = parser.parse_args()
    archive = args.archive.resolve()
    output_root = args.output_root.resolve()
    validation = _receive_archive(archive, args.expected_sha256, output_root)
    lock_v0 = _read_json(validation / "PACKAGE_LOCK.proposed.json")
    raw_v0 = _read_json(validation / "RAW_AVAILABILITY.proposed.json")
    normalized = output_root / "normalized"
    _write_json(
        normalized / "PACKAGE_LOCK.proposed.json",
        _normalize_lock(lock_v0, args.expected_sha256),
    )
    _write_json(
        normalized / "RAW_AVAILABILITY.proposed.json",
        _normalize_raw(raw_v0, args.expected_sha256),
    )
    print(json.dumps({"status": "PASS", "output_root": str(output_root)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
