from __future__ import annotations

import pytest

from pact_artifact.established_baseline_analysis import (
    analyze_established_baseline_rows,
)


def _rows():
    rows = []
    repositories = {"ep-1": "repo-a", "ep-2": "repo-b"}
    costs = {"pact": 10.0, "alns": 12.0, "dgls": 9.0}
    for manifest_id, repository in repositories.items():
        for slot in (0, 2, 4):
            for repetition in (0, 1):
                for method, cost in costs.items():
                    rows.append(
                        {
                            "manifest_id": manifest_id,
                            "repository": repository,
                            "method": method,
                            "gamma": 1.0,
                            "seed_slot": slot,
                            "repetition_index": repetition,
                            "modeled_social_cost": cost,
                            "termination": "completed",
                        }
                    )
    return rows


def test_exploratory_analysis_collapses_controls_then_bootstraps_repositories():
    report = analyze_established_baseline_rows(
        _rows(),
        expected_manifest_ids=("ep-1", "ep-2"),
        bootstrap_samples=100,
        bootstrap_seed=7,
        confidence_level=0.95,
        expected_gamma=1.0,
    )

    assert report["reportable_as_confirmatory"] is False
    assert report["cell_count"] == 36
    by_method = {item["method"]: item for item in report["contrasts"]}
    assert by_method["alns"]["mean_relative_difference"] == pytest.approx(0.2)
    assert by_method["dgls"]["mean_relative_difference"] == pytest.approx(-0.1)
    assert all(item["repository_count"] == 2 for item in report["contrasts"])


def test_exploratory_analysis_refuses_missing_pair_instead_of_dropping_it():
    rows = _rows()
    rows.pop()

    with pytest.raises(ValueError, match="paired methods are incomplete"):
        analyze_established_baseline_rows(
            rows,
            expected_manifest_ids=("ep-1", "ep-2"),
            bootstrap_samples=100,
            bootstrap_seed=7,
            confidence_level=0.95,
            expected_gamma=1.0,
        )


def test_exploratory_analysis_refuses_unregistered_controls():
    rows = _rows()
    rows[0]["seed_slot"] = 1

    with pytest.raises(ValueError, match="outside frozen controls"):
        analyze_established_baseline_rows(
            rows,
            expected_manifest_ids=("ep-1", "ep-2"),
            bootstrap_samples=100,
            bootstrap_seed=7,
            confidence_level=0.95,
            expected_gamma=1.0,
        )
