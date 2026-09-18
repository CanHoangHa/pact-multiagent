from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_setup.py"
_SPEC = importlib.util.spec_from_file_location("check_setup_under_test", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
check_setup = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check_setup)


PROTOCOL_PATH = "artifact/configs/runtime_protocol.yaml"


def _report(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    return json.loads(capsys.readouterr().out)


def test_protocol_argument_is_required():
    with pytest.raises(SystemExit) as error:
        check_setup.main([])
    assert error.value.code == 2


def test_setup_report_contains_protocol_parameters_and_solver_identity(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(
        check_setup,
        "measured_solver_identity",
        lambda _backend: pytest.fail("solver identity must not be measured"),
    )

    result = check_setup.main(["--protocol", PROTOCOL_PATH])

    assert result == 0
    report = _report(capsys)
    assert report["protocol"]["checksum"] == check_setup.EXPECTED_PROTOCOL_CHECKSUM
    assert report["protocol_checksum"] == report["protocol"]["checksum"]
    assert report["protocol"]["file_checksum"]
    assert report["parameters"]["file_checksum"]
    assert report["parameters"]["effective_checksum"]
    assert report["solver"]["backend"] == "highs"
    assert report["solver"]["identity_status"] == "not_requested"
    assert report["solver"]["approved_identity_checksum"]


def test_require_solver_fails_closed_when_unavailable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    import builtins

    real_import = builtins.__import__

    def import_without_pulp(name, *args, **kwargs):
        if name == "pulp":
            raise ModuleNotFoundError("No module named 'pulp'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_pulp)
    result = check_setup.main(["--protocol", PROTOCOL_PATH, "--require-solver"])
    assert result != 0
    report = _report(capsys)
    assert report["solver"]["identity_status"] == "fail"
    assert any("solver identity" in error for error in report["errors"])


def test_protocol_effective_checksum_mismatch_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    source = Path(PROTOCOL_PATH)
    altered = tmp_path / "runtime_protocol.yaml"
    altered.write_text(
        source.read_text(encoding="utf-8").replace(
            "bootstrap_samples: 10000", "bootstrap_samples: 9999"
        ),
        encoding="utf-8",
    )

    result = check_setup.main(["--protocol", str(altered)])

    assert result != 0
    report = _report(capsys)
    assert report["protocol"]["checksum"] != check_setup.EXPECTED_PROTOCOL_CHECKSUM
    assert any("protocol checksum" in error for error in report["errors"])


def test_solver_is_not_requested_without_explicit_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(
        check_setup,
        "measured_solver_identity",
        lambda _backend: pytest.fail("solver identity must not be measured"),
    )
    result = check_setup.main(["--protocol", PROTOCOL_PATH])
    assert result == 0
    assert _report(capsys)["solver"]["identity_status"] == "not_requested"


def test_pulp_distribution_module_mismatch_fails_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(
        check_setup,
        "_solver_report",
        lambda _protocol, *, require_solver: (
            {"identity_status": "fail", "identity_error": "highs_library_version mismatch"},
            ["solver identity: highs_library_version mismatch"],
        ),
    )

    result = check_setup.main(["--protocol", PROTOCOL_PATH, "--require-solver"])

    assert result != 0
    report = _report(capsys)
    assert report["solver"]["identity_status"] == "fail"
    assert "highs_library_version" in report["solver"]["identity_error"]


def test_parameters_binding_mismatch_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    from pact_artifact.coordination.methods.ilp import APPROVED_HIGHS_SOLVER_IDENTITY

    monkeypatch.setattr(
        check_setup, "measured_solver_identity", lambda backend: dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    )
    altered = tmp_path / "parameters.yaml"
    altered.write_bytes(
        Path("artifact/configs/parameters.yaml")
        .read_bytes()
        .replace(b"alpha: 1.0", b"alpha: 1.5", 1)
    )

    result = check_setup.main(
        ["--protocol", PROTOCOL_PATH, "--parameters", str(altered)]
    )

    assert result != 0
    report = _report(capsys)
    assert any("parameters binding" in error for error in report["errors"])


def test_confirmatory_manifest_requires_frozen_pilot_gate(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from pact_artifact.coordination.methods.ilp import APPROVED_HIGHS_SOLVER_IDENTITY

    monkeypatch.setattr(
        check_setup, "measured_solver_identity", lambda backend: dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    )
    manifest = SimpleNamespace(
        evidence_class="confirmatory",
        episode_id="confirmatory-episode",
        checksum=lambda: "a" * 64,
        require_parameters_binding=lambda checksum: None,
    )
    monkeypatch.setattr(check_setup.EpisodeManifest, "from_path", lambda path: manifest)

    result = check_setup.main(["--protocol", PROTOCOL_PATH, "--manifest", "episode.json"])

    assert result != 0
    report = _report(capsys)
    assert any("confirmatory manifests require" in error for error in report["errors"])


def test_package_manifest_validates_external_candidate_release(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    from pact_artifact.data.benchmark.concurrent_swe.package_release import (
        validate_external_candidate_release,
    )
    from pact_artifact.data.benchmark.concurrent_swe.release_paths import (
        CURRENT_CANDIDATE_RELEASE_TARGET,
    )
    import hashlib
    import pyarrow as pa
    import pyarrow.parquet as pq

    release = tmp_path / CURRENT_CANDIDATE_RELEASE_TARGET
    release.mkdir(parents=True)
    paths = [
        f"{CURRENT_CANDIDATE_RELEASE_TARGET}/primary/a.json",
        f"{CURRENT_CANDIDATE_RELEASE_TARGET}/primary/b.json",
    ]
    for relative in ("primary/a.json", "primary/b.json"):
        path = release / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8")
    for name in ("candidate_release_binding_report.json", "manifest_release_validation_report.json"):
        (release / name).write_text("{}\n", encoding="utf-8")
    index = release / "manifest_index.parquet"
    manifest_sha = hashlib.sha256(b"{}\n").hexdigest()
    pq.write_table(pa.table({"path": paths, "sha256": [manifest_sha, manifest_sha]}), index)
    package = tmp_path / "package_manifest.json"
    package.write_text(
        json.dumps({
            "candidate_release": {
                "root": CURRENT_CANDIDATE_RELEASE_TARGET,
                "external_required": True,
                "raw_manifest_files_in_package": 0,
                "manifest_count": 2,
                "release_json_file_count": 4,
                "index_sha256": hashlib.sha256(index.read_bytes()).hexdigest(),
            }
        }),
        encoding="utf-8",
    )

    report = validate_external_candidate_release(
        package,
        repo_root=tmp_path,
        requested_manifests=[release / "primary/a.json"],
    )
    assert report["status"] == "PASS"
    assert report["manifest_count"] == 2
    assert report["requested_manifests_verified"] == 1

    with pytest.raises(ValueError, match="absent from verified index"):
        validate_external_candidate_release(
            package,
            repo_root=tmp_path,
            requested_manifests=[release / "primary/missing.json"],
        )

    def refresh_index(rows):
        pq.write_table(pa.table({"path": [row[0] for row in rows], "sha256": [row[1] for row in rows]}), index)
        payload = json.loads(package.read_text(encoding="utf-8"))
        payload["candidate_release"]["index_sha256"] = hashlib.sha256(index.read_bytes()).hexdigest()
        package.write_text(json.dumps(payload), encoding="utf-8")

    release.joinpath("primary/b.json").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="checksum mismatch"):
        validate_external_candidate_release(package, repo_root=tmp_path)
    release.joinpath("primary/b.json").write_text("{}\n", encoding="utf-8")

    refresh_index([
        (paths[0], manifest_sha),
        (f"{CURRENT_CANDIDATE_RELEASE_TARGET}/../escape.json", manifest_sha),
    ])
    with pytest.raises(FileNotFoundError, match="invalid index path"):
        validate_external_candidate_release(package, repo_root=tmp_path)

    refresh_index([(paths[0], manifest_sha), (paths[1], manifest_sha)])
    linked = release / "primary/linked.json"
    linked.symlink_to(release / "primary/a.json")
    refresh_index([
        (paths[0], manifest_sha),
        (f"{CURRENT_CANDIDATE_RELEASE_TARGET}/primary/linked.json", manifest_sha),
    ])
    with pytest.raises(FileNotFoundError, match="symlink"):
        validate_external_candidate_release(package, repo_root=tmp_path)

    from pact_artifact.coordination.methods.ilp import APPROVED_HIGHS_SOLVER_IDENTITY

    monkeypatch.setattr(
        check_setup,
        "measured_solver_identity",
        lambda backend: dict(APPROVED_HIGHS_SOLVER_IDENTITY),
    )
    monkeypatch.setattr(
        check_setup,
        "validate_external_candidate_release",
        lambda package_manifest, *, repo_root, requested_manifests: {
            "status": "PASS",
            "resolved_root": CURRENT_CANDIDATE_RELEASE_TARGET,
        },
    )
    monkeypatch.setattr(
        check_setup,
        "validate_package_closure",
        lambda package_manifest: {"status": "PASS", "files": 0},
    )
    assert check_setup.main([
        "--protocol", PROTOCOL_PATH,
        "--package-manifest", str(package),
    ]) == 0
    assert _report(capsys)["candidate_release"]["status"] == "PASS"


def test_candidate_manifest_requires_package_manifest(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from pact_artifact.coordination.methods.ilp import APPROVED_HIGHS_SOLVER_IDENTITY

    manifest = SimpleNamespace(
        evidence_class="candidate",
        episode_id="candidate-episode",
        checksum=lambda: "a" * 64,
        require_parameters_binding=lambda checksum: None,
    )
    monkeypatch.setattr(
        check_setup, "measured_solver_identity", lambda backend: dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    )
    monkeypatch.setattr(check_setup.EpisodeManifest, "from_path", lambda path: manifest)

    result = check_setup.main([
        "--protocol", PROTOCOL_PATH,
        "--manifest",
        "artifact/data/manifests/main/episode_manifests_candidate_v3_20260916/primary/a.json",
    ])

    assert result != 0
    report = _report(capsys)
    assert any("--package-manifest" in error for error in report["errors"])


def test_minimal_pass_gate_cannot_unlock_confirmatory_manifest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
):
    manifest = SimpleNamespace(
        evidence_class="confirmatory",
        episode_id="confirmatory-episode",
        checksum=lambda: "a" * 64,
        require_parameters_binding=lambda checksum: None,
    )
    monkeypatch.setattr(check_setup.EpisodeManifest, "from_path", lambda path: manifest)
    gate = tmp_path / "fake-gate.json"
    gate.write_text(
        json.dumps({
            "decision": {"status": "PASS"},
            "pilot_gate_config_checksum": check_setup.load_pilot_gate().checksum,
            "variance_recorded_before_unblind": True,
            "clean_reproduction_verified": True,
        }),
        encoding="utf-8",
    )
    result = check_setup.main([
        "--protocol", PROTOCOL_PATH,
        "--manifest", "episode.json",
        "--pilot-gate-report", str(gate),
    ])
    assert result != 0
    report = _report(capsys)
    assert any("pilot-summary" in error for error in report["errors"])


def test_confirmatory_gate_rejects_complete_fabricated_pass_and_accepts_shared_report(
    tmp_path: Path,
):
    from pact_artifact.pilot_gate import validate_blinded_pilot
    from tests.test_pilot_gate_contract import _clean, _summary

    config = check_setup.load_pilot_gate()
    summary = _summary()
    summary_path = tmp_path / "blinded-summary.json"
    summary_path.write_text(json.dumps(summary, sort_keys=True), encoding="utf-8")
    clean = _clean(summary, tmp_path)
    summary_sha256 = hashlib.sha256(summary_path.read_bytes()).hexdigest()
    clean["blinded_summary_sha256"] = summary_sha256
    protocol = check_setup.load_runtime_protocol(PROTOCOL_PATH)
    report = validate_blinded_pilot(
        summary,
        config,
        clean_reproduction=clean,
        summary_sha256=summary_sha256,
    )
    gate_path = tmp_path / "pilot-gate.json"
    gate_path.write_text(json.dumps(report, sort_keys=True), encoding="utf-8")

    check_setup._validate_confirmatory_gate(
        str(gate_path), "artifact/configs/pilot_gate.yaml", protocol, str(summary_path)
    )

    fabricated = copy.deepcopy(report)
    fabricated["design_metrics"]["conservative_power"] = 0.999
    fabricated["decision_id"] = check_setup.canonical_digest(
        {"decision": fabricated["decision"], "binding": fabricated["binding"]}
    )
    gate_path.write_text(json.dumps(fabricated, sort_keys=True), encoding="utf-8")
    with pytest.raises(ValueError, match="shared blinded-pilot validation"):
        check_setup._validate_confirmatory_gate(
            str(gate_path), "artifact/configs/pilot_gate.yaml", protocol, str(summary_path)
        )
