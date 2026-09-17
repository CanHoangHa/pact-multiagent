from __future__ import annotations

import importlib.util
import json
from pathlib import Path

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
    from pact_artifact.coordination.methods.ilp import APPROVED_HIGHS_SOLVER_IDENTITY

    monkeypatch.setattr(
        check_setup, "measured_solver_identity", lambda backend: dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    )
    monkeypatch.setattr(check_setup, "solver_backend_available", lambda backend: True)

    result = check_setup.main(["--protocol", PROTOCOL_PATH])

    assert result == 0
    report = _report(capsys)
    assert report["protocol"]["checksum"] == check_setup.EXPECTED_PROTOCOL_CHECKSUM
    assert report["protocol_checksum"] == report["protocol"]["checksum"]
    assert report["protocol"]["file_checksum"]
    assert report["parameters"]["file_checksum"]
    assert report["parameters"]["effective_checksum"]
    assert report["solver"]["backend"] == "highs"
    assert report["solver"]["approved_identity"] == dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    assert report["solver"]["measured_identity"] == dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    assert report["solver"]["approved_identity_checksum"]
    assert report["solver"]["measured_identity_checksum"]
    assert report["solver"]["identity_status"] == "pass"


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


def test_pulp_distribution_module_mismatch_fails_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    from pact_artifact.coordination.methods.ilp import APPROVED_HIGHS_SOLVER_IDENTITY

    measured = dict(APPROVED_HIGHS_SOLVER_IDENTITY)
    measured["highs_library_version"] = "3.2.1"
    monkeypatch.setattr(check_setup, "measured_solver_identity", lambda backend: measured)
    monkeypatch.setattr(check_setup, "solver_backend_available", lambda backend: True)

    result = check_setup.main(["--protocol", PROTOCOL_PATH])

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
    monkeypatch.setattr(check_setup, "solver_backend_available", lambda backend: True)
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
