from __future__ import annotations

import json
import zipfile

import pytest

import scripts.analyze as analyze_script
import scripts.analyze_established_baseline_extension as established_analysis
import scripts.render_manuscript as render_manuscript


def test_analysis_provenance_uses_portable_anonymous_labels(tmp_path):
    private = tmp_path / "submitter-name" / "rows.csv"
    assert analyze_script._portable_input_label(private) == "artifact/results/rows.csv"
    assert established_analysis._portable_input_label(private) == "artifact/results/rows.csv"


def test_historical_log_linear_exact_lock_route_reaches_analyzer(monkeypatch, tmp_path):
    csv = tmp_path / "rows.csv"
    csv.write_text("header\n")
    locked = object()
    captured = {}
    monkeypatch.setattr(analyze_script, "read_episode_rows", lambda _: [])
    monkeypatch.setattr(analyze_script, "read_locked_analysis_cells", lambda _: locked)
    def run(rows, **kwargs):
        captured.update(kwargs)
        return {"primary": {}}
    monkeypatch.setattr(analyze_script, "analyze", run)
    monkeypatch.setattr(analyze_script, "write_summary", lambda summary, path: path)
    result = analyze_script.main([
        "--input", str(csv), "--cell-plan-family", "log_linear_exploratory",
        "--analysis-scope", "LOG_LINEAR", "--cell-plan-lock", "released-lock.json",
        "--output", str(tmp_path / "summary.json"),
    ])
    assert result == 0
    assert captured["locked_cells"] is locked
    assert captured["selection_identity_sha256"] is None


def test_new_exploratory_scope_still_requires_selection(monkeypatch, tmp_path):
    csv = tmp_path / "rows.csv"
    csv.write_text("header\n")
    monkeypatch.setattr(analyze_script, "read_episode_rows", lambda _: [])
    monkeypatch.setattr(analyze_script, "read_locked_analysis_cells", lambda _: object())
    def fail(*args, **kwargs):
        pytest.fail("analyzer must not run without exploratory selection")
    monkeypatch.setattr(analyze_script, "analyze", fail)
    result = analyze_script.main([
        "--input", str(csv), "--cell-plan-family", "log_linear_exploratory",
        "--analysis-scope", "LOG_LINEAR_EXPLORATORY", "--cell-plan-lock", "released-lock.json",
        "--output", str(tmp_path / "summary.json"),
    ])
    assert result == 2


def test_frozen_zip_metadata_is_not_parsed_as_an_episode(monkeypatch, tmp_path):
    archive = tmp_path / "frozen.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("confirmatory_v6_frozen/freeze_lock.json", '{"schema":"freeze-lock"}')
        bundle.writestr("confirmatory_v6_frozen/report.json", '{"schema":"audit"}')
        bundle.writestr("confirmatory_v6_frozen/manifests/ep-test.json", json.dumps({"tasks": []}))
    class ReachedManifest(Exception):
        pass
    def parse(payload, **kwargs):
        assert "tasks" in payload, "provenance metadata was mistaken for an episode"
        raise ReachedManifest
    monkeypatch.setattr(render_manuscript.EpisodeManifest, "from_json", parse)
    with pytest.raises(ReachedManifest):
        render_manuscript.summarize_workload([archive], [], {})


def test_reporting_lock_applied_before_manuscript_render(monkeypatch, tmp_path):
    import scripts.reproduce_results as reproduce
    scopes = {"primary-r2": ("PRIMARY", "primary_gamma", "confirmatory"),
              "ablation-core-r2": ("CORE_ABLATION", "primary_ablation_core", "confirmatory"),
              "log-linear-r2": ("LOG_LINEAR", "log_linear_exploratory", "exploratory_sensitivity")}
    families, summaries = [], []
    for family_id, (scope, cell_family, inference) in scopes.items():
        families.append({"family_id": family_id, "cell_plan_family": cell_family,
                         "inference_class": inference, "protocol_checksum": "a" * 64})
        path = tmp_path / (family_id + ".json")
        path.write_text(json.dumps({"analysis_scope": scope, "cell_plan_family": cell_family,
                                   "evidence_classes": ["confirmatory"], "reportable": True,
                                   "analysis_protocol_checksum": "b" * 64,
                                   "provenance": {"protocol_checksum": "a" * 64, "analysis_protocol_checksum": "b" * 64},
                                   "ablations": [{"mean_relative_difference": 0.1}]}))
        summaries.append(path)
    lock = tmp_path / "package.json"
    lock.write_text(json.dumps({"families": families}))
    calls = []
    def run(argv):
        calls.append(argv)
        if "artifact/scripts/render_manuscript.py" in argv:
            normalized = json.loads(summaries[2].read_text())
            assert normalized["analysis_classification"] == "exploratory"
            assert normalized["reportable"] is False
            assert normalized["ablations"] == [{"mean_relative_difference": 0.1}]
            assert summaries[2].with_suffix(".legacy.json").is_file()
        return 0
    monkeypatch.setattr(reproduce, "_run", run)
    assert reproduce.main([
        "--input", "primary.csv", "--core-ablation-input", "core.csv",
        "--log-linear-input", "log.csv", "--log-linear-lock", "lock.json",
        "--workload-archive", "frozen.zip", "--protocol", "protocol.yaml",
        "--analysis-scope", "PRIMARY", "--summary", str(summaries[0]),
        "--core-ablation-summary", str(summaries[1]), "--log-linear-summary", str(summaries[2]),
        "--reporting-lock", str(lock), "--generated-dir", str(tmp_path / "generated"),
    ]) == 0
    assert "artifact/scripts/render_manuscript.py" in calls[-1]


def test_manuscript_accepts_hash_bound_exploratory_summary(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from pact_artifact.reproduction.reporting import normalize_summary
    csv = tmp_path / "rows.csv"
    csv.write_bytes(b"exact CSV bytes")
    import hashlib
    raw = {"analysis_scope": "LOG_LINEAR", "cell_plan_family": "log_linear_exploratory",
           "evidence_classes": ["confirmatory"], "reportable": True, "analysis_protocol_checksum": "b" * 64,
           "provenance": {"protocol_checksum": "a" * 64, "analysis_protocol_checksum": "b" * 64},
           "input_files": [{"sha256": hashlib.sha256(csv.read_bytes()).hexdigest()}]}
    normalized = normalize_summary(raw, {"family_id": "log-linear-r2", "cell_plan_family": "log_linear_exploratory",
                                         "inference_class": "exploratory_sensitivity", "protocol_checksum": "a" * 64})
    render_manuscript.require_summary(normalized, "LOG_LINEAR", [csv], SimpleNamespace(checksum="a" * 64))
    csv.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="inputs do not match"):
        render_manuscript.require_summary(normalized, "LOG_LINEAR", [csv], SimpleNamespace(checksum="a" * 64))
