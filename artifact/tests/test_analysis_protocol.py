from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json

import pytest

from pact_artifact.analysis import analyze, blind_summary, validate_analysis_inputs
from pact_artifact.analysis_grid import FrozenRunlist
from pact_artifact.pilot_gate import canonical_digest, load_pilot_gate, validate_blinded_pilot
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.protocol import (
    load_runtime_protocol,
    method_registry_checksum,
)
import scripts.render_figures as render_figures
import scripts.analyze as analyze_script
import scripts.unblind_pilot as unblind_pilot


def _rows(
    *, evidence: str = "confirmatory", protocol=None, repositories=None, full_grid=False
) -> list[dict[str, str]]:
    protocol = protocol or load_runtime_protocol()
    parameters = load_parameters(gamma=protocol.primary_gamma)
    registry = method_registry_checksum(protocol)
    methods = (*protocol.primary_methods, *protocol.ablation_methods)
    rows: list[dict[str, str]] = []
    repositories = repositories or ("repo-a", "repo-b")
    for index, repository in enumerate(repositories):
        episode = f"episode-{index}"
        slots = protocol.seed_slots if full_grid else (0,)
        repetitions = range(protocol.repetitions) if full_grid else range(1)
        for method in methods:
            for slot in slots:
                for repetition in repetitions:
                    row = {
                        "manifest_checksum": episode,
                        "episode_id": episode,
                        "repository": repository,
                        "method": method,
                        "gamma": str(protocol.primary_gamma),
                        "seed_slot": str(slot),
                        "repetition_index": str(repetition),
                        "runtime_protocol_version": protocol.protocol_version,
                        "protocol_checksum": protocol.checksum,
                        "parameters_checksum": parameters.checksum,
                        "parameters_file_checksum": parameters.file_checksum,
                        "method_registry_checksum": registry,
                        "modeled_social_cost": "80.0" if method == "pact" else "100.0",
                        "termination": "completed",
                        "evidence_class": evidence,
                    }
                    if method == "ilp":
                        row.update(
                            solver_status="optimal",
                            solver_solution_verified="true",
                            solver_optimality_proven="true",
                            solver_allocation_is_reportable="true",
                        )
                    rows.append(row)
    return rows


def _frozen_for(rows: list[dict[str, str]]) -> FrozenRunlist:
    identities = {}
    for row in rows:
        identities[row["manifest_checksum"]] = {
            key: row[key]
            for key in ("manifest_checksum", "episode_id", "repository", "evidence_class")
        }
    return FrozenRunlist(
        report_path="fixture/runlist-report.json",
        report_sha256="a" * 64,
        base_dir="fixture",
        manifests=tuple(identities.values()),
        runlists=(),
        universe_digest="b" * 64,
    )


def _bound_analyze(rows: list[dict[str, str]], protocol, **kwargs):
    kwargs.setdefault("allow_nonconfirmatory", True)
    return analyze(rows, protocol=protocol, runlist_report=_frozen_for(rows), **kwargs)


def _protocol_with_primary_reference(method: str):
    protocol = load_runtime_protocol()
    analysis = dict(protocol.analysis)
    analysis["primary_reference"] = method
    return replace(protocol, analysis=analysis)


def _clean_record(summary, tmp_path, raw_path=None):
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    registry = method_registry_checksum(protocol)
    runlist = tmp_path / "runlist.json"
    input_path = tmp_path / "input.json"
    output_path = tmp_path / "output.csv"
    raw_path = raw_path or (tmp_path / "raw-summary.json")
    runlist.write_text('{"status":"PASS"}\n', encoding="utf-8")
    input_path.write_text("input\n", encoding="utf-8")
    output_path.write_text("output\n", encoding="utf-8")
    if not raw_path.exists():
        raw_path.write_text(json.dumps(summary, sort_keys=True), encoding="utf-8")
    def digest(path):
        return __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    return {
        "success": True,
        "pilot_gate_config_checksum": config.checksum,
        "protocol_checksum": protocol.checksum,
        "method_registry_checksum": registry,
        "runlist_report_sha256": digest(runlist),
        "runlist_report_path": str(runlist),
        "input_digests": [digest(input_path)],
        "input_paths": [str(input_path)],
        "expected_row_count": 5 * 10 * 6 * 6,
        "observed_row_count": 5 * 10 * 6 * 6,
        "blinded_summary_sha256": canonical_digest(summary),
        "output_digests": [digest(output_path)],
        "output_paths": [str(output_path)],
        "raw_summary_path": str(raw_path),
        "raw_summary_sha256": digest(raw_path),
        "artifact_base_dir": str(tmp_path),
        "evaluator_verified": True,
        "clean_commit": "b" * 40,
    }


