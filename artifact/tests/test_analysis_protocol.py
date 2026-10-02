from __future__ import annotations

from copy import deepcopy
import csv
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

from pact_artifact.analysis import (
    LockedAnalysisCells,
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
from pact_artifact.coordination.evaluator import exact_reference_exclusion_reason
import scripts.render_figures as render_figures
import scripts.render_results as render_results
import scripts.render_manuscript as render_manuscript
import scripts.analyze as analyze_script
import scripts.reproduce_results as reproduce_results
import scripts.validate_analysis_protocol as validate_protocol
import scripts.validate_pact_references as validate_pact_references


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
                    solver_process_gone="true",
                )
            rows.append(row)
    return rows


def _protocol_with_primary_reference(method: str):
    protocol = load_runtime_protocol()
    analysis = dict(protocol.analysis)
    analysis["primary_reference"] = method
    return replace(protocol, analysis=analysis)


def _bind_v5_identity(rows: list[dict[str, str]]) -> None:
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
    for row in rows:
        row.update(locked_identity)


def _v5_family_rows(
    methods: tuple[str, ...], *, family: str
) -> list[dict[str, str]]:
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = [row for row in _rows(protocol=protocol) if row["method"] in methods]
    _bind_v5_identity(rows)
    for row in rows:
        row.update(
            cell_plan_id=f"{family}-v5",
            cell_plan_family=family,
            cell_plan_checksum=("1" if family == "primary_ablation_core" else "2")
            * 64,
        )
    return rows


