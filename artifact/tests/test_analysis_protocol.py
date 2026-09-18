from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import hashlib
import json

import pytest

from pact_artifact.analysis import (
    analyze,
    blind_summary,
    canonical_summary_sha256,
    validate_analysis_inputs,
)
from pact_artifact.pilot_gate import load_pilot_gate, validate_blinded_pilot
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.protocol import (
    load_runtime_protocol,
    method_registry_checksum,
)
import scripts.render_figures as render_figures
import scripts.analyze as analyze_script
import scripts.unblind_pilot as unblind_pilot


def _rows(
    *,
    evidence: str = "confirmatory",
    protocol=None,
    repositories=None,
    gammas=None,
) -> list[dict[str, str]]:
    protocol = protocol or load_runtime_protocol()
    registry = method_registry_checksum(protocol)
    methods = (*protocol.primary_methods, *protocol.ablation_methods)
    rows: list[dict[str, str]] = []
    repositories = repositories or ("repo-a", "repo-b")
    gammas = gammas or (protocol.primary_gamma,)
    for index, repository in enumerate(repositories):
        episode = f"episode-{index}"
        for gamma in gammas:
            parameters = load_parameters(gamma=gamma)
            for seed_slot in protocol.seed_slots:
                for repetition_index in range(protocol.repetitions):
                    for method in methods:
                        row = {
                            "manifest_checksum": episode,
                            "episode_id": episode,
                            "repository": repository,
                            "method": method,
                            "gamma": str(gamma),
                            "seed_slot": str(seed_slot),
                            "repetition_index": str(repetition_index),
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


def _protocol_with_primary_reference(method: str):
    protocol = load_runtime_protocol()
    analysis = dict(protocol.analysis)
    analysis["primary_reference"] = method
    return replace(protocol, analysis=analysis)


def test_protocol_settings_are_the_only_analysis_settings():
    protocol = load_runtime_protocol()
    result = analyze(_rows(), protocol=protocol)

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
    result = analyze(_rows(protocol=protocol), protocol=protocol)

    assert result["primary"]["reference"] == "central_greedy"
    assert result["provenance"]["primary_reference"] == "central_greedy"


def test_blinded_summary_hides_method_and_status_fields():
    protocol = load_runtime_protocol()
    summary = analyze(_rows(evidence="pilot"), protocol=protocol, allow_nonconfirmatory=True)

    blinded = blind_summary(summary, protocol=protocol)
    serialized = __import__("json").dumps(blinded, sort_keys=True)

    assert blinded["blinded"] is True
    assert "status_counts" not in blinded
    assert "primary_reference" not in __import__("json").dumps(blinded["provenance"])
    assert not any(method in serialized for method in protocol.primary_methods + protocol.ablation_methods)
    assert not any(status in serialized for status in ("completed", "optimal", "solver_status"))
    assert "mean_relative_difference" not in serialized
    assert "treatment_label" not in serialized
    assert blinded == blind_summary(summary, protocol=protocol)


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
        analyze(
            _rows(evidence="pilot", protocol=protocol, repositories=[f"repo-{i}" for i in range(5)]),
            protocol=protocol,
            allow_nonconfirmatory=True,
        ),
        protocol=protocol,
    )
    summary["pilot_gate"] = {"config_checksum": config.checksum}

    report = validate_blinded_pilot(summary, config)

    assert report["decision"]["status"] == "BLOCKED"
    assert "clean-environment" in report["decision"]["reason"]


def test_pilot_gate_applies_registered_cohort_rule_without_unblinding():
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    summary = blind_summary(
        analyze(
            _rows(evidence="pilot", protocol=protocol, repositories=[f"repo-{i}" for i in range(5)]),
            protocol=protocol,
            allow_nonconfirmatory=True,
        ),
        protocol=protocol,
    )
    summary["pilot_gate"] = {"config_checksum": config.checksum}

    report = validate_blinded_pilot(
        summary,
        config,
        conservative_power=0.85,
        stochastic_mc_fraction=0.10,
        clean_reproduction={
            "success": True,
            "pilot_gate_config_checksum": config.checksum,
        },
    )

    assert report["decision"] == {
        "status": "PASS",
        "confirmatory_repositories": 20,
        "confirmatory_seed_slots": 6,
        "expanded_for_power": False,
        "expanded_for_stochastic_error": False,
    }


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


