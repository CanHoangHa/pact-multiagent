from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from pact_artifact.analysis import (
    _exact_reference_reason,
    _analysis_protocol_checksum,
    analyze,
    validate_analysis_inputs,
)
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.protocol import (
    iter_protocol_cells,
    load_runtime_protocol,
    method_registry_checksum,
)
import scripts.render_figures as render_figures
import scripts.analyze as analyze_script


def _rows(
    *,
    evidence: str = "confirmatory",
    protocol=None,
    repositories=None,
    gammas=None,
) -> list[dict[str, str]]:
    protocol = protocol or load_runtime_protocol()
    registry = method_registry_checksum(protocol)
    rows: list[dict[str, str]] = []
    repositories = repositories or ("repo-a", "repo-b")
    gammas = gammas or (protocol.primary_gamma,)
    for index, repository in enumerate(repositories):
        episode = f"episode-{index}"
        for cell in iter_protocol_cells(protocol, episode):
            if cell.gamma not in gammas:
                continue
            parameters = load_parameters(gamma=cell.gamma)
            row = {
                "manifest_checksum": episode,
                "episode_id": episode,
                "repository": repository,
                "method": cell.method_id,
                "gamma": str(cell.gamma),
                "seed_slot": str(cell.seed_slot),
                "repetition_index": str(cell.repetition_index),
                "runtime_protocol_version": protocol.protocol_version,
                "protocol_checksum": protocol.checksum,
                "parameters_checksum": parameters.checksum,
                "parameters_file_checksum": parameters.file_checksum,
                "method_registry_checksum": registry,
                "modeled_social_cost": (
                    "80.0" if cell.method_id == "pact" else "100.0"
                ),
                "termination": "completed",
                "evidence_class": evidence,
            }
            if cell.method_id == "ilp":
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


def test_analysis_checksum_serializes_nested_frozen_protocol_mappings():
    checksum = _analysis_protocol_checksum(
        load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    )

    assert len(checksum) == 64


def test_v5_cell_rejects_mixed_locked_provenance_identity():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _rows(protocol=protocol)
    locked_identity = {
        "cell_plan_id": "primary-v5",
        "cell_plan_family": "primary_gamma",
        "cell_plan_checksum": "a" * 64,
        "bundle_checksum": "b" * 64,
        "manifest_list_checksum": "c" * 64,
        "bundle_generation_revision": "bundle-r1",
        "execution_revision": "execution-r1",
        "repo_tree_checksum": "d" * 64,
        "analysis_revision": "analysis-r1",
        "execution_image": "image-r1",
        "package_lock_checksum": "e" * 64,
        "package_set_checksum": "f" * 64,
        "python_version": "3.14.4",
        "solver_identity_checksum": "0" * 64,
    }
    for item in rows:
        item.update(locked_identity)

    first = rows[0]
    same_cell = next(
        item
        for item in rows[1:]
        if all(item[key] == first[key] for key in ("manifest_checksum", "gamma", "seed_slot", "repetition_index"))
        and item["method"] != first["method"]
    )
    same_cell["execution_revision"] = "execution-r2"

    with pytest.raises(ValueError, match="locked provenance identity"):
        validate_analysis_inputs(rows, protocol)


def test_analysis_uses_registered_primary_reference_from_protocol():
    protocol = _protocol_with_primary_reference("central_greedy")
    result = analyze(_rows(protocol=protocol), protocol=protocol)

    assert result["primary"]["reference"] == "central_greedy"
    assert result["provenance"]["primary_reference"] == "central_greedy"


def test_legacy_blinded_analysis_entry_point_fails_closed(tmp_path, capsys):
    result = analyze_script.main(
        [
            "--input",
            str(tmp_path / "rows.csv"),
            "--pilot-blinded",
        ]
    )

    assert result == 2
    assert "pilot_summary" in capsys.readouterr().err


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


def test_v3_accepts_one_ilp_row_per_episode_and_reuses_it_as_reference():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v3.yaml")
    rows = _rows(protocol=protocol)

    validate_analysis_inputs(rows, protocol)
    result = analyze(rows, protocol=protocol)

    assert len([row for row in rows if row["method"] == "ilp"]) == 2
    assert all(item["episode_count"] == 2 * 6 * 6 for item in result["optimality_gaps"])


def test_v3_rejects_repeated_ilp_cell_and_missing_stochastic_cell():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v3.yaml")
    rows = _rows(protocol=protocol)
    ilp = next(row for row in rows if row["method"] == "ilp")
    repeated = dict(ilp, seed_slot="1")

    with pytest.raises(ValueError, match="paired method cells"):
        validate_analysis_inputs([*rows, repeated], protocol)

    missing = [
        row
        for row in rows
        if not (
            row["manifest_checksum"] == "episode-0"
            and row["method"] == "pact"
            and row["seed_slot"] == "0"
            and row["repetition_index"] == "5"
        )
    ]
    with pytest.raises(ValueError, match="paired method cells"):
        validate_analysis_inputs(missing, protocol)


@pytest.mark.parametrize(
    "protocol_path",
    (
        "artifact/configs/runtime_protocol_v3.yaml",
        "artifact/configs/runtime_protocol_v4.yaml",
    ),
)
def test_v3_v4_keep_historical_episode_weighting(protocol_path):
    protocol = load_runtime_protocol(protocol_path)
    rows = _rows(protocol=protocol, repositories=("repo-a", "repo-a", "repo-b"))
    for row in rows:
        if row["method"] != "pact" or row["manifest_checksum"] != "episode-0":
            continue
        if row["seed_slot"] == "0" and row["repetition_index"] == "0":
            row["modeled_social_cost"] = "50.0"
        else:
            row["termination"] = "failed"

    result = analyze(rows, protocol=protocol)
    repo_a = (-0.5 - (0.2 * 36)) / 37
    assert result["primary"]["episode_count"] == 73
    assert result["primary"]["mean_relative_difference"] == pytest.approx(
        (repo_a - 0.2) / 2
    )


@pytest.mark.parametrize(
    "protocol_path",
    (
        "artifact/configs/runtime_protocol_v3.yaml",
        "artifact/configs/runtime_protocol_v4.yaml",
    ),
)
def test_v3_v4_timeout_incumbent_uses_historical_exclusion_key(protocol_path):
    protocol = load_runtime_protocol(protocol_path)
    rows = _rows(protocol=protocol)
    ilp = next(row for row in rows if row["method"] == "ilp")
    ilp.update(
        solver_status="timed_out",
        solver_solution_verified="true",
        solver_optimality_proven="false",
        solver_allocation_is_reportable="true",
    )

    result = analyze(rows, protocol=protocol)

    assert result["exclusions"]["exact_reference"] == {
        "timeout_incumbent_not_exact": 1
    }


def test_v5_timeout_is_not_reclassified_as_budgeted_exact_exclusion():
    exact = {
        "method": "ilp",
        "runtime_protocol_version": "runtime-confirmatory-v5",
        "protocol_checksum": "a" * 64,
        "task_count": "16",
        "solver_status": "optimal",
        "solver_solution_verified": "true",
        "solver_optimality_proven": "true",
        "solver_allocation_is_reportable": "true",
        "solver_process_gone": "true",
    }
    assert _exact_reference_reason(exact) is None
    assert _exact_reference_reason({**exact, "task_count": "17"}) == (
        "budgeted_n_gt_16_not_exact"
    )
    assert _exact_reference_reason(
        {
            **exact,
            "task_count": "32",
            "solver_status": "timed_out",
            "solver_optimality_proven": "false",
        }
    ) == "timeout_incumbent_not_exact"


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
