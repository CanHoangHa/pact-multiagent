from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from pact_artifact.coordination.provenance import (
    CellKey,
    CellPlanLock,
    canonical_json_sha256,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT_PATH = REPO_ROOT / "artifact" / "scripts" / "check_setup.py"
SPEC = importlib.util.spec_from_file_location("check_setup_lock_test", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
check_setup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_setup)


def _fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    manifest_path = tmp_path / "m1.json"
    manifest_path.write_bytes(b'{"episode_id":"m1"}')
    file_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    protocol = SimpleNamespace(
        protocol_version="runtime-confirmatory-v4",
        primary_gamma=1.0,
        gamma_sweep=(0.25, 1.0, 4.0),
        checksum="b" * 64,
        primary_methods=("independent_choice",),
        ablation_methods=("pact_no_prices",),
    )
    parameters = SimpleNamespace(checksum="c" * 64)
    registry_checksum = "d" * 64
    cell = SimpleNamespace(
        episode_id="m1",
        method_id="independent_choice",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    ablation_cell = SimpleNamespace(
        episode_id="m1",
        method_id="pact_no_prices",
        gamma=1.0,
        seed_slot=0,
        repetition_index=0,
    )
    monkeypatch.setattr(
        check_setup,
        "iter_protocol_cells",
        lambda _protocol, _episode: (cell, ablation_cell),
    )
    monkeypatch.setattr(
        check_setup,
        "method_registry_checksum",
        lambda _protocol: registry_checksum,
    )
    key = CellKey("m1", "independent_choice", 1.0, 0, 0)
    path_records = [{"path": "m1.json", "sha256": file_sha}]
    lock = {
        "schema": "pact.cell-plan-lock/v1",
        "lock_version": 1,
        "evidence_class": "pilot",
        "cell_plan": {
            "cell_plan_id": "primary-test",
            "cell_plan_family": "primary_gamma",
            "gamma_values": [1.0],
            "cell_count": 1,
            "cell_keys": [
                {
                    "manifest_id": "m1",
                    "method_id": "independent_choice",
                    "gamma": 1.0,
                    "seed_slot": 0,
                    "repetition_index": 0,
                }
            ],
            "cell_plan_checksum": CellPlanLock.checksum_for((key,)),
            "protocol_checksum": protocol.checksum,
            "parameters_checksum": parameters.checksum,
            "method_registry_checksum": registry_checksum,
        },
        "bundle": {
            "root": str(tmp_path),
            "manifest_paths": ["m1.json"],
            "manifest_checksums": {"m1.json": file_sha},
            "manifest_count": 1,
            "manifest_list_checksum": canonical_json_sha256(["m1.json"]),
            "bundle_checksum": canonical_json_sha256(path_records),
        },
    }
    records = [
        {
            "resolved_path": str(manifest_path),
            "episode_id": "m1",
            "file_sha256": file_sha,
        }
    ]
    return protocol, parameters, lock, records


def test_preflight_recomputes_bundle_manifest_and_cells(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    protocol, parameters, lock, records = _fixture(tmp_path, monkeypatch)
    report = check_setup._validate_cell_plan_lock(
        "lock.json",
        lock,
        protocol=protocol,
        parameters=parameters,
        manifest_records=records,
    )
    assert report["status"] == "PASS"
    assert report["manifest_count"] == 1
    assert report["cell_count"] == 1


def test_preflight_rejects_checksum_and_duplicate_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    protocol, parameters, lock, records = _fixture(tmp_path, monkeypatch)
    lock["bundle"]["bundle_checksum"] = "0" * 64
    with pytest.raises(ValueError, match="bundle checksum mismatch"):
        check_setup._validate_cell_plan_lock(
            "lock.json",
            lock,
            protocol=protocol,
            parameters=parameters,
            manifest_records=records,
        )
    lock["bundle"]["bundle_checksum"] = canonical_json_sha256(
        [{"path": "m1.json", "sha256": records[0]["file_sha256"]}]
    )
    with pytest.raises(ValueError, match="duplicate manifest"):
        check_setup._validate_cell_plan_lock(
            "lock.json",
            lock,
            protocol=protocol,
            parameters=parameters,
            manifest_records=records + records,
        )


def test_v2_lock_loader_uses_canonical_validator(tmp_path, monkeypatch):
    path = tmp_path / "v2.json"
    path.write_text('{"schema":"pact.cell-plan-lock/v2"}', encoding="utf-8")
    expected = {"schema": "pact.cell-plan-lock/v2", "validated": True}
    monkeypatch.setattr(check_setup, "validate_cell_plan_lock_v2", lambda payload: expected)
    assert check_setup._load_cell_plan_lock(str(path)) == expected
