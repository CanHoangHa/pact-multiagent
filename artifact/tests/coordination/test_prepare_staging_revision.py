from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest


def _module(monkeypatch):
    root = Path(__file__).parents[3] / "reproduce"
    monkeypatch.syspath_prepend(str(root))
    spec = importlib.util.spec_from_file_location("prepare_staging_revision", root / "prepare_staging_revision.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _zip(path, *, tamper=False, extra=None):
    release_buffer = io.BytesIO()
    contracts = {}
    with zipfile.ZipFile(release_buffer, "w") as release:
        release.writestr("dataset/release_set.json", b"{}")
        for shard in ("01", "02", "03", "04"):
            checksum = hashlib.sha256(shard.encode()).hexdigest()
            runlist = f"episode-{shard}\n".encode()
            contracts[shard] = {"cell_plan_checksum": checksum,
                                "runlist_file_sha256": hashlib.sha256(runlist).hexdigest()}
            release.writestr(f"dataset/locks/shard-{shard}/cell_plan_lock.json", json.dumps({"cell_plan_checksum": checksum}))
            release.writestr(f"dataset/releases/shard-{shard}/release.json", b"{}")
            release.writestr(f"dataset/runlists/shard-{shard}.txt", runlist)
    release_data = release_buffer.getvalue()
    lock = {"submission_source": {"commit": "a" * 40, "tree_sha256": "TBD"}, "status": "PROPOSED",
            "families": [{"family_id": "log-linear-r2", "release_directory": "dataset",
                          "legacy_metadata": {"release_package": {"sha256": hashlib.sha256(release_data).hexdigest()}},
                          "release_set_checksum": hashlib.sha256(b"{}").hexdigest(), "shard_contracts": contracts}]}
    payloads = {"PACKAGE_LOCK.proposed.json": json.dumps(lock).encode(),
                "families/log-linear-r2/inputs/release.zip": release_data,
                "families/log-linear-r2/closures/immutable.zip": b"operator bytes",
                "artifact/__pycache__/cache.pyc": b"old cache"}
    entries = []
    for name, data in payloads.items():
        entries.append({"path": name, "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data),
                        "role": "operator_closure_archive" if "/closures/" in name else "package_metadata"})
    manifest = json.dumps({"schema": "pact.replication-artifact-manifest/v1", "files": entries}).encode()
    sums = "".join(f"{item['sha256']}  {item['path']}\n" for item in entries)
    sums += f"{hashlib.sha256(manifest).hexdigest()}  ARTIFACT_MANIFEST.proposed.json\n"
    payloads.update({"ARTIFACT_MANIFEST.proposed.json": manifest, "SHA256SUMS.proposed.txt": sums.encode()})
    if tamper:
        payloads["families/log-linear-r2/closures/immutable.zip"] = b"x" * len(b"operator bytes")
    if extra:
        payloads[extra] = b"extra"
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in payloads.items():
            archive.writestr("staging/" + name, data)
    return lock


def test_normalizes_metadata_without_changing_runtime_or_original(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    archive = tmp_path / "v8.zip"
    original_lock = _zip(archive, extra="another/__pycache__/unlisted.pyc")
    original_bytes = archive.read_bytes()

    def git(source, *args):
        if args[0] == "rev-parse":
            return ("b" * 40).encode()
        if args[0] == "ls-files":
            return b"reproduce/rerun_smoke.py\0"
        return b"# tracked tooling\n"

    monkeypatch.setattr(module, "_git", git)
    output = tmp_path / "v9"
    result = module.prepare(archive, output, tmp_path, tmp_path / "report.json")
    assert result["status"] == "PROPOSED_NOT_RC1"
    revised = json.loads((output / "PACKAGE_LOCK.proposed.json").read_text())
    assert revised["submission_source"] == original_lock["submission_source"]
    assert revised["families"] == original_lock["families"]
    assert archive.read_bytes() == original_bytes
    assert (output / "families/log-linear-r2/closures/immutable.zip").read_bytes() == b"operator bytes"
    assert not list(output.rglob("*.pyc"))
    manifest = json.loads((output / "ARTIFACT_MANIFEST.proposed.json").read_text())
    assert sum(e["role"] == "log_linear_cell_plan_lock" for e in manifest["files"]) == 4
    assert "smoke_contract" in result["provenance"]["missing_roles"]
    for entry in manifest["files"]:
        data = (output / entry["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]
        assert len(data) == entry["size_bytes"]
    assert not list(output.glob("PACKAGE_LOCK.json"))


def test_refuses_noncache_unmanifested_payload(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    archive = tmp_path / "v8.zip"
    _zip(archive, extra="unknown.txt")
    with pytest.raises(ValueError, match="input metadata invalid"):
        module.extract_verified(archive, tmp_path / "v9")
    assert not (tmp_path / "v9").exists()


def test_rejects_changed_payload(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    archive = tmp_path / "v8.zip"
    _zip(archive, tamper=True)
    with pytest.raises(ValueError, match="payload checksum/size mismatch"):
        module.extract_verified(archive, tmp_path / "v9")


def test_refuses_existing_output(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    (tmp_path / "v9").mkdir()
    with pytest.raises(FileExistsError):
        module.extract_verified(tmp_path / "absent.zip", tmp_path / "v9")


def test_rejects_report_inside_package_before_reading_input(monkeypatch, tmp_path):
    module = _module(monkeypatch)
    with pytest.raises(ValueError, match="report must be outside"):
        module.prepare(tmp_path / "v8.zip", tmp_path / "v9", tmp_path, tmp_path / "v9/report.json")
