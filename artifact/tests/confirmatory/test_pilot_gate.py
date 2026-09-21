from __future__ import annotations

import json
import pytest

from pact_artifact.data.confirmatory.pilot_gate import (
    PilotGateError,
    evaluate_pilot_gate,
    main,
)


def _decision() -> dict:
    return {
        "schema": "pact.static-allocation-data-protocol/v1",
        "repository_protocol": {
            "pilot_repositories": 5,
            "initial_confirmatory_repositories": 20,
            "maximum_confirmatory_repositories": 40,
        },
        "episode_protocol": {"activation_seeds": [1, 2, 3, 4, 5, 6]},
        "power_protocol": {
            "target_power": 0.8,
            "monte_carlo_error_ratio_threshold": 0.2,
            "maximum_activation_seeds": 12,
        },
    }


def test_pilot_gate_applies_each_expansion_rule_once():
    result = evaluate_pilot_gate(
        _decision(),
        {
            "schema": "pact.method-blinded-pilot-summary/v1",
            "method_blinded": True,
            "pilot_repository_count": 5,
            "estimated_power_at_initial_repositories": 0.79,
            "monte_carlo_error_to_between_repository_variation": 0.21,
            "source_report_sha256": "a" * 64,
        },
    )

    assert result["confirmatory_repositories"] == 40
    assert result["activation_seed_count"] == 12
    assert result["repository_expansion_triggered"] is True
    assert result["seed_expansion_triggered"] is True


def test_pilot_gate_keeps_initial_design_at_thresholds():
    result = evaluate_pilot_gate(
        _decision(),
        {
            "schema": "pact.method-blinded-pilot-summary/v1",
            "method_blinded": True,
            "pilot_repository_count": 5,
            "estimated_power_at_initial_repositories": 0.8,
            "monte_carlo_error_to_between_repository_variation": 0.2,
            "source_report_sha256": "a" * 64,
        },
    )

    assert result["confirmatory_repositories"] == 20
    assert result["activation_seed_count"] == 6


def test_pilot_gate_rejects_unblinded_method_result():
    with pytest.raises(PilotGateError, match="forbidden unblinded"):
        evaluate_pilot_gate(
            _decision(),
            {
                "schema": "pact.method-blinded-pilot-summary/v1",
                "method_blinded": True,
                "pilot_repository_count": 5,
                "estimated_power_at_initial_repositories": 0.7,
                "monte_carlo_error_to_between_repository_variation": 0.1,
                "source_report_sha256": "a" * 64,
                "winner": "PACT",
            },
        )


def test_pilot_gate_cli_binds_inputs_and_refuses_overwrite(tmp_path):
    decision_path = tmp_path / "decision.json"
    summary_path = tmp_path / "summary.json"
    output_path = tmp_path / "gate.json"
    decision_path.write_text(json.dumps(_decision()), encoding="utf-8")
    summary_path.write_text(
        json.dumps({
            "schema": "pact.method-blinded-pilot-summary/v1",
            "method_blinded": True,
            "pilot_repository_count": 5,
            "estimated_power_at_initial_repositories": 0.8,
            "monte_carlo_error_to_between_repository_variation": 0.2,
            "source_report_sha256": "a" * 64,
        }),
        encoding="utf-8",
    )
    argv = [
        "--decision-record", str(decision_path),
        "--summary", str(summary_path),
        "--output", str(output_path),
    ]
    assert main(argv) == 0
    result = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(result["input_bindings"]["method_blinded_summary_sha256"]) == 64
    assert len(result["input_bindings"]["decision_semantic_sha256"]) == 64
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        main(argv)
