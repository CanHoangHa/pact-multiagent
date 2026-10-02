from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def _identity(method: str) -> dict[str, object]:
    return {
        "cell_plan_checksum": "1" * 64,
        "cell_plan_family": "test_family",
        "execution_image": "sha256:" + "2" * 64,
        "execution_revision": "3" * 40,
        "inference_class": "exploratory_sensitivity",
        "manifest_list_checksum": "4" * 64,
        "parameters_checksum": "5" * 64,
        "protocol_checksum": "6" * 64,
        "release_checksum": "7" * 64,
        "release_id": "test-release-shard-01",
        "repo_tree_checksum": "8" * 64,
        "episode_id": "ep-a",
        "method": method,
        "event_type": "episode_started",
    }


def test_closure_intake_verifies_all_raw_event_headers(tmp_path: Path) -> None:
    lock = tmp_path / "PACKAGE_LOCK.proposed.json"
    _write_json(
        lock,
        {
            "families": [
                {
                    "family_id": "established-baseline-r1",
                    "release_directory": "test_release",
                    "cell_plan_family": "test_family",
                    "cells_per_shard": 6,
                    "manifests_per_shard": 1,
                    "methods": ["pact", "alns", "dgls"],
                    "execution_revision": "3" * 40,
                    "inference_class": "exploratory_sensitivity",
                    "parameters_checksum": "5" * 64,
                    "protocol_checksum": "6" * 64,
                    "repo_tree_sha256": "8" * 64,
                    "image": {"release_execution_image": "sha256:" + "2" * 64},
                    "shard_contracts": {
                        "01": {
                            "cell_plan_checksum": "1" * 64,
                            "manifest_list_checksum": "4" * 64,
                            "release_checksum": "7" * 64,
                            "release_id": "test-release-shard-01",
                        }
                    },
                }
            ]
        },
    )
    release = tmp_path / "release.zip"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr("artifact/data/test_release/runlists/shard-01.txt", "ep-a.json\n")

    closure = tmp_path / "closure.zip"
    with zipfile.ZipFile(closure, "w") as archive:
        for method in ("pact", "alns", "dgls"):
            for repetition in (0, 1):
                archive.writestr(
                    f"ep-a/{method}/gamma-1/slot-0/rep-{repetition}/events.jsonl",
                    json.dumps(_identity(method)) + "\n",
                )
    output = tmp_path / "intake"
    script = Path(__file__).parents[3] / "reproduce" / "intake_closure_archive.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--archive",
            str(closure),
            "--output-root",
            str(output),
            "--package-lock",
            str(lock),
            "--release-package",
            str(release),
            "--family-id",
            "established-baseline-r1",
            "--shard",
            "01",
            "--scan-event-identities",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads((output / "RECEIPT.json").read_text(encoding="utf-8"))
    inspection = json.loads(
        (output / "inspection" / "INSPECTION.json").read_text(encoding="utf-8")
    )
    assert receipt["raw_status"] == "RAW_COMPLETE"
    assert receipt["verification"] == "verified"
    assert receipt["transport_checksum_verified"] is False
    assert inspection["identity"]["event_headers_scanned"] == 6
    assert inspection["counts"]["methods"] == {"pact": 2, "alns": 2, "dgls": 2}