def test_protocol_settings_are_the_only_analysis_settings():
    protocol = load_runtime_protocol()
    result = _bound_analyze(_rows(full_grid=True), protocol)

    assert result["analysis_protocol_checksum"]
    assert result["analysis_protocol_checksum"] == result["provenance"]["analysis_protocol_checksum"]
    assert result["bootstrap"] == {
        "unit": "repository",
        "samples": protocol.analysis["bootstrap_samples"],
        "seed": protocol.analysis["bootstrap_seed"],
        "interval": protocol.analysis["confidence_level"],
    }
    assert result["reportable"] is True


def test_analysis_uses_registered_primary_reference_from_protocol():
    protocol = _protocol_with_primary_reference("central_greedy")
    result = _bound_analyze(_rows(protocol=protocol, full_grid=True), protocol)

    assert result["primary"]["reference"] == "central_greedy"
    assert result["provenance"]["primary_reference"] == "central_greedy"


def test_blinded_summary_hides_method_and_status_fields():
    protocol = load_runtime_protocol()
    rows = _rows(evidence="pilot", protocol=protocol, full_grid=True)
    summary = _bound_analyze(rows, protocol)

    blinded = blind_summary(summary, protocol=protocol, commitment="registered-v1")
    serialized = __import__("json").dumps(blinded, sort_keys=True)

    assert blinded["blinded"] is True
    assert "status_counts" not in blinded
    assert "primary_reference" not in __import__("json").dumps(blinded["provenance"])
    assert not any(method in serialized for method in protocol.primary_methods + protocol.ablation_methods)
    assert not any(status in serialized for status in ("completed", "optimal", "solver_status"))
    assert blinded == blind_summary(summary, protocol=protocol, commitment="registered-v1")


def test_registered_pilot_gate_config_is_versioned_and_protocol_bound():
    config = load_pilot_gate()

    assert config.schema_version == "pilot-gate-v1"
    assert config.protocol_version == load_runtime_protocol().protocol_version
    assert config.min_pilot_repositories == 5
    assert config.variance_rule["estimator"] == "paired_repository_bootstrap"
    assert config.checksum


def test_pilot_gate_requires_pre_unblind_variance_and_clean_reproduction():
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    summary = blind_summary(
        _bound_analyze(
            _rows(
                evidence="pilot",
                protocol=protocol,
                repositories=[f"repo-{i}" for i in range(5)],
                full_grid=True,
            ),
            protocol,
        ),
        protocol=protocol,
        commitment=config.commitment,
    )
    summary["pilot_gate"] = {"config_checksum": config.checksum}

    report = validate_blinded_pilot(summary, config)

    assert report["decision"]["status"] == "BLOCKED"
    assert "clean-environment" in report["decision"]["reason"]


def test_pilot_gate_applies_registered_cohort_rule_without_unblinding(tmp_path):
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    summary = blind_summary(
        _bound_analyze(
            _rows(
                evidence="pilot",
                protocol=protocol,
                repositories=[f"repo-{i}" for i in range(5)],
                full_grid=True,
            ),
            protocol,
        ),
        protocol=protocol,
        commitment=config.commitment,
    )
    summary["pilot_gate"] = {"config_checksum": config.checksum}
    clean = _clean_record(summary, tmp_path)
    report = validate_blinded_pilot(summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary))
    assert report["decision"]["status"] == "PASS"
    assert report["decision"]["confirmatory_seed_slots"] in {6, 12}


def test_blinded_cli_rejects_confirmatory_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(analyze_script, "read_episode_rows", lambda _paths: _rows())

    result = analyze_script.main(
        [
            "--input",
            str(tmp_path / "rows.csv"),
            "--output",
            str(tmp_path / "summary.json"),
            "--pilot-blinded",
        ]
    )

    assert result == 2


def test_blinded_cli_requires_frozen_runlist(monkeypatch, tmp_path):
    input_path = tmp_path / "pilot.csv"
    input_path.write_text("placeholder", encoding="utf-8")
    output_path = tmp_path / "blinded.json"
    monkeypatch.setattr(
        analyze_script,
        "read_episode_rows",
        lambda _paths: _rows(evidence="pilot"),
    )

    result = analyze_script.main(
        [
            "--input",
            str(input_path),
            "--output",
            str(output_path),
            "--pilot-blinded",
        ]
    )

    assert result == 2
    assert not output_path.exists()