def _write_selection_package(tmp_path, rows: list[dict[str, str]]):
    selection_root = tmp_path / "selection"
    selection_root.mkdir()
    identity = "9" * 64
    selected = {
        (row["episode_id"], row["manifest_checksum"]): row for row in rows
    }
    manifest_rows = [
        {
            "episode_id": episode_id,
            "manifest_checksum": checksum,
            "selection_identity_sha256": identity,
        }
        for episode_id, checksum in sorted(selected)
    ]
    manifest_path = selection_root / "selection_manifest.jsonl"
    manifest_path.write_text(
        "".join(json.dumps(item, sort_keys=True) + "\n" for item in manifest_rows),
        encoding="utf-8",
    )
    repositories = {
        row["repository"]: 1 for row in selected.values()
    }
    report_path = selection_root / "selection_report.json"
    report_path.write_text(
        json.dumps(
            {
                "selection_identity_sha256": identity,
                "coverage": {
                    "repositories": repositories,
                    "N": {"4": len(selected)},
                    "interaction_control_class": {"control": len(selected)},
                },
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    files = []
    for path in (manifest_path, report_path):
        files.append(
            {
                "path": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    lock_path = selection_root / "selection_lock.json"
    lock_path.write_text(
        json.dumps(
            {
                "schema": "pact.log-linear-selection-lock/v1",
                "status": "LOCKED_PRE_OUTCOME",
                "selection_identity_sha256": identity,
                "files": files,
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    lock_checksum = hashlib.sha256(lock_path.read_bytes()).hexdigest()
    for row in rows:
        row["selection_identity_sha256"] = identity
        row["selection_lock_checksum"] = lock_checksum
    return selection_root, identity, lock_checksum


def _log_linear_rows(protocol) -> list[dict[str, str]]:
    rows = [
        row
        for row in _rows(protocol=protocol)
        if row["method"] in {"pact", "pact_log_linear"}
        and int(row["seed_slot"]) in {0, 2, 4}
        and int(row["repetition_index"]) in {0, 1}
    ]
    _bind_v5_identity(rows)
    for row in rows:
        row.update(
            cell_plan_family="log_linear_exploratory",
            inference_class="exploratory_sensitivity",
            interaction_density="0.1",
            task_count="4",
            normalized_realized_exposure="0.0",
            activation_count="1",
            decisions="1",
        )
    return rows


def _locked_analysis_cells(rows: list[dict[str, str]]):
    cells = {
        (
            row["manifest_checksum"],
            float(row["gamma"]),
            int(row["seed_slot"]),
            int(row["repetition_index"]),
            row["method"],
        ): (
            row["cell_plan_id"],
            row["cell_plan_family"],
            row["cell_plan_checksum"],
        )
        for row in rows
    }
    return LockedAnalysisCells(
        cells=cells,
        protocol_checksums=frozenset({rows[0]["protocol_checksum"]}),
        protocol_versions=frozenset({rows[0]["runtime_protocol_version"]}),
        method_registry_checksums=frozenset(
            {rows[0]["method_registry_checksum"]}
        ),
        parameters_checksums=frozenset(
            row["parameters_checksum"] for row in rows
        ),
        partitions=frozenset({"confirmatory"}),
        evidence_classes=frozenset({"confirmatory"}),
        manifest_index_checksums=frozenset({"3" * 64}),
        manifest_list_checksums=frozenset(
            {rows[0]["manifest_list_checksum"]}
        ),
        release_bindings=frozenset(
            {("release-v5-shard-01", "confirmatory-v5/shard-01")}
        ),
    )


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
    _bind_v5_identity(rows)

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


def test_v5_solver_identity_differs_across_methods_but_not_within_method():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _rows(protocol=protocol)
    _bind_v5_identity(rows)
    for row in rows:
        if row["method"] == "ilp":
            row["solver_identity_checksum"] = "1" * 64

    validate_analysis_inputs(rows, protocol)

    second_ilp = [row for row in rows if row["method"] == "ilp"][1]
    second_ilp["solver_identity_checksum"] = "2" * 64
    with pytest.raises(ValueError, match="mixed solver identity for method 'ilp'"):
        validate_analysis_inputs(rows, protocol)


def test_canonical_primary_reproduction_explicitly_uses_primary_scope(
    tmp_path, monkeypatch
):
    protocol_path = "artifact/configs/runtime_protocol_v5.yaml"
    protocol = load_runtime_protocol(protocol_path)
    rows = [
        row for row in _rows(protocol=protocol) if row["method"] in protocol.primary_methods
    ]
    _bind_v5_identity(rows)
    input_path = tmp_path / "primary.csv"
    fieldnames = sorted({key for row in rows for key in row})
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary_path = tmp_path / "summary.json"
    commands: list[list[str]] = []

    def run(arguments: list[str]) -> int:
        commands.append(arguments)
        if arguments[1].endswith("artifact/scripts/analyze.py"):
            scope = arguments[arguments.index("--analysis-scope") + 1]
            if scope == "PRIMARY":
                return analyze_script.main(arguments[2:])
        return 0

    monkeypatch.setattr(reproduce_results, "_run", run)
    result = reproduce_results.main(
        [
            "--input",
            str(input_path),
            "--protocol",
            protocol_path,
            "--analysis-scope",
            "PRIMARY",
            "--summary",
            str(summary_path),
            "--table",
            str(tmp_path / "results.tex"),
            "--figures",
            str(tmp_path / "figures"),
            "--generated-dir",
            str(tmp_path / "generated"),
        ]
    )

    assert result == 0
    assert commands[0][commands[0].index("--analysis-scope") + 1] == "PRIMARY"
    figure_command = next(
        command
        for command in commands
        if "artifact/scripts/render_figures.py" in command
    )
    assert figure_command[figure_command.index("--protocol") + 1] == protocol_path
    assert figure_command[figure_command.index("--summary") + 1] == str(summary_path)
    assert figure_command[figure_command.index("--analysis-scope") + 1] == "PRIMARY"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["analysis_scope"] == "PRIMARY"
    assert summary["provenance"]["observed_methods"] == sorted(
        protocol.primary_methods
    )


def test_reproduction_analyzes_both_production_ablation_families_before_rendering(
    tmp_path, monkeypatch
):
    protocol_path = "artifact/configs/runtime_protocol_v5.yaml"
    protocol = load_runtime_protocol(protocol_path)

    def write(name: str, rows: list[dict[str, str]]):
        path = tmp_path / name
        fieldnames = sorted({key for row in rows for key in row})
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return path

    primary_rows = [
        row
        for row in _rows(protocol=protocol)
        if row["method"] in protocol.primary_methods
    ]
    _bind_v5_identity(primary_rows)
    primary = write("primary.csv", primary_rows)
    core = write(
        "core.csv",
        _v5_family_rows(
            (
                "pact",
                "pact_no_prices",
                "pact_congestion_only",
                "pact_conflict_only",
            ),
            family="primary_ablation_core",
        ),
    )
    log_linear = write(
        "log-linear.csv",
        _v5_family_rows(
            ("pact", "pact_log_linear"), family="log_linear_exploratory"
        ),
    )
    commands: list[list[str]] = []

    def run(arguments: list[str]) -> int:
        commands.append(arguments)
        if arguments[1].endswith("artifact/scripts/analyze.py"):
            scope = arguments[arguments.index("--analysis-scope") + 1]
            if scope == "PRIMARY":
                return analyze_script.main(arguments[2:])
        return 0

    monkeypatch.setattr(reproduce_results, "_run", run)
    result = reproduce_results.main(
        [
            "--input",
            str(primary),
            "--core-ablation-input",
            str(core),
            "--log-linear-input",
            str(log_linear),
            "--log-linear-lock",
            str(tmp_path / "log-linear-lock.json"),
            "--workload-archive",
            str(tmp_path / "workload.zip"),
            "--protocol",
            protocol_path,
            "--analysis-scope",
            "PRIMARY",
            "--summary",
            str(tmp_path / "primary.json"),
            "--core-ablation-summary",
            str(tmp_path / "core.json"),
            "--log-linear-summary",
            str(tmp_path / "log-linear.json"),
            "--table",
            str(tmp_path / "primary.tex"),
            "--ablation-table",
            str(tmp_path / "ablation.tex"),
            "--figures",
            str(tmp_path / "figures"),
            "--generated-dir",
            str(tmp_path / "generated"),
        ]
    )

    assert result == 0
    analyze_commands = [
        command
        for command in commands
        if "artifact/scripts/analyze.py" in command
    ]
    assert [
        command[command.index("--analysis-scope") + 1]
        for command in analyze_commands
    ] == ["PRIMARY", "CORE_ABLATION", "LOG_LINEAR"]
    assert "artifact/scripts/validate_pact_references.py" in commands[0]
    manuscript_render = next(
        command
        for command in commands
        if "artifact/scripts/render_manuscript.py" in command
    )
    assert manuscript_render.count("--input") == 1
    assert manuscript_render.count("--core-ablation-input") == 1
    assert manuscript_render.count("--log-linear-input") == 1
    assert manuscript_render.count("--workload-archive") == 1
    assert manuscript_render.count("--log-linear-lock") == 1



def test_render_figures_validates_summary_analysis_scope(tmp_path, monkeypatch):
    protocol_path = "artifact/configs/runtime_protocol_v5.yaml"
    protocol = load_runtime_protocol(protocol_path)
    rows = [
        row for row in _rows(protocol=protocol) if row["method"] in protocol.primary_methods
    ]
    _bind_v5_identity(rows)
    for row in rows:
        row.update(
            interaction_density="0.1",
            task_count="4",
            normalized_realized_exposure="0.0",
            activation_count="1",
            decisions="1",
        )
    input_path = tmp_path / "primary.csv"
    fieldnames = sorted({key for row in rows for key in row})
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary = analyze(rows, protocol=protocol, analysis_scope="PRIMARY")
    summary_path = tmp_path / "summary.json"
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    monkeypatch.setattr(render_figures, "density_tradeoff", lambda rows, destination: None)
    monkeypatch.setattr(render_figures, "scaling", lambda rows, destination: None)
    monkeypatch.setattr(
        render_figures,
        "optimality_gap",
        lambda rows, destination, **kwargs: False,
    )

    result = render_figures.main(
        [
            "--input",
            str(input_path),
            "--summary",
            str(summary_path),
            "--protocol",
            protocol_path,
            "--analysis-scope",
            "PRIMARY",
            "--output-dir",
            str(tmp_path / "figures"),
        ]
    )

    assert result == 0
    manifest = json.loads(
        (tmp_path / "figures" / "figure_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["analysis_scope"] == "PRIMARY"
    assert manifest["inputs"][0]["path"] == "primary.csv"


def test_validator_accepts_explicit_primary_analysis_scope(tmp_path):
    protocol_path = "artifact/configs/runtime_protocol_v5.yaml"
    protocol = load_runtime_protocol(protocol_path)
    rows = [
        row for row in _rows(protocol=protocol) if row["method"] in protocol.primary_methods
    ]
    _bind_v5_identity(rows)
    input_path = tmp_path / "primary.csv"
    fieldnames = sorted({key for row in rows for key in row})
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    output_path = tmp_path / "validation.json"

    result = validate_protocol.main(
        [
            "--input",
            str(input_path),
            "--protocol",
            protocol_path,
            "--analysis-scope",
            "PRIMARY",
            "--output",
            str(output_path),
        ]
    )

    assert result == 0
    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert report["analysis_scope"] == "PRIMARY"
    assert report["analysis_protocol_checksum"] == _analysis_protocol_checksum(
        protocol, analysis_scope="PRIMARY"
    )


def test_log_linear_validator_accepts_locked_selection_package(tmp_path):
    protocol_path = "artifact/configs/runtime_protocol_v5.yaml"
    protocol = load_runtime_protocol(protocol_path)
    rows = _log_linear_rows(protocol)
    selection_root, identity, lock_checksum = _write_selection_package(
        tmp_path, rows
    )
    input_path = tmp_path / "log-linear.csv"
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    output_path = tmp_path / "validation.json"

    result = validate_protocol.main(
        [
            "--input", str(input_path),
            "--protocol", protocol_path,
            "--analysis-scope", "LOG_LINEAR_EXPLORATORY",
            "--cell-plan-family", "log_linear_exploratory",
            "--selection-root", str(selection_root),
            "--output", str(output_path),
        ]
    )

    assert result == 0
    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert report["reportable"] is False
    assert report["analysis_classification"] == "exploratory"
    assert report["inference_class"] == "exploratory_sensitivity"
    assert report["selection_identity_sha256"] == identity
    assert report["selection_lock_checksum"] == lock_checksum


def test_reproduce_log_linear_exploratory_outputs_summary_table_and_figures(
    tmp_path, monkeypatch
):
    protocol_path = "artifact/configs/runtime_protocol_v5.yaml"
    protocol = load_runtime_protocol(protocol_path)
    rows = _log_linear_rows(protocol)
    selection_root, identity, lock_checksum = _write_selection_package(
        tmp_path, rows
    )
    input_path = tmp_path / "log-linear.csv"
    with input_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    def fake_figure(rows, destination):
        destination.write_bytes(b"%PDF-1.4\n% focused integration fixture\n")

    monkeypatch.setattr(render_figures, "density_tradeoff", fake_figure)
    monkeypatch.setattr(render_figures, "scaling", fake_figure)
    monkeypatch.setattr(
        render_figures,
        "optimality_gap",
        lambda rows, destination, **kwargs: False,
    )

    def run(arguments: list[str]) -> int:
        script = arguments[1].replace("\\", "/")
        if script.endswith("artifact/scripts/analyze.py"):
            return analyze_script.main(arguments[2:])
        if script.endswith("artifact/scripts/render_results.py"):
            return render_results.main(arguments[2:])
        if script.endswith("artifact/scripts/render_figures.py"):
            return render_figures.main(arguments[2:])
        raise AssertionError(f"unexpected reproduction command: {arguments}")

    monkeypatch.setattr(reproduce_results, "_run", run)
    summary_path = tmp_path / "summary.json"
    table_path = tmp_path / "results.tex"
    figures_path = tmp_path / "figures"
    result = reproduce_results.main(
        [
            "--input", str(input_path),
            "--protocol", protocol_path,
            "--analysis-scope", "LOG_LINEAR_EXPLORATORY",
            "--cell-plan-family", "log_linear_exploratory",
            "--selection-root", str(selection_root),
            "--summary", str(summary_path),
            "--table", str(table_path),
            "--figures", str(figures_path),
        ]
    )

    assert result == 0
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["reportable"] is False
    assert summary["provenance"]["selection_identity_sha256"] == identity
    assert summary["provenance"]["selection_lock_checksum"] == lock_checksum
    assert "EXPLORATORY SENSITIVITY OUTPUT" in table_path.read_text(
        encoding="utf-8"
    )
    figure_manifest = json.loads(
        (figures_path / "figure_manifest.json").read_text(encoding="utf-8")
    )
    assert figure_manifest["reportable"] is False
    assert figure_manifest["inference_class"] == "exploratory_sensitivity"
    assert (figures_path / "density_tradeoff.pdf").is_file()
    assert (figures_path / "scaling.pdf").is_file()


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


def test_analysis_scope_primary_requires_only_primary_methods_and_records_provenance():
    protocol = load_runtime_protocol()
    rows = _rows(protocol=protocol)
    primary_rows = [
        row for row in rows if row["method"] in protocol.primary_methods
    ]

    validate_analysis_inputs(primary_rows, protocol, analysis_scope="PRIMARY")
    result = analyze(
        primary_rows,
        protocol=protocol,
        analysis_scope="PRIMARY",
    )

    assert result["analysis_scope"] == "PRIMARY"
    assert result["provenance"]["expected_methods"] == list(protocol.primary_methods)
    assert result["provenance"]["observed_methods"] == sorted(protocol.primary_methods)
    assert result["provenance"]["manifest_checksums"] == ["episode-0", "episode-1"]
    with pytest.raises(ValueError, match="paired method cells incomplete"):
        validate_analysis_inputs(primary_rows, protocol, analysis_scope="ALL")


def test_validation_reads_episode_rows_once():
    protocol = load_runtime_protocol()

    class SinglePassRows:
        def __init__(self, rows):
            self.rows = rows
            self.iterations = 0

        def __iter__(self):
            self.iterations += 1
            if self.iterations > 1:
                raise AssertionError("episode rows were scanned more than once")
            return iter(self.rows)

    rows = SinglePassRows(_rows(protocol=protocol))

    validate_analysis_inputs(rows, protocol)

    assert rows.iterations == 1


def test_analysis_scope_rejects_missing_primary_method_and_requires_pact_reference():
    protocol = load_runtime_protocol()
    rows = _rows(protocol=protocol)
    primary_rows = [
        row for row in rows if row["method"] in protocol.primary_methods
    ]
    missing_primary = [
        row for row in primary_rows if row["method"] != protocol.primary_methods[-1]
    ]
    with pytest.raises(ValueError, match="paired method cells"):
        validate_analysis_inputs(missing_primary, protocol, analysis_scope="PRIMARY")

    ablation_methods = ("pact", *protocol.ablation_methods)
    ablation_rows = [row for row in rows if row["method"] in ablation_methods]
    for row in ablation_rows:
        row["cell_plan_family"] = "primary_ablation"
    validate_analysis_inputs(
        ablation_rows,
        protocol,
        analysis_scope="ABLATION",
        cell_plan_family="primary_ablation",
    )
    result = analyze(
        ablation_rows,
        protocol=protocol,
        analysis_scope="ABLATION",
        cell_plan_family="primary_ablation",
    )
    assert result["analysis_scope"] == "ABLATION"
    assert result["primary"]["decision_status"] == "not_applicable_analysis_scope"
    assert {item["method"] for item in result["ablations"]} == set(
        protocol.ablation_methods
    )
    assert all(item["reference"] == "pact" for item in result["ablations"])

    without_pact = [row for row in ablation_rows if row["method"] != "pact"]
    with pytest.raises(ValueError, match="paired method cells"):
        validate_analysis_inputs(
            without_pact,
            protocol,
            analysis_scope="ABLATION",
            cell_plan_family="primary_ablation",
        )


def test_ablation_core_scope_uses_only_three_deterministic_variants():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    methods = {
        "pact",
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
    }
    rows = [row for row in _rows(protocol=protocol) if row["method"] in methods]
    _bind_v5_identity(rows)
    for row in rows:
        row["cell_plan_family"] = "primary_ablation_core"
        row["inference_class"] = "confirmatory"

    result = analyze(
        rows,
        protocol=protocol,
        analysis_scope="ABLATION_CORE",
        cell_plan_family="primary_ablation_core",
    )

    assert result["analysis_classification"] == "confirmatory"
    assert result["primary"]["decision_status"] == "not_applicable_analysis_scope"
    assert {item["method"] for item in result["ablations"]} == methods - {"pact"}
    assert all(item["holm_adjusted_p"] is not None for item in result["ablations"])
    assert result["provenance"]["selection_identity_sha256"] is None
    assert result["estimand"]["formula"] == "(variant_cost - pact_cost) / pact_cost"

    mixed = deepcopy(rows)
    mixed[-1]["cell_plan_family"] = "log_linear_exploratory"
    with pytest.raises(ValueError, match="mixed cell-plan families"):
        validate_analysis_inputs(
            mixed,
            protocol,
            analysis_scope="ABLATION_CORE",
            cell_plan_family="primary_ablation_core",
        )

    missing_inference = deepcopy(rows)
    for row in missing_inference:
        row.pop("inference_class")
    with pytest.raises(ValueError, match="inference_class"):
        validate_analysis_inputs(
            missing_inference,
            protocol,
            analysis_scope="ABLATION_CORE",
            cell_plan_family="primary_ablation_core",
        )


def test_log_linear_exploratory_scope_enforces_reduced_grid_and_selection():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = [
        row
        for row in _rows(protocol=protocol)
        if row["method"] in {"pact", "pact_log_linear"}
        and int(row["seed_slot"]) in {0, 2, 4}
        and int(row["repetition_index"]) in {0, 1}
    ]
    _bind_v5_identity(rows)
    for row in rows:
        row["cell_plan_family"] = "log_linear_exploratory"
        row["inference_class"] = "exploratory_sensitivity"
        row["selection_identity_sha256"] = "9" * 64
        row["selection_lock_checksum"] = "8" * 64

    result = analyze(
        rows,
        protocol=protocol,
        analysis_scope="LOG_LINEAR_EXPLORATORY",
        cell_plan_family="log_linear_exploratory",
        selection_identity_sha256="9" * 64,
        selection_lock_checksum="8" * 64,
        selection_coverage={
            "repositories": {"repo-a": 1, "repo-b": 1},
            "N": {"4": 2},
            "interaction_control_class": {"control": 2},
        },
    )

    assert result["analysis_classification"] == "exploratory"
    assert result["inference_class"] == "exploratory_sensitivity"
    assert result["reportable"] is False
    assert result["provenance"]["selection_identity_sha256"] == "9" * 64
    assert result["provenance"]["selection_lock_checksum"] == "8" * 64
    assert result["selection_coverage"]["repositories"] == {
        "repo-a": 1,
        "repo-b": 1,
    }
    assert [item["method"] for item in result["ablations"]] == [
        "pact_log_linear"
    ]
    with pytest.raises(ValueError, match="selection identity"):
        analyze(
            rows,
            protocol=protocol,
            analysis_scope="LOG_LINEAR_EXPLORATORY",
            cell_plan_family="log_linear_exploratory",
        )

    invalid = deepcopy(rows)
    extra = next(
        row
        for row in _rows(protocol=protocol)
        if row["method"] == "pact" and row["seed_slot"] == "1"
    )
    _bind_v5_identity([extra])
    extra["cell_plan_family"] = "log_linear_exploratory"
    extra["inference_class"] = "exploratory_sensitivity"
    extra["selection_identity_sha256"] = "9" * 64
    extra["selection_lock_checksum"] = "8" * 64
    invalid.append(extra)
    with pytest.raises(ValueError, match="outside the requested cell-plan"):
        validate_analysis_inputs(
            invalid,
            protocol,
            analysis_scope="LOG_LINEAR_EXPLORATORY",
            cell_plan_family="log_linear_exploratory",
            selection_identity_sha256="9" * 64,
            selection_lock_checksum="8" * 64,
        )


@pytest.mark.parametrize(
    ("scope", "family", "methods"),
    (
        (
            "CORE_ABLATION",
            "primary_ablation_core",
            (
                "pact",
                "pact_no_prices",
                "pact_congestion_only",
                "pact_conflict_only",
            ),
        ),
        (
            "LOG_LINEAR",
            "log_linear_exploratory",
            ("pact", "pact_log_linear"),
        ),
    ),
)
def test_production_ablation_scopes_use_their_local_pact_reference(
    scope, family, methods
):
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _v5_family_rows(methods, family=family)
    locked_cells = _locked_analysis_cells(rows) if scope == "LOG_LINEAR" else None

    validate_analysis_inputs(
        rows, protocol, analysis_scope=scope, locked_cells=locked_cells
    )
    result = analyze(
        rows,
        protocol=protocol,
        analysis_scope=scope,
        locked_cells=locked_cells,
    )

    assert result["analysis_scope"] == scope
    assert result["cell_plan_family"] == family
    assert result["provenance"]["primary_reference"] == "pact"
    assert {item["method"] for item in result["ablations"]} == set(methods) - {
        "pact"
    }
    assert all(item["reference"] == "pact" for item in result["ablations"])


def test_production_ablation_scope_rejects_wrong_cell_plan_family():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _v5_family_rows(
        ("pact", "pact_log_linear"), family="primary_ablation_core"
    )

    with pytest.raises(ValueError, match="cell-plan family"):
        validate_analysis_inputs(
            rows,
            protocol,
            analysis_scope="LOG_LINEAR",
            locked_cells=_locked_analysis_cells(rows),
        )


def test_log_linear_scope_requires_locked_cells():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _v5_family_rows(
        ("pact", "pact_log_linear"), family="log_linear_exploratory"
    )

    with pytest.raises(ValueError, match="cell-plan locks"):
        validate_analysis_inputs(rows, protocol, analysis_scope="LOG_LINEAR")


def test_log_linear_scope_rejects_lock_from_another_protocol():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _v5_family_rows(
        ("pact", "pact_log_linear"), family="log_linear_exploratory"
    )
    locks = replace(
        _locked_analysis_cells(rows),
        protocol_checksums=frozenset({"f" * 64}),
    )

    with pytest.raises(ValueError, match="lock protocol checksums"):
        validate_analysis_inputs(
            rows,
            protocol,
            analysis_scope="LOG_LINEAR",
            locked_cells=locks,
        )


def test_log_linear_scope_rejects_locks_from_mixed_release_cohorts():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _v5_family_rows(
        ("pact", "pact_log_linear"), family="log_linear_exploratory"
    )
    locks = replace(
        _locked_analysis_cells(rows),
        release_bindings=frozenset(
            {
                ("release-v5-shard-01", "confirmatory-v5/shard-01"),
                ("other-v5-shard-02", "other-v5/shard-02"),
            }
        ),
    )

    with pytest.raises(ValueError, match="release cohorts"):
        validate_analysis_inputs(
            rows,
            protocol,
            analysis_scope="LOG_LINEAR",
            locked_cells=locks,
        )


def test_render_combines_core_and_log_linear_summaries():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    core = analyze(
        _v5_family_rows(
            (
                "pact",
                "pact_no_prices",
                "pact_congestion_only",
                "pact_conflict_only",
            ),
            family="primary_ablation_core",
        ),
        protocol=protocol,
        analysis_scope="CORE_ABLATION",
    )
    log_rows = _v5_family_rows(
            ("pact", "pact_log_linear"), family="log_linear_exploratory"
        )
    log_linear = analyze(
        log_rows,
        protocol=protocol,
        analysis_scope="LOG_LINEAR",
        locked_cells=_locked_analysis_cells(log_rows),
    )

    rendered = render_results.render_ablation_summaries([core, log_linear])

    assert rendered.count("PACT ") == 4
    assert "PACT log-linear" in rendered
    assert "\\label{tab:ablation-results}" in rendered


def test_rendered_primary_tables_are_numbered_and_omit_empty_ablation():
    protocol = load_runtime_protocol()
    summary = analyze(
        [row for row in _rows() if row["method"] in protocol.primary_methods],
        protocol=protocol,
        analysis_scope="PRIMARY",
    )

    rendered = render_results.render(summary)

    assert rendered.count("\\begin{table*}[t]") == 2
    assert "\\label{tab:primary-results}" in rendered
    assert "\\label{tab:optimality-results}" in rendered
    assert "Independent Choice" in rendered
    assert "Test result" in rendered
    assert "Independent Choice & " in rendered
    assert "& $p=" in rendered
    assert "Holm $p=" in rendered
    assert str(Path.cwd()) not in rendered
    assert "RQ3: relative cost difference" not in rendered


def test_pact_reference_validator_rejects_cross_release_metric_drift(tmp_path):
    primary_rows = _v5_family_rows(("pact",), family="primary_gamma")
    core_rows = _v5_family_rows(("pact",), family="primary_ablation_core")
    log_rows = _v5_family_rows(("pact",), family="log_linear_exploratory")
    metrics = {
        "revision": "revision-1",
        "task_count": "4",
        "interaction_density": "0.25",
        "validation_capacity": "1.0",
        "congestion_cost": "60.0",
        "conflict_cost": "20.0",
        "realized_exposure": "1.0",
        "normalized_realized_exposure": "0.1",
        "peak_worker_occupancy": "2",
        "mean_worker_occupancy": "1.0",
        "peak_resource_occupancy": "1",
        "decisions": "4",
        "activation_count": "4",
        "status": "completed",
        "cost_reference_discrepancy": "0.0",
    }
    for rows in (primary_rows, core_rows, log_rows):
        for row in rows:
            row.update(metrics)

    def write(name: str, rows: list[dict[str, str]]):
        path = tmp_path / name
        fieldnames = sorted({key for row in rows for key in row})
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return path

    primary = write("primary.csv", primary_rows)
    core = write("core.csv", core_rows)
    log_linear = write("log.csv", log_rows)
    output = tmp_path / "report.json"
    args = [
        "--primary-input",
        str(primary),
        "--core-input",
        str(core),
        "--log-linear-input",
        str(log_linear),
        "--output",
        str(output),
    ]

    assert validate_pact_references.main(args) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "PASS"

    core_rows[0]["modeled_social_cost"] = "81.0"
    write("core.csv", core_rows)
    assert validate_pact_references.main(args) == 2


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


def test_exact_reference_requires_observed_solver_process_exit():
    exact = {
        "method": "ilp",
        "runtime_protocol_version": "runtime-confirmatory-v5",
        "protocol_checksum": "a" * 64,
        "task_count": "16",
        "solver_status": "optimal",
        "solver_solution_verified": "true",
        "solver_optimality_proven": "true",
        "solver_allocation_is_reportable": "true",
    }

    assert _exact_reference_reason(exact) == "solver_process_not_gone"
    assert exact_reference_exclusion_reason(exact) == "solver_process_not_gone"


def test_exact_reference_limit_is_supplied_to_evaluator():
    exact = {
        "method": "ilp",
        "runtime_protocol_version": "runtime-confirmatory-v5",
        "task_count": "32",
        "solver_status": "optimal",
        "solver_solution_verified": "true",
        "solver_optimality_proven": "true",
        "solver_allocation_is_reportable": "true",
        "solver_process_gone": "true",
    }

    assert exact_reference_exclusion_reason(exact) == "budgeted_n_gt_16_not_exact"
    assert (
        exact_reference_exclusion_reason(
            exact, exact_reference_max_tasks=32
        )
        is None
    )


def test_solver_exactness_above_v5_reference_limit_is_budgeted_not_invalid():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    rows = _rows(protocol=protocol)
    _bind_v5_identity(rows)
    ilp = next(row for row in rows if row["method"] == "ilp")
    ilp.update(
        task_count="32",
        solver_process_gone="true",
        solver_is_exact="true",
    )

    validate_analysis_inputs(rows, protocol)


def test_invalid_ilp_solver_exactness_is_rejected_but_timeout_is_counted_as_exclusion():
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
    with pytest.raises(ValueError, match="solver exactness claim"):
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


def test_render_figures_excludes_budgeted_v5_ilp_reference(monkeypatch, tmp_path):
    rows = [
        {
            "manifest_checksum": "episode-a",
            "gamma": "1.0",
            "seed_slot": "0",
            "repetition_index": "0",
            "method": "ilp",
            "modeled_social_cost": "100.0",
            "runtime_protocol_version": "runtime-confirmatory-v5",
            "task_count": "32",
            "solver_status": "optimal",
            "solver_solution_verified": "true",
            "solver_optimality_proven": "true",
            "solver_allocation_is_reportable": "true",
            "solver_process_gone": "true",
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
        lambda: pytest.fail("a budgeted N=32 ILP row must not produce an exact figure"),
    )

    assert not render_figures.optimality_gap(rows, tmp_path / "gap.pdf")
def test_manuscript_csv_rows_are_repeatable_and_streamed(tmp_path):
    protocol = load_runtime_protocol()
    row = _rows(protocol=protocol)[0]
    path = tmp_path / "episode.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted(row))
        writer.writeheader()
        writer.writerow(row)

    rows = render_manuscript.EpisodeRows([path])
    assert list(rows) == [row]
    assert list(rows) == [row]


def test_generated_tex_has_no_literal_newline_control_sequence():
    for path in Path("manuscript/generated").glob("*.tex"):
        assert re.search(r"\\n(?![A-Za-z@])", path.read_text(encoding="utf-8")) is None, path


def test_renderer_stacks_estimate_above_confidence_interval():
    assert render_results._stacked_ci("1.0000\\%", "0.5000\\%", "1.5000\\%") == (
        r"\shortstack[r]{1.0000\%\\{}[0.5000\%, 1.5000\%]}"
    )


def test_manuscript_staging_uses_output_filesystem(tmp_path):
    generated = tmp_path / "generated"
    figures = tmp_path / "figures" / "generated"

    with render_manuscript._staging_directory(generated, figures) as stage:
        assert Path(stage).parent == tmp_path


def test_manuscript_workload_density_uses_task_interactions():
    class Interaction:
        @staticmethod
        def pair_weight(left, right):
            return 1.0 if {left, right} == {"a", "b"} else 0.0

    class Manifest:
        task_count = 3
        interaction = Interaction()

        @staticmethod
        def demands():
            return {name: name for name in ("a", "b", "c")}

    assert render_manuscript._manifest_interaction_density(Manifest()) == pytest.approx(
        1 / 3
    )


def test_paired_repo_means_keeps_budget_exhausted_log_linear_rows():
    common = {
        "manifest_checksum": "manifest-a",
        "repository": "repo-a",
        "gamma": "1.0",
        "seed_slot": "0",
        "repetition_index": "0",
        "congestion_cost": "2.0",
        "conflict_cost": "1.0",
        "normalized_realized_exposure": "0.5",
    }
    rows = [
        common
        | {
            "method": "pact",
            "termination": "converged",
            "modeled_social_cost": "10.0",
        },
        common
        | {
            "method": "pact_log_linear",
            "termination": "budget_exhausted",
            "modeled_social_cost": "11.0",
        },
    ]

    values, count, zero_denominators = render_results._paired_repo_means(
        rows, "pact_log_linear", "pact"
    )

    assert count == 1
    assert zero_denominators == 0
    assert values["repo-a"]["relative_total"] == pytest.approx(0.1)


def test_manuscript_renderer_rejects_nonconfirmatory_summary():
    with pytest.raises(ValueError, match="reportable confirmatory"):
        render_manuscript.require_summary(
            {"evidence_classes": ["candidate"], "reportable": False},
            "PRIMARY",
            [],
            None,
        )


def test_manuscript_renderer_rejects_missing_required_figure(tmp_path):
    text = {name: "" for name in render_manuscript.REQUIRED_TEXT}
    with pytest.raises(ValueError, match="figure artifacts mismatch"):
        render_manuscript.require_output_contract(text, [], tmp_path)


def test_failed_manuscript_render_preserves_previous_manifest(tmp_path):
    generated = tmp_path / "generated"
    figures = tmp_path / "figures"
    generated.mkdir()
    json_manifest = generated / "artifact_manifest.json"
    tex_manifest = generated / "artifact_manifest.tex"
    json_manifest.write_text("previous-json", encoding="utf-8")
    tex_manifest.write_text("previous-tex", encoding="utf-8")
    args = SimpleNamespace(
        generated_dir=str(generated),
        figures_dir=str(figures),
        protocol=str(tmp_path / "missing-protocol.yaml"),
    )

    with pytest.raises(FileNotFoundError):
        render_manuscript.render(args)

    assert json_manifest.read_text(encoding="utf-8") == "previous-json"
    assert tex_manifest.read_text(encoding="utf-8") == "previous-tex"


def test_failed_reproduction_preserves_previous_manifests(tmp_path):
    generated = tmp_path / "generated"
    generated.mkdir()
    json_manifest = generated / "artifact_manifest.json"
    tex_manifest = generated / "artifact_manifest.tex"
    json_manifest.write_text("previous-json", encoding="utf-8")
    tex_manifest.write_text("previous-tex", encoding="utf-8")

    assert reproduce_results.main([
        "--input", str(tmp_path / "unused.csv"),
        "--protocol", str(tmp_path / "unused-protocol.yaml"),
        "--analysis-scope", "PRIMARY",
        "--generated-dir", str(generated),
        "--pilot-blinded",
    ]) == 2

    assert json_manifest.read_text(encoding="utf-8") == "previous-json"
    assert tex_manifest.read_text(encoding="utf-8") == "previous-tex"
