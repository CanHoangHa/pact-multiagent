from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import package_highs_benchmark
from pact_artifact.data.benchmark.concurrent_swe.package_release import (
    validate_package_closure,
)


def test_text_package_payloads_are_canonicalized_to_lf_before_hashing():
    assert package_highs_benchmark._canonical_payload_bytes(b"a\r\nb\r\n", ".json") == b"a\nb\n"
    assert package_highs_benchmark._canonical_payload_bytes(b"a\r\nb", ".parquet") == b"a\r\nb"


def test_checked_in_package_checksums_match_canonical_payloads():
    root = Path(
        "artifact/interaction_graph_v3/workload_revision_v3/"
        "benchmark_package_highs_v1_20260917"
    )
    for line in (root / "checksums.sha256").read_text(encoding="utf-8").splitlines():
        expected, relative = line.split("  ", 1)
        payload = (root / relative).read_bytes()
        canonical = package_highs_benchmark._canonical_payload_bytes(
            payload, Path(relative).suffix
        )
        assert hashlib.sha256(canonical).hexdigest() == expected


def _fixture_package(tmp_path: Path) -> Path:
    root = tmp_path / "package"
    (root / "config").mkdir(parents=True)
    (root / "graph").mkdir()
    (root / "config/runtime_protocol.yaml").write_bytes(b"version: 1\r\n")
    (root / "graph/data.bin").write_bytes(b"\x00\x01payload")
    payloads = [
        root / "config/runtime_protocol.yaml",
        root / "graph/data.bin",
    ]
    files = []
    for payload in payloads:
        canonical = package_highs_benchmark._canonical_payload_bytes(
            payload.read_bytes(), payload.suffix
        )
        files.append({
            "path": payload.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(canonical).hexdigest(),
            "bytes": len(canonical),
        })
    (root / "package_manifest.json").write_text(
        json.dumps({"files": files}, indent=2) + "\n", encoding="utf-8"
    )
    (root / "checksums.sha256").write_text(
        "".join(f"{item['sha256']}  {item['path']}\n" for item in files),
        encoding="utf-8",
    )
    return root


def test_package_closure_accepts_clean_fixture_with_canonical_text_hash(tmp_path: Path):
    root = _fixture_package(tmp_path)
    report = validate_package_closure(root / "package_manifest.json")
    assert report["status"] == "PASS"
    assert report["files"] == 2


def test_checked_in_operational_package_reports_all_known_graph_mismatches():
    root = Path(
        "artifact/data/manifests/main/benchmark_package_highs_v1_20260917"
    )
    with pytest.raises(ValueError, match="package payload mismatches") as error:
        validate_package_closure(root / "package_manifest.json")
    message = str(error.value)
    for relative in (
        "graph/cochange_graph_production_v3_dag_report.json",
        "graph/g_release_manifest.json",
        "graph/production/cochange_graph_production_report.json",
        "graph/temporal_raw_dag/temporal_extraction_report.json",
    ):
        assert relative in message


def test_builder_rejects_symlink_input(tmp_path: Path):
    source = tmp_path / "source.json"
    source.write_text("{}\n", encoding="utf-8")
    link = tmp_path / "source-link.json"
    link.symlink_to(source)
    with pytest.raises(ValueError, match="symlink package input"):
        package_highs_benchmark._copy(
            link,
            tmp_path / "output.json",
            [],
            base=tmp_path,
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "tamper",
        "missing",
        "extra",
        "duplicate",
        "escape",
        "checksum_duplicate",
        "checksum_escape",
    ],
)
def test_package_closure_rejects_invalid_fixture(mutation: str, tmp_path: Path):
    root = _fixture_package(tmp_path)
    manifest_path = root / "package_manifest.json"
    package = json.loads(manifest_path.read_text(encoding="utf-8"))
    if mutation == "tamper":
        (root / "graph/data.bin").write_bytes(b"\x00\x01tampered")
    elif mutation == "missing":
        (root / "graph/data.bin").unlink()
    elif mutation == "extra":
        (root / "extra.txt").write_text("unexpected\n", encoding="utf-8")
    elif mutation == "duplicate":
        package["files"].append(dict(package["files"][0]))
        manifest_path.write_text(json.dumps(package), encoding="utf-8")
    elif mutation == "escape":
        package["files"][0]["path"] = "../outside.txt"
        manifest_path.write_text(json.dumps(package), encoding="utf-8")
    elif mutation == "checksum_duplicate":
        checksum_path = root / "checksums.sha256"
        checksum_path.write_text(
            checksum_path.read_text(encoding="utf-8")
            + checksum_path.read_text(encoding="utf-8").splitlines()[0]
            + "\n",
            encoding="utf-8",
        )
    elif mutation == "checksum_escape":
        checksum_path = root / "checksums.sha256"
        first = checksum_path.read_text(encoding="utf-8").splitlines()[0]
        digest, _relative = first.split("  ", 1)
        checksum_path.write_text(f"{digest}  ../outside.bin\n", encoding="utf-8")
    with pytest.raises((ValueError, FileNotFoundError)):
        validate_package_closure(manifest_path)