def test_closure_intake_accepts_matching_completion_metadata(tmp_path: Path) -> None:
    lock = tmp_path / "PACKAGE_LOCK.proposed.json"
    family = {
        "family_id": "established-baseline-r1",
        "release_directory": "test_release",
        "cell_plan_family": "test_family",
        "cells_per_shard": 6,
        "manifests_per_shard": 1,
        "methods": ["pact", "alns", "dgls"],
        "execution_revision": "3" * 40,
        "inference_class": "exploratory_sensitivity",
        "parameters_checksum": "5" * 64,
        "protocol_checksum": "6" * 64,
        "repo_tree_sha256": "8" * 64,
        "image": {"release_execution_image": "sha256:" + "2" * 64},
        "shard_contracts": {
            "01": {
                "cell_plan_checksum": "1" * 64,
                "manifest_list_checksum": "4" * 64,
                "release_checksum": "7" * 64,
                "release_id": "test-release-shard-01",
            }
        },
    }
    _write_json(lock, {"families": [family]})
    release = tmp_path / "release.zip"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr("test_release/runlists/shard-01.txt", "ep-a.json\n")
    closure = tmp_path / "closure.zip"
    metadata = {
        "status": "completed",
        "completed_cells": 6,
        "expected_cells": 6,
        "protocol_checksum": "6" * 64,
        "release": {
            "cell_plan_family": "test_family",
            "inference_class": "exploratory_sensitivity",
            "release_checksum": "7" * 64,
            "release_id": "test-release-shard-01",
        },
        "run_identity": {
            "execution_image": "sha256:" + "2" * 64,
            "source_revision": "3" * 40,
            "repo_tree_sha256": "8" * 64,
        },
    }
    with zipfile.ZipFile(closure, "w") as archive:
        for method in ("pact", "alns", "dgls"):
            for repetition in (0, 1):
                archive.writestr(
                    f"ep-a/{method}/gamma-1/slot-0/rep-{repetition}/events.jsonl",
                    json.dumps(_identity(method)) + "\n",
                )
        archive.writestr("extension-metadata.json", json.dumps(metadata))
        archive.writestr("extension-cells.journal.jsonl", "{}\n" * 6)
    output = tmp_path / "intake"
    script = Path(__file__).parents[3] / "reproduce" / "intake_closure_archive.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--archive",
            str(closure),
            "--output-root",
            str(output),
            "--package-lock",
            str(lock),
            "--release-package",
            str(release),
            "--family-id",
            "established-baseline-r1",
            "--shard",
            "01",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads((output / "RECEIPT.json").read_text(encoding="utf-8"))
    assert receipt["verification"] == "verified"
    assert receipt["closure_status"] == "COMPLETE"


def test_apply_closure_receipt_creates_new_proposal_view(tmp_path: Path) -> None:
    proposal = tmp_path / "proposal"
    proposal.mkdir()
    _write_json(proposal / "PACKAGE_LOCK.proposed.json", {"families": []})
    _write_json(
        proposal / "RAW_AVAILABILITY.proposed.json",
        {
            "schema": "pact.replication-raw-availability/v1",
            "status": "PROPOSED",
            "records": [
                {
                    "family_id": "established-baseline-r1",
                    "shard": "01",
                    "status": "UNINSPECTED_ARCHIVE",
                    "verification": "reported",
                }
            ],
        },
    )
    receipt_root = tmp_path / "receipt"
    (receipt_root / "original").mkdir(parents=True)
    (receipt_root / "inspection").mkdir()
    archive = receipt_root / "original" / "closure.zip"
    archive.write_bytes(b"closure")
    archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    _write_json(
        receipt_root / "RECEIPT.json",
        {
            "schema": "pact.replication-intake-receipt/v1",
            "family_id": "established-baseline-r1",
            "shard": "01",
            "archive_path": "original/closure.zip",
            "receipt_sha256": archive_sha,
            "receipt_size_bytes": archive.stat().st_size,
            "raw_status": "RAW_COMPLETE",
            "verification": "verified",
            "closure_status": "RAW_ONLY",
            "transport_checksum_verified": False,
        },
    )
    _write_json(
        receipt_root / "inspection" / "INSPECTION.json",
        {
            "raw_status": "RAW_COMPLETE",
            "counts": {"journal_records": 2},
        },
    )
    output = tmp_path / "derived"
    script = Path(__file__).parents[3] / "reproduce" / "apply_closure_receipts.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--proposal-root",
            str(proposal),
            "--output-root",
            str(output),
            "--receipt-root",
            str(receipt_root),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    raw = json.loads(
        (output / "RAW_AVAILABILITY.proposed.json").read_text(encoding="utf-8")
    )
    assert raw["records"][0]["status"] == "RAW_COMPLETE"
    assert raw["records"][0]["verification"] == "verified"
    assert raw["records"][0]["transport_checksum_verified"] is False
    assert raw["records"][0]["journal_available"] is True


