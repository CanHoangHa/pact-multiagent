from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest


def _module(monkeypatch):
    directory = Path(__file__).parents[3] / "reproduce"
    monkeypatch.syspath_prepend(str(directory))
    spec = importlib.util.spec_from_file_location("audit_proposed_readiness", directory / "audit_proposed_readiness.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "verify_package", lambda *a, **kw: module.PackageReport(phase="intake", package_root=str(a[0])))
    monkeypatch.setattr(module, "_scan_result_rows", lambda *a: None)
    monkeypatch.setattr(module, "_verify_deep_roles_and_images", lambda *a: None)
    return module


def _package(path):
    path.mkdir()
    data = b'{"status":"PROPOSED"}\n'
    (path / "PACKAGE_LOCK.proposed.json").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    manifest = json.dumps({"schema": "pact.replication-artifact-manifest/v1", "files": [{
        "path": "PACKAGE_LOCK.proposed.json", "sha256": sha, "size_bytes": len(data), "role": "package_lock_proposal"
    }]}).encode()
    (path / "ARTIFACT_MANIFEST.proposed.json").write_bytes(manifest)
    (path / "SHA256SUMS.proposed.txt").write_text(
        f"{sha}  PACKAGE_LOCK.proposed.json\n{hashlib.sha256(manifest).hexdigest()}  ARTIFACT_MANIFEST.proposed.json\n")


def test_missing_final_roles_are_not_treated_as_corrupt_rows(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "package")
    def deep(root, manifest, lock, report):
        report.errors.append("role smoke_contract occurs 0 times; expected 1")
    monkeypatch.setattr(module, "_verify_deep_roles_and_images", deep)
    result = module.audit(tmp_path / "package", tmp_path / "audit.json")
    assert result["status"] == "INCOMPLETE"
    assert result["exit_code"] == 3
    assert result["verification"]["errors"] == []
    assert result["package_status"] == "PROPOSED_NOT_RC1"


def test_row_image_errors_are_not_downgraded_to_missing(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "package")
    def deep(root, manifest, lock, report):
        report.errors.append("image config digest mismatch")
    monkeypatch.setattr(module, "_verify_deep_roles_and_images", deep)
    result = module.audit(tmp_path / "package", tmp_path / "audit.json")
    assert result["status"] == "INVALID"
    assert result["exit_code"] == 2


def test_payload_tampering_is_rejected(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "package")
    (tmp_path / "package/PACKAGE_LOCK.proposed.json").write_text('{"status":"LOCKED"}\n')
    result = module.audit(tmp_path / "package", tmp_path / "audit.json")
    assert result["status"] == "INVALID"
    assert any("payload SHA/size mismatch" in e for e in result["verification"]["errors"])


def test_report_inside_proposal_is_rejected(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    with pytest.raises(ValueError, match="outside proposed"):
        module.audit(tmp_path, tmp_path / "report.json")


def test_unmanifested_payload_is_rejected(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "package")
    (tmp_path / "package/extra.txt").write_text("extra")
    result = module.audit(tmp_path / "package", tmp_path / "audit.json")
    assert "unmanifested/missing staging files" in result["verification"]["errors"]
