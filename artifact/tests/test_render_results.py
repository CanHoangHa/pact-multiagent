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