def test_results_closure_verifies_deletion_seal_and_rows(tmp_path: Path) -> None:
    lock = tmp_path / "PACKAGE_LOCK.proposed.json"
    identity = {
        "cell_plan_checksum": "1" * 64,
        "cell_plan_family": "primary_gamma",
        "execution_image": "sha256:" + "2" * 64,
        "execution_revision": "3" * 40,
        "manifest_list_checksum": "4" * 64,
        "parameters_checksum": "5" * 64,
        "protocol_checksum": "6" * 64,
        "repo_tree_checksum": "8" * 64,
        "evidence_class": "confirmatory",
    }
    _write_json(
        lock,
        {
            "families": [
                {
                    "family_id": "primary-r2",
                    "release_directory": "test_release",
                    "cell_plan_family": "primary_gamma",
                    "cells_per_shard": 2,
                    "manifests_per_shard": 1,
                    "methods": ["a", "b"],
                    "execution_revision": "3" * 40,
                    "evidence_class": "confirmatory",
                    "parameters_checksum": "5" * 64,
                    "protocol_checksum": "6" * 64,
                    "repo_tree_sha256": "8" * 64,
                    "image": {"release_execution_image": "sha256:" + "2" * 64},
                    "shard_contracts": {
                        "03": {
                            "cell_plan_checksum": "1" * 64,
                            "manifest_list_checksum": "4" * 64,
                        }
                    },
                }
            ]
        },
    )
    release = tmp_path / "release.zip"
    with zipfile.ZipFile(release, "w") as archive:
        archive.writestr("test_release/runlists/shard-03.txt", "ep-a.json\n")
    fields = [
        "episode_id",
        "method",
        "gamma",
        "seed_slot",
        "repetition_index",
        "status",
        *identity,
    ]
    csv_lines = [",".join(fields)]
    for method in ("a", "b"):
        row = {
            "episode_id": "ep-a",
            "method": method,
            "gamma": "1.0",
            "seed_slot": "0",
            "repetition_index": "0",
            "status": "completed",
            **identity,
        }
        csv_lines.append(",".join(str(row[field]) for field in fields))
    csv_bytes = ("\n".join(csv_lines) + "\n").encode()
    journal_bytes = b"{}\n{}\n"
    csv_sha = hashlib.sha256(csv_bytes).hexdigest()
    journal_sha = hashlib.sha256(journal_bytes).hexdigest()
    seal = (
        "CSV rows: 2\nJournal records: 2\n"
        f"CSV SHA256: {csv_sha}\nJournal SHA256: {journal_sha}\n"
    )
    closure = tmp_path / "closure.zip"
    with zipfile.ZipFile(closure, "w") as archive:
        archive.writestr("results.csv", csv_bytes)
        archive.writestr("results.csv.journal.jsonl", journal_bytes)
        archive.writestr("RAW_DELETION_SEAL.txt", seal)
    output = tmp_path / "intake"
    script = Path(__file__).parents[3] / "reproduce" / "intake_results_closure.py"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--archive",
            str(closure),
            "--output-root",
            str(output),
            "--package-lock",
            str(lock),
            "--release-package",
            str(release),
            "--family-id",
            "primary-r2",
            "--shard",
            "03",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads((output / "RECEIPT.json").read_text(encoding="utf-8"))
    assert receipt["raw_status"] == "JOURNAL_CSV_ONLY"
    assert receipt["verification"] == "verified"
    assert receipt["closure_status"] == "RESULTS_WITH_DELETION_SEAL"