def test_blinded_cli_writes_only_blinded_artifact(monkeypatch, tmp_path):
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

    assert result == 0
    serialized = output_path.read_text(encoding="utf-8")
    assert not any(method in serialized for method in load_runtime_protocol().primary_methods)
    assert json.loads(serialized)["blinded"] is True
    assert analyze_script.main(
        [
            "--input", str(input_path),
            "--output", str(output_path),
            "--pilot-blinded",
        ]
    ) == 2


def test_unblind_requires_gate_pass_and_exact_raw_source_binding(tmp_path):
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    raw = analyze(_rows(evidence="pilot"), protocol=protocol, allow_nonconfirmatory=True)
    blinded = blind_summary(raw, protocol=protocol)
    blinded["pilot_gate"] = {"config_checksum": config.checksum}
    blinded_path = tmp_path / "blinded.json"
    raw_path = tmp_path / "raw.json"
    gate_path = tmp_path / "gate.json"
    output_path = tmp_path / "unblinded.json"
    blinded_path.write_text(json.dumps(blinded), encoding="utf-8")
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    gate_path.write_text(
        json.dumps(
            {
                "decision": {"status": "PASS"},
                "pilot_gate_config_checksum": config.checksum,
                "blinded_summary_sha256": hashlib.sha256(blinded_path.read_bytes()).hexdigest(),
                "source_summary_sha256": canonical_summary_sha256(raw),
            }
        ),
        encoding="utf-8",
    )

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
    assert released["unblinding"]["source_summary_sha256"] == canonical_summary_sha256(raw)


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


def test_missing_whole_repetition_cell_is_rejected():
    protocol = load_runtime_protocol()
    rows = [
        row
        for row in _rows(protocol=protocol)
        if not (
            row["manifest_checksum"] == "episode-0"
            and row["seed_slot"] == "0"
            and row["repetition_index"] == "5"
        )
    ]

    with pytest.raises(ValueError, match="runtime cell coverage incomplete"):
        validate_analysis_inputs(rows, protocol)


def test_registered_gamma_sweep_uses_one_parameters_checksum_per_gamma():
    protocol = load_runtime_protocol()
    rows = _rows(protocol=protocol, gammas=(0.25, 1.0))

    validate_analysis_inputs(rows, protocol)
    result = analyze(rows, protocol=protocol, gamma=0.25)

    assert result["gamma"] == 0.25
    assert result["provenance"]["parameters_checksums"] == [
        load_parameters(gamma=0.25).checksum
    ]


def test_invalid_ilp_exact_claim_is_rejected_but_timeout_is_counted_as_exclusion():
    protocol = load_runtime_protocol()
    rows = _rows()
    ilp = next(row for row in rows if row["method"] == "ilp")
    ilp.update(
        solver_status="timed_out",
        solver_solution_verified="true",
        solver_optimality_proven="false",
        solver_allocation_is_reportable="true",
        solver_is_exact="true",
    )
    with pytest.raises(ValueError, match="exact-reference claim"):
        validate_analysis_inputs(rows, protocol)

    ilp.pop("solver_is_exact")
    result = analyze(rows, protocol=protocol)
    assert result["exclusions"]["exact_reference"]["timeout_incumbent_not_exact"] == 1
    expected_exact_cells = (
        len(protocol.seed_slots) * protocol.repetitions * 2 - 1
    )
    assert all(
        item["episode_count"] == expected_exact_cells
        for item in result["optimality_gaps"]
    )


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
