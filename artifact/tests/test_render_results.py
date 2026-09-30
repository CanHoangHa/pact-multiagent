from __future__ import annotations

from scripts.render_results import render


def test_ablation_summary_renders_only_four_pact_contrasts() -> None:
    methods = (
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    )
    summary = {
        "analysis_scope": "ABLATION",
        "evidence_classes": ["confirmatory"],
        "reportable": True,
        "analysis_protocol_checksum": "a" * 64,
        "provenance": {
            "analysis_protocol_checksum": "a" * 64,
            "protocol_checksum": "b" * 64,
            "method_registry_checksum": "c" * 64,
        },
        "ablations": [
            {
                "method": method,
                "reference": "pact",
                "mean_relative_difference": 0.1,
                "ci_low": 0.0,
                "ci_high": 0.2,
                "episode_count": 10,
            }
            for method in methods
        ],
    }

    rendered = render(summary)

    assert "RQ3: relative cost difference versus deterministic PACT" in rendered
    assert "IndependentChoice" not in rendered
    assert "RQ2: relative gap to exact ILP" not in rendered
    for method in methods:
        assert method.replace("_", "\\_") in rendered


def _ablation_summary(scope: str, methods: tuple[str, ...]) -> dict:
    exploratory = scope == "LOG_LINEAR_EXPLORATORY"
    return {
        "analysis_scope": scope,
        "analysis_classification": (
            "exploratory" if exploratory else "confirmatory"
        ),
        "inference_class": (
            "exploratory_sensitivity" if exploratory else "confirmatory"
        ),
        "evidence_classes": ["confirmatory"],
        "reportable": not exploratory,
        "analysis_protocol_checksum": "a" * 64,
        "provenance": {
            "analysis_protocol_checksum": "a" * 64,
            "protocol_checksum": "b" * 64,
            "method_registry_checksum": "c" * 64,
        },
        "ablations": [
            {
                "method": method,
                "reference": "pact",
                "mean_relative_difference": 0.1,
                "ci_low": 0.0,
                "ci_high": 0.2,
                "episode_count": 10,
            }
            for method in methods
        ],
    }


def test_ablation_core_renders_three_contrasts() -> None:
    methods = (
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
    )

    rendered = render(_ablation_summary("ABLATION_CORE", methods))

    assert "RQ3 core" in rendered
    assert "pact\\_log\\_linear" not in rendered


def test_log_linear_renders_as_exploratory_sensitivity() -> None:
    rendered = render(
        _ablation_summary("LOG_LINEAR_EXPLORATORY", ("pact_log_linear",))
    )

    assert "Exploratory sensitivity" in rendered
    assert "pact\\_log\\_linear" in rendered
    assert "% NON-REPORTABLE EXPLORATORY SENSITIVITY OUTPUT" in rendered
    assert "NON-CONFIRMATORY SMOKE" not in rendered