def test_unblind_requires_gate_pass_and_releases_mapping_only_afterward(tmp_path):
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    raw = _bound_analyze(
        _rows(
            evidence="pilot",
            repositories=[f"repo-{i}" for i in range(5)],
            full_grid=True,
        ),
        protocol,
    )
    blinded = blind_summary(raw, protocol=protocol, commitment=config.commitment)
    blinded["pilot_gate"] = {"config_checksum": config.checksum}
    raw["pilot_gate"] = {"config_checksum": config.checksum}
    blinded_path = tmp_path / "blinded.json"
    raw_path = tmp_path / "raw.json"
    gate_path = tmp_path / "gate.json"
    output_path = tmp_path / "unblinded.json"
    blinded_path.write_text(json.dumps(blinded), encoding="utf-8")
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    gate = validate_blinded_pilot(
        blinded,
        config,
        clean_reproduction=_clean_record(blinded, tmp_path, raw_path),
        summary_sha256=canonical_digest(blinded),
    )
    gate_path.write_text(json.dumps(gate), encoding="utf-8")

    result = unblind_pilot.main(
        [
            "--blinded-summary",
            str(blinded_path),
            "--raw-summary",
            str(raw_path),
            "--gate-report",
            str(gate_path),
            "--output",
            str(output_path),
        ]
    )

    assert result == 0
    released = json.loads(output_path.read_text(encoding="utf-8"))
    assert set(released["unblinding"]["label_to_method"].values()) == set(
        protocol.primary_methods + protocol.ablation_methods
    )

    raw_path.write_text(raw_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    tampered_output = tmp_path / "tampered-unblinded.json"
    assert (
        unblind_pilot.main(
            [
                "--blinded-summary",
                str(blinded_path),
                "--raw-summary",
                str(raw_path),
                "--gate-report",
                str(gate_path),
                "--output",
                str(tampered_output),
            ]
        )
        == 2
    )


def test_analysis_rejects_unregistered_primary_reference():
    protocol = _protocol_with_primary_reference("not_a_registered_method")

    with pytest.raises(ValueError, match="primary_reference"):
        analyze(_rows(protocol=protocol), protocol=protocol)


@pytest.mark.parametrize(
    "field",
    ("protocol_checksum", "parameters_checksum", "method_registry_checksum"),
)
def test_mixed_protocol_identity_is_rejected(field: str):
    protocol = load_runtime_protocol()
    rows = _rows()
    rows[-1][field] = "different"
    with pytest.raises(ValueError, match="mixed"):
        validate_analysis_inputs(rows, protocol)


def test_nonconfirmatory_rows_are_only_explicit_smoke():
    protocol = load_runtime_protocol()
    rows = _rows(evidence="candidate")
    with pytest.raises(ValueError, match="non-confirmatory"):
        validate_analysis_inputs(rows, protocol)
    result = analyze(rows, protocol=protocol, allow_nonconfirmatory=True)
    assert result["reportable"] is False
    assert result["primary"]["claim_supported"] is None


def test_gamma_outside_protocol_and_missing_method_cell_are_rejected():
    protocol = load_runtime_protocol()
    rows = _rows()
    rows[0]["gamma"] = "99.0"
    with pytest.raises(ValueError, match="registered"):
        validate_analysis_inputs(rows, protocol)

    rows = _rows()
    del rows[-1]
    with pytest.raises(ValueError, match="paired method cells"):
        validate_analysis_inputs(rows, protocol)


def test_invalid_ilp_exact_claim_is_rejected_but_timeout_is_counted_as_exclusion():
    protocol = load_runtime_protocol()
    rows = _rows(evidence="candidate")
    ilp = next(row for row in rows if row["method"] == "ilp")
    ilp.update(
        solver_status="timed_out",
        solver_solution_verified="true",
        solver_optimality_proven="false",
        solver_allocation_is_reportable="true",
        solver_is_exact="true",
    )
    with pytest.raises(ValueError, match="exact-reference claim"):
        validate_analysis_inputs(rows, protocol, allow_nonconfirmatory=True)

    ilp.pop("solver_is_exact")
    result = analyze(rows, protocol=protocol, allow_nonconfirmatory=True)
    assert result["exclusions"]["exact_reference"]["timeout_incumbent_not_exact"] == 1
    assert all(item["episode_count"] == 1 for item in result["optimality_gaps"])


def test_validator_does_not_mutate_input_rows():
    protocol = load_runtime_protocol()
    rows = _rows()
    original = deepcopy(rows)
    validate_analysis_inputs(rows, protocol)
    assert rows == original


def test_render_figures_exact_ilp_reference_requires_process_gone(monkeypatch, tmp_path):
    rows = [
        {
            "manifest_checksum": "episode-a",
            "gamma": "1.0",
            "seed_slot": "0",
            "repetition_index": "0",
            "method": "ilp",
            "modeled_social_cost": "100.0",
            "solver_status": "optimal",
            "solver_solution_verified": "true",
            "solver_optimality_proven": "true",
            "solver_allocation_is_reportable": "true",
            "solver_process_gone": "false",
            "termination": "completed",
        },
        {
            "manifest_checksum": "episode-a",
            "gamma": "1.0",
            "seed_slot": "0",
            "repetition_index": "0",
            "method": "pact",
            "modeled_social_cost": "80.0",
            "termination": "completed",
        },
    ]
    monkeypatch.setattr(
        render_figures,
        "_pyplot",
        lambda: pytest.fail("a non-gone CBC process must not produce an exact figure"),
    )

    assert not render_figures.optimality_gap(rows, tmp_path / "gap.pdf")
