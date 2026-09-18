from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
import sys

from scripts import package_highs_benchmark
from pact_artifact.data.benchmark.concurrent_swe.package_release import (
    validate_package_files,
)


def test_text_package_payloads_are_canonicalized_to_lf_before_hashing():
    assert package_highs_benchmark._canonical_payload_bytes(b"a\r\nb\r\n", ".json") == b"a\nb\n"
    assert package_highs_benchmark._canonical_payload_bytes(b"a\r\nb", ".parquet") == b"a\r\nb"


def test_package_integrity_import_does_not_require_pyarrow(monkeypatch):
    module_name = (
        "pact_artifact.data.benchmark.concurrent_swe.package_release"
    )
    monkeypatch.setitem(sys.modules, "pyarrow", None)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    monkeypatch.delitem(sys.modules, module_name, raising=False)

    module = importlib.import_module(module_name)

    assert callable(module.validate_package_files)


def test_checked_in_package_checksums_match_canonical_payloads():
    root = Path(
        "artifact/data/manifests/main/benchmark_package_highs_v1_20260917"
    )
    for line in (root / "checksums.sha256").read_text(encoding="utf-8").splitlines():
        expected, relative = line.split("  ", 1)
        payload = (root / relative).read_bytes()
        canonical = package_highs_benchmark._canonical_payload_bytes(
            payload, Path(relative).suffix
        )
        assert hashlib.sha256(canonical).hexdigest() == expected


def test_package_file_validator_fails_closed_on_payload_drift(tmp_path):
    payload = tmp_path / "payload.txt"
    payload.write_bytes(b"frozen\n")
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()
    manifest = tmp_path / "package_manifest.json"
    manifest.write_text(
        json.dumps({"files": [{"path": "payload.txt", "sha256": digest, "bytes": 7}]}),
        encoding="utf-8",
    )
    (tmp_path / "checksums.sha256").write_text(
        f"{digest}  payload.txt\n", encoding="utf-8"
    )
    assert validate_package_files(manifest)["verified_files"] == 1

    payload.write_bytes(b"changed\n")
    try:
        validate_package_files(manifest)
    except ValueError as error:
        assert "mismatch" in str(error)
    else:
        raise AssertionError("package validator accepted a changed payload")
