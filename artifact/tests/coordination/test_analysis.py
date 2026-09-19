from __future__ import annotations

import pytest

from pact_artifact.analysis import _exact_reference_reason, _repository_effects, analyze


def row(manifest: str, repository: str, method: str, cost: float, **overrides):
    payload = {
        "manifest_checksum": manifest,
        "repository": repository,
        "method": method,
        "gamma": "1.0",
        "modeled_social_cost": str(cost),
        "termination": "completed",
        "solver_status": "",
        "evidence_class": "confirmatory",
    }
    payload.update({key: str(value) for key, value in overrides.items()})
    return payload


def paired_rows():
    rows = []
    for manifest, repository, baseline, pact in (
        ("a", "repo-a", 100.0, 80.0),
        ("b", "repo-a", 200.0, 180.0),
        ("c", "repo-b", 100.0, 70.0),
    ):
        rows.extend(
            [
                row(manifest, repository, "independent_choice", baseline),
                row(manifest, repository, "fixed_order_greedy", baseline - 5),
                row(manifest, repository, "conflict_aware_greedy", baseline - 8),
                row(manifest, repository, "central_greedy", baseline - 10),
                row(manifest, repository, "pact", pact),
            ]
        )
    return rows


def test_primary_estimand_averages_within_repository_then_weights_repositories_equally():
    result = analyze(paired_rows(), bootstrap_samples=500, seed=7)
    # repo-a mean = (-20% -10%)/2 = -15%; repo-b = -30%; equal-repo mean = -22.5%.
    assert result["primary"]["mean_relative_difference"] == pytest.approx(-0.225)
    assert result["primary"]["repository_count"] == 2
    assert result["primary"]["episode_count"] == 3


def test_secondary_family_receives_holm_adjustments():
    result = analyze(paired_rows(), bootstrap_samples=500, seed=7)
    assert len(result["secondary"]) == 3
    assert all(item["holm_adjusted_p"] is not None for item in result["secondary"])


def test_nonconfirmatory_rows_are_refused_unless_explicitly_smoke_testing():
    rows = paired_rows()
    for item in rows:
        item["evidence_class"] = "builder_smoke"
    with pytest.raises(ValueError, match="non-confirmatory"):
        analyze(rows, bootstrap_samples=100)
    result = analyze(rows, bootstrap_samples=100, allow_nonconfirmatory=True)
    assert result["evidence_classes"] == ["builder_smoke"]
    assert result["primary"]["decision_status"] == "not_evaluated_nonconfirmatory"
    assert result["primary"]["claim_supported"] is None


def test_zero_baseline_cost_is_counted_and_never_divided_by_zero():
    rows = paired_rows() + [
        row("zero", "repo-c", "independent_choice", 0.0),
        row("zero", "repo-c", "pact", 0.0),
    ]
    result = analyze(rows, bootstrap_samples=100)
    assert result["primary"]["zero_reference_episodes"] == 1


def test_rq2_optimality_gap_uses_only_exact_ilp_rows():
    rows = paired_rows()
    rows.extend(
        [
            row("a", "repo-a", "ilp", 50.0, solver_status="optimal"),
            row("b", "repo-a", "ilp", 90.0, solver_status="timed_out"),
            row("c", "repo-b", "ilp", 50.0, solver_status="optimal"),
        ]
    )
    result = analyze(rows, bootstrap_samples=100, seed=9)
    pact = next(item for item in result["optimality_gaps"] if item["method"] == "pact")
    # Eligible episodes: a = 60%, c = 40%; the timed-out b row is excluded.
    assert pact["episode_count"] == 2
    assert pact["repository_count"] == 2
    assert pact["mean_relative_difference"] == pytest.approx(0.5)


def test_rq3_ablations_are_paired_to_deterministic_pact_without_holm_claims():
    rows = paired_rows()
    for manifest, repository, cost in (
        ("a", "repo-a", 88.0),
        ("b", "repo-a", 198.0),
        ("c", "repo-b", 77.0),
    ):
        rows.append(row(manifest, repository, "pact_no_prices", cost))
    result = analyze(rows, bootstrap_samples=100, seed=11)
    no_prices = next(
        item for item in result["ablations"] if item["method"] == "pact_no_prices"
    )
    # repo-a: mean(10%, 10%) = 10%; repo-b: 10%; equal repository mean = 10%.
    assert no_prices["mean_relative_difference"] == pytest.approx(0.1)
    assert no_prices["holm_adjusted_p"] is None


def test_log_linear_fixed_budget_outcome_is_not_discarded_as_nonconverged():
    rows = paired_rows()
    rows.extend(
        [
            row(
                "a",
                "repo-a",
                "pact_log_linear",
                84.0,
                termination="budget_exhausted",
            ),
            row(
                "b",
                "repo-a",
                "pact_log_linear",
                189.0,
                termination="budget_exhausted",
            ),
            row(
                "c",
                "repo-b",
                "pact_log_linear",
                73.5,
                termination="budget_exhausted",
            ),
        ]
    )
    result = analyze(rows, bootstrap_samples=100, seed=13)
    log_linear = next(
        item for item in result["ablations"] if item["method"] == "pact_log_linear"
    )
    assert log_linear["episode_count"] == 3
    assert log_linear["mean_relative_difference"] == pytest.approx(0.05)


def test_protocol_bound_exact_reference_requires_n_le_16():
    exact = row(
        "small",
        "repo-a",
        "ilp",
        10.0,
        protocol_checksum="a" * 64,
        task_count=16,
        solver_status="optimal",
        solver_solution_verified=True,
        solver_optimality_proven=True,
        solver_allocation_is_reportable=True,
        solver_process_gone=True,
    )
    budgeted = dict(exact, manifest_checksum="large", task_count="32")
    assert _exact_reference_reason(exact) is None
    assert _exact_reference_reason(budgeted) == "budgeted_n_gt_16_not_exact"


def test_effects_collapse_each_manifest_before_repository_aggregation():
    rows = [
        row("m1", "repo-a", "independent_choice", 100, seed_slot=0, repetition_index=0),
        row("m1", "repo-a", "pact", 50, seed_slot=0, repetition_index=0),
        row("m1", "repo-a", "independent_choice", 100, seed_slot=1, repetition_index=0),
        row("m1", "repo-a", "pact", 100, seed_slot=1, repetition_index=0),
        row("m2", "repo-a", "independent_choice", 100, seed_slot=0, repetition_index=0),
        row("m2", "repo-a", "pact", 100, seed_slot=0, repetition_index=0),
    ]
    effects, episode_count, _ = _repository_effects(
        rows, "independent_choice"
    )
    # m1 collapses to -25%; m2 to 0%; repository effect is their equal mean.
    assert effects["repo-a"] == pytest.approx(-0.125)
    assert episode_count == 3
