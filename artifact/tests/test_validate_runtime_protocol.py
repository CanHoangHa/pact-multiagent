from __future__ import annotations

import importlib.util
import json
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "validate_runtime_protocol.py"
spec = importlib.util.spec_from_file_location("validate_runtime_protocol_under_test", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
validate_runtime_protocol = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_runtime_protocol)


def test_dry_run_prints_json_and_writes_no_trace(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        validate_runtime_protocol,
        "build_validation_report",
        lambda args: {"status": "PASS", "trace_count": 0},
    )

    result = validate_runtime_protocol.main([
        "--protocol", "protocol.yaml",
        "--manifest", "episode.json",
        "--runs-root", str(tmp_path / "runs"),
    ])

    assert result == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"
    assert not (tmp_path / "runs").exists()


def test_runlist_is_expanded_before_validation(monkeypatch, tmp_path, capsys):
    runlist = tmp_path / "shard-01.txt"
    runlist.write_text("candidate/a.json\n# comment\ncandidate/b.json\n", encoding="utf-8")
    captured = {}

    def fake_report(args):
        captured["manifest"] = args.manifest
        captured["runlist"] = args.runlist
        return {"status": "PASS"}

    monkeypatch.setattr(validate_runtime_protocol, "build_validation_report", fake_report)

    assert validate_runtime_protocol.main([
        "--protocol", "protocol.yaml", "--runlist", str(runlist),
    ]) == 0
    assert captured == {
        "manifest": ["candidate/a.json", "candidate/b.json"],
        "runlist": str(runlist),
    }
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"


def test_main_returns_failure_exit_code_for_failed_report(monkeypatch, capsys):
    monkeypatch.setattr(
        validate_runtime_protocol,
        "build_validation_report",
        lambda args: {"status": "FAIL", "error": "collision"},
    )

    result = validate_runtime_protocol.main([
        "--protocol", "protocol.yaml",
        "--manifest", "episode.json",
    ])

    assert result == 1
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_helper_accepts_runlist_without_placeholder_manifest(monkeypatch, tmp_path):
    runlist = tmp_path / "shard-01.txt"
    runlist.write_text("episode.json\n", encoding="utf-8")
    captured = {}

    def fake_report(args):
        captured["manifest"] = args.manifest
        captured["gamma"] = args.gamma
        return {"status": "PASS"}

    monkeypatch.setattr(validate_runtime_protocol, "build_validation_report", fake_report)

    result = validate_runtime_protocol.validate_protocol_preflight(
        Path("protocol.yaml"), [], parameters_path=Path("parameters.yaml"),
        runlist_path=runlist,
    )

    assert result["status"] == "PASS"
    assert captured == {"manifest": [], "gamma": None}
