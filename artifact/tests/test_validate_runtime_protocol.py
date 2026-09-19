from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pact_artifact.coordination.protocol import iter_protocol_cells


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "validate_runtime_protocol.py"
spec = importlib.util.spec_from_file_location("validate_runtime_protocol_under_test", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
validate_runtime_protocol = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_runtime_protocol)


@pytest.mark.parametrize(
    "protocol_path, expected_cell_count",
    [
        ("artifact/configs/runtime_protocol.yaml", 1080),
        ("artifact/configs/runtime_protocol_v3.yaml", 973),
        ("artifact/configs/runtime_protocol_v4.yaml", 973),
        ("artifact/configs/runtime_protocol_v5.yaml", 973),
    ],
)
def test_validator_uses_canonical_cells_for_counts_and_trace_paths(
    monkeypatch, tmp_path, protocol_path, expected_cell_count
):
    protocol = validate_runtime_protocol.load_runtime_protocol(protocol_path)
    episode_id = "episode-a"
    run_id = "preflight"
    runs_root = tmp_path / "runs"
    manifest_path = tmp_path / "episode.json"
    manifest_path.write_text("placeholder", encoding="utf-8")

    class FakeManifest:
        def __init__(self):
            self.episode_id = episode_id
            self.evidence_class = "candidate"
            self.task_count = 2

        def checksum(self):
            return "manifest-checksum"

        def require_parameters_binding(self, checksum):
            assert checksum == "30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6"

    monkeypatch.setattr(
        validate_runtime_protocol,
        "_validate_candidate_manifest_paths",
        lambda paths: None,
    )
    monkeypatch.setattr(
        validate_runtime_protocol.EpisodeManifest,
        "from_path",
        classmethod(lambda cls, path: FakeManifest()),
    )
    monkeypatch.setattr(validate_runtime_protocol, "_sha256", lambda path: "raw-sha")
    monkeypatch.setattr(
        validate_runtime_protocol, "_canonical_sha256", lambda path: "canonical-sha"
    )
    monkeypatch.setattr(
        validate_runtime_protocol,
        "load_parameters",
        lambda path: SimpleNamespace(
            file_checksum="30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6",
            gamma=protocol.primary_gamma,
            gamma_sweep=protocol.gamma_sweep,
            checksum="parameters-checksum",
        ),
    )

    canonical_cells = tuple(iter_protocol_cells(protocol, episode_id))
    canonical_probe = canonical_cells[0]
    canonical_ilp_cells = [cell for cell in canonical_cells if cell.method_id == "ilp"]
    assert len(canonical_cells) == expected_cell_count

    def trace_path(cell):
        return (
            runs_root
            / run_id
            / cell.episode_id
            / cell.method_id
            / f"gamma-{cell.gamma:g}"
            / f"slot-{cell.seed_slot}"
            / f"rep-{cell.repetition_index}"
            / "events.jsonl"
        )

    canonical_probe_path = trace_path(canonical_probe)
    canonical_probe_path.parent.mkdir(parents=True)
    canonical_probe_path.touch()
    canonical_ilp_path = trace_path(canonical_ilp_cells[0])
    canonical_ilp_path.parent.mkdir(parents=True, exist_ok=True)
    canonical_ilp_path.touch()

    if protocol.ilp.get("cell_policy") == "one_per_episode":
        legacy_ilp_path = (
            runs_root
            / run_id
            / episode_id
            / "ilp"
            / f"gamma-{protocol.primary_gamma:g}"
            / f"slot-{protocol.seed_slots[1]}"
            / "rep-1"
            / "events.jsonl"
        )
        legacy_ilp_path.parent.mkdir(parents=True)
        legacy_ilp_path.touch()

    report = validate_runtime_protocol.build_validation_report(
        SimpleNamespace(
            protocol=protocol_path,
            parameters="parameters.yaml",
            manifest=[str(manifest_path)],
            runlist=None,
            runs_root=str(runs_root),
            run_id=run_id,
            gamma=None,
        )
    )

    assert report["trace_count"] == expected_cell_count
    assert report["planned_cell_count"] == expected_cell_count
    assert len(canonical_ilp_cells) == (
        108 if protocol.ilp.get("cell_policy") != "one_per_episode" else 1
    )
    assert report["existing_trace_collisions"] == [
        str(canonical_probe_path),
        str(canonical_ilp_path),
    ]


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
