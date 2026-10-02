from __future__ import annotations

import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest


def _module(monkeypatch):
    directory = Path(__file__).parents[3] / "reproduce"
    monkeypatch.syspath_prepend(str(directory))
    spec = importlib.util.spec_from_file_location("export_proposed_archive", directory / "export_proposed_archive.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _package(path):
    path.mkdir()
    data = b'{"status":"PROPOSED"}\n'
    (path / "PACKAGE_LOCK.proposed.json").write_bytes(data)
    manifest = json.dumps({"schema": "pact.replication-artifact-manifest/v1", "files": [{"path": "PACKAGE_LOCK.proposed.json", "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}]}).encode()
    (path / "ARTIFACT_MANIFEST.proposed.json").write_bytes(manifest)
    (path / "SHA256SUMS.proposed.txt").write_text(
        f"{hashlib.sha256(data).hexdigest()}  PACKAGE_LOCK.proposed.json\n"
        f"{hashlib.sha256(manifest).hexdigest()}  ARTIFACT_MANIFEST.proposed.json\n")


def test_stream_export_checks_payload_and_keeps_proposal(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "proposal")
    result = module.export(tmp_path / "proposal", tmp_path / "proposal.zip")
    assert result["status"] == "PROPOSED_NOT_RC1"
    with zipfile.ZipFile(tmp_path / "proposal.zip") as archive:
        assert archive.testzip() is None
        assert archive.read("proposal/PACKAGE_LOCK.proposed.json") == b'{"status":"PROPOSED"}\n'
    assert result["sha256"] == hashlib.sha256((tmp_path / "proposal.zip").read_bytes()).hexdigest()
    assert (tmp_path / "proposal.zip.sha256").read_text().startswith(result["sha256"])


def test_archive_inside_package_is_rejected(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    with pytest.raises(ValueError, match="outside"):
        module.export(tmp_path, tmp_path / "output.zip")


def test_tampered_payload_cannot_be_exported_as_valid(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "proposal")
    (tmp_path / "proposal/PACKAGE_LOCK.proposed.json").write_text('{"status":"PROPOSED","extra":1}\n')
    with pytest.raises(ValueError, match="payload changed"):
        module.export(tmp_path / "proposal", tmp_path / "proposal.zip")
    assert not (tmp_path / "proposal.zip.sha256").exists()


def test_unmanifested_file_is_not_exported(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    _package(tmp_path / "proposal")
    (tmp_path / "proposal/extra.txt").write_text("extra")
    with pytest.raises(ValueError, match="unmanifested"):
        module.export(tmp_path / "proposal", tmp_path / "proposal.zip")
    assert not (tmp_path / "proposal.zip").exists()
