from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest


def _script():
    path = Path(__file__).parents[3] / "reproduce" / "review_staging_archive.py"
    spec = importlib.util.spec_from_file_location("staging_archive_review", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _archive(path: Path, *, extra: bool = False, tamper: bool = False, unsafe: bool = False, historical: bool = False):
    relative = "../payload.txt" if unsafe else "payload.txt"
    files = {
        relative: b"frozen payload\n",
        "PACKAGE_LOCK.proposed.json": json.dumps({
            "status": "PROPOSED", "submission_source": {"tree_sha256": "TBD"}
        }).encode(),
    }
    if historical:
        files["reports/historical-v8/ARTIFACT_MANIFEST.proposed.json"] = b"{}"
    manifest = {
        "schema": "pact.replication-artifact-manifest/v1",
        "files": [{
            "path": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "role": "package_metadata",
        } for name, data in files.items()],
    }
    manifest_bytes = json.dumps(manifest).encode()
    sums = "".join(f"{item['sha256']}  {item['path']}\n" for item in manifest["files"])
    sums += f"{hashlib.sha256(manifest_bytes).hexdigest()}  ARTIFACT_MANIFEST.proposed.json\n"
    files["ARTIFACT_MANIFEST.proposed.json"] = manifest_bytes
    files["SHA256SUMS.proposed.txt"] = sums.encode()
    if tamper:
        files[relative] = b"changed payload\n"
    if extra:
        files["artifact/scripts/__pycache__/verifier.cpython-314.pyc"] = b"cache"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr("staging/" + name, data)


def test_hashes_payload_without_promoting_proposal(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path)
    before = path.read_bytes()
    report = _script().review_archive(path)
    assert report["errors"] == []
    assert report["checked_files"] == 2
    assert report["package_status"] == "PROPOSED_NOT_RC1"
    assert report["status"] == "INCOMPLETE"
    assert any("required role smoke_contract:" in item for item in report["missing"])
    assert any("required role full_rerun_contract:" in item for item in report["missing"])
    assert not any("workload_archive" in item or "established_extension_metadata" in item for item in report["missing"])
    assert path.read_bytes() == before


def test_rejects_unmanifested_python_cache(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path, extra=True)
    report = _script().review_archive(path)
    assert report["status"] == "INVALID"
    assert any("unmanifested ZIP payload" in item for item in report["errors"])


def test_rejects_changed_payload(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path, tamper=True)
    report = _script().review_archive(path)
    assert any("payload SHA-256 mismatch" in item for item in report["errors"])


def test_metadata_only_does_not_claim_byte_verification(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path)
    report = _script().review_archive(path, metadata_only=True)
    assert report["checked_files"] == report["checked_bytes"] == 0
    assert report["verification_scope"] == "metadata_only"


def test_rejects_path_traversal_without_extracting(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path, unsafe=True)
    with pytest.raises(ValueError, match="normalized relative"):
        _script().review_archive(path)
    assert not (tmp_path / "payload.txt").exists()


def test_report_cannot_overwrite_archive(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path)
    before = path.read_bytes()
    assert _script().main(["--archive", str(path), "--report", str(path)]) == 4
    assert path.read_bytes() == before


def test_historical_manifest_is_not_a_second_active_package(tmp_path):
    path = tmp_path / "proposal.zip"
    _archive(path, historical=True)
    report = _script().review_archive(path)
    assert report["errors"] == []
    assert report["checked_files"] == 3
    assert report["status"] == "INCOMPLETE"
