from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "check_setup.py"
spec = importlib.util.spec_from_file_location("check_setup_under_test", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
check_setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_setup)


class _PilotManifest:
    episode_id = "pilot-episode"
    evidence_class = "pilot"

    def require_parameters_binding(self, checksum):
        return None

    def checksum(self):
        return "a" * 64


def _install_clean_setup(monkeypatch):
    protocol = SimpleNamespace(
        protocol_version="runtime-confirmatory-v1",
        file_checksum="f" * 64,
        checksum=check_setup.EXPECTED_PROTOCOL_CHECKSUM,
        primary_gamma=1.0,
        gamma_sweep=(0.25, 1.0, 4.0),
    )
    parameters = SimpleNamespace(
        file_checksum=check_setup.EXPECTED_PARAMETERS_FILE_CHECKSUM,
        checksum="e" * 64,
        gamma=1.0,
        gamma_sweep=(0.25, 1.0, 4.0),
    )
    monkeypatch.setattr(check_setup, "load_runtime_protocol", lambda path: protocol)
    monkeypatch.setattr(check_setup, "load_parameters", lambda path: parameters)
    monkeypatch.setattr(check_setup.EpisodeManifest, "from_path", lambda path: _PilotManifest())
    def solver_report(protocol, *, require_solver):
        assert require_solver is False
        return (
            {
                "cbc_available": False,
                "solver_available": False,
                "identity_status": "not_requested",
            },
            [],
        )

    monkeypatch.setattr(check_setup, "_solver_report", solver_report)


def test_check_setup_rejects_pilot_without_explicit_opt_in(monkeypatch, tmp_path):
    _install_clean_setup(monkeypatch)

    result = check_setup.main(
        ["--protocol", "protocol.yaml", "--manifest", str(tmp_path / "episode.json.gz")]
    )

    assert result != 0


def test_check_setup_reports_pilot_with_explicit_opt_in(monkeypatch, tmp_path, capsys):
    _install_clean_setup(monkeypatch)

    result = check_setup.main(
        [
            "--protocol",
            "protocol.yaml",
            "--allow-pilot",
            "--manifest",
            str(tmp_path / "episode.json.gz"),
        ]
    )

    assert result == 0
    assert '"evidence_class": "pilot"' in capsys.readouterr().out
