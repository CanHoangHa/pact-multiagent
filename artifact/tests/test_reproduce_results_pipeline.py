from __future__ import annotations

import hashlib
import json
import csv
from pathlib import Path

import scripts.render_figures as render_figures
import scripts.reproduce_results as reproduce_results
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.protocol import method_registry_checksum


def _row(gamma: str, *, method: str = "pact") -> dict[str, str]:
    return {
        "gamma": gamma,
        "method": method,
        "evidence_class": "confirmatory",
        "termination": "completed",
        "interaction_density": "0.5",
        "modeled_social_cost": "10.0",
        "normalized_realized_exposure": "0.25",
        "activation_count": "2",
        "decisions": "3",
        "task_count": "4",
        "manifest_checksum": f"manifest-{gamma}",
    }


def _summary(input_path: Path, *, gamma: object = 1.0) -> dict[str, object]:
    protocol = load_runtime_protocol()
    return {
        "gamma": gamma,
        "analysis_protocol_checksum": "analysis-checksum",
        "provenance": {
            "analysis_protocol_checksum": "analysis-checksum",
            "protocol_checksum": protocol.checksum,
        },
        "input_files": [
            {
                "path": str(input_path.resolve()),
                "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
            }
        ],
        "evidence_classes": ["confirmatory"],
        "reportable": True,
    }


def _patch_renderer(monkeypatch, rows: list[dict[str, str]]) -> list[list[dict[str, str]]]:
    selected: list[list[dict[str, str]]] = []
    monkeypatch.setattr(render_figures, "read_episode_rows", lambda _paths: rows)
    monkeypatch.setattr(render_figures, "validate_analysis_inputs", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        render_figures,
        "density_tradeoff",
        lambda received, _destination: selected.append(list(received)),
    )
    monkeypatch.setattr(
        render_figures,
        "scaling",
        lambda received, _destination: selected.append(list(received)),
    )
    monkeypatch.setattr(
        render_figures,
        "optimality_gap",
        lambda received, _destination: selected.append(list(received)) or False,
    )
    return selected


def test_reproduce_passes_summary_to_figures_and_stops_before_blinded_layers(
    monkeypatch, tmp_path: Path
):
    input_path = tmp_path / "episode.csv"
    input_path.write_text("fixture", encoding="utf-8")
    calls: list[list[str]] = []
    monkeypatch.setattr(
        reproduce_results,
        "_run",
        lambda arguments: calls.append(arguments) or 0,
    )

    result = reproduce_results.main(["--input", str(input_path)])

    assert result == 0
    assert calls[0][1:3] == ["artifact/scripts/analyze.py", "--input"]
    assert "--summary" in calls[2]
    assert calls[2][calls[2].index("--summary") + 1] == "artifact/results/statistics/summary.json"

    calls.clear()
    result = reproduce_results.main(
        ["--input", str(input_path), "--pilot-blinded"]
    )

    assert result == 0
    assert len(calls) == 1
    assert "render_figures.py" not in calls[0]


def test_reproduce_forwards_frozen_runlist_report(monkeypatch, tmp_path: Path):
    input_path = tmp_path / "episode.csv"
    input_path.write_text("fixture", encoding="utf-8")
    report_path = tmp_path / "runlist-report.json"
    report_path.write_text("{}", encoding="utf-8")
    calls: list[list[str]] = []
    monkeypatch.setattr(
        reproduce_results,
        "_run",
        lambda arguments: calls.append(arguments) or 0,
    )

    result = reproduce_results.main(
        [
            "--input",
            str(input_path),
            "--runlist-report",
            str(report_path),
        ]
    )

    assert result == 0
    assert "--runlist-report" in calls[0]
    assert calls[0][calls[0].index("--runlist-report") + 1] == str(report_path)


def test_figures_select_summary_gamma_and_bind_digests(monkeypatch, tmp_path: Path):
    input_path = tmp_path / "episode.csv"
    input_path.write_text("fixture", encoding="utf-8")
    summary_path = tmp_path / "summary.json"
    summary_path.write_text(
        json.dumps(_summary(input_path), sort_keys=True), encoding="utf-8"
    )
    rows = [_row("1.0"), _row("4.0")]
    selected = _patch_renderer(monkeypatch, rows)

    result = render_figures.main(
        [
            "--input",
            str(input_path),
            "--summary",
            str(summary_path),
            "--allow-nonconfirmatory",
            "--output-dir",
            str(tmp_path / "figures"),
        ]
    )

    assert result == 0
    assert [row["gamma"] for row in selected[0]] == ["1.0"]
    manifest = json.loads(
        (tmp_path / "figures" / "figure_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["gamma"] == 1.0
    assert manifest["selected_row_count"] == 1
    assert manifest["input_digests"] == [hashlib.sha256(input_path.read_bytes()).hexdigest()]
    assert manifest["summary_sha256"] == hashlib.sha256(summary_path.read_bytes()).hexdigest()


def test_figures_reject_missing_or_unregistered_summary_gamma(monkeypatch, tmp_path: Path):
    input_path = tmp_path / "episode.csv"
    input_path.write_text("fixture", encoding="utf-8")
    selected = _patch_renderer(monkeypatch, [_row("4.0")])

    for gamma in (1.0, 99.0, None):
        summary_path = tmp_path / f"summary-{gamma}.json"
        summary = _summary(input_path, gamma=gamma)
        summary_path.write_text(json.dumps(summary), encoding="utf-8")
        result = render_figures.main(
            [
                "--input",
                str(input_path),
                "--summary",
                str(summary_path),
                "--allow-nonconfirmatory",
                "--output-dir",
                str(tmp_path / f"figures-{gamma}"),
            ]
        )
        assert result == 2
    assert selected == []


def test_figures_reject_summary_input_digest_mismatch(monkeypatch, tmp_path: Path):
    input_path = tmp_path / "episode.csv"
    input_path.write_text("fixture", encoding="utf-8")
    summary_path = tmp_path / "summary.json"
    summary = _summary(input_path)
    summary["input_files"][0]["sha256"] = "0" * 64  # type: ignore[index]
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    selected = _patch_renderer(monkeypatch, [_row("1.0")])

    result = render_figures.main(
        [
            "--input",
            str(input_path),
            "--summary",
            str(summary_path),
            "--allow-nonconfirmatory",
            "--output-dir",
            str(tmp_path / "figures"),
        ]
    )

    assert result == 2
    assert selected == []


def test_figures_reject_ordered_input_path_mismatch(tmp_path: Path):
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    first.write_text("same bytes", encoding="utf-8")
    second.write_text("same bytes", encoding="utf-8")
    summary_path = tmp_path / "summary.json"
    summary_path.write_text(
        json.dumps(_summary(first)), encoding="utf-8"
    )
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["input_files"].append(
        {
            "path": str(second.resolve()),
            "sha256": hashlib.sha256(second.read_bytes()).hexdigest(),
        }
    )
    summary_path.write_text(json.dumps(summary), encoding="utf-8")

    result = render_figures.main(
        [
            "--input",
            str(second),
            "--input",
            str(first),
            "--summary",
            str(summary_path),
            "--allow-nonconfirmatory",
            "--output-dir",
            str(tmp_path / "figures"),
        ]
    )

    assert result == 2


def _write_analysis_fixture(path: Path) -> None:
    protocol = load_runtime_protocol()
    parameters = load_parameters(gamma=protocol.primary_gamma)
    registry = method_registry_checksum(protocol)
    methods = (*protocol.primary_methods, *protocol.ablation_methods)
    fieldnames = [
        "manifest_checksum",
        "episode_id",
        "repository",
        "method",
        "gamma",
        "seed_slot",
        "repetition_index",
        "runtime_protocol_version",
        "protocol_checksum",
        "parameters_checksum",
        "parameters_file_checksum",
        "method_registry_checksum",
        "modeled_social_cost",
        "termination",
        "evidence_class",
        "interaction_density",
        "normalized_realized_exposure",
        "activation_count",
        "decisions",
        "task_count",
        "solver_status",
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        for index in range(2):
            manifest = f"fixture-manifest-{index}"
            for method in methods:
                writer.writerow(
                    {
                        "manifest_checksum": manifest,
                        "episode_id": manifest,
                        "repository": f"fixture-repo-{index}",
                        "method": method,
                        "gamma": str(protocol.primary_gamma),
                        "seed_slot": "0",
                        "repetition_index": "0",
                        "runtime_protocol_version": protocol.protocol_version,
                        "protocol_checksum": protocol.checksum,
                        "parameters_checksum": parameters.checksum,
                        "parameters_file_checksum": parameters.file_checksum,
                        "method_registry_checksum": registry,
                        "modeled_social_cost": "80.0" if method == "pact" else "100.0",
                        "termination": "completed",
                        "evidence_class": "candidate",
                        "interaction_density": "0.5",
                        "normalized_realized_exposure": "0.25",
                        "activation_count": "2",
                        "decisions": "3",
                        "task_count": "4",
                        "solver_status": "unavailable" if method == "ilp" else "",
                    }
                )


def test_reproduce_runs_analysis_table_and_figures_end_to_end(tmp_path: Path):
    input_path = tmp_path / "episodes.csv"
    _write_analysis_fixture(input_path)
    summary_path = tmp_path / "summary.json"
    table_path = tmp_path / "results.tex"
    figures_path = tmp_path / "figures"

    result = reproduce_results.main(
        [
            "--input",
            str(input_path),
            "--summary",
            str(summary_path),
            "--table",
            str(table_path),
            "--figures",
            str(figures_path),
            "--allow-nonconfirmatory",
        ]
    )

    assert result == 0
    assert summary_path.exists()
    assert table_path.exists()
    manifest = json.loads(
        (figures_path / "figure_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["gamma"] == 1.0
    assert manifest["selected_row_count"] == 20
    assert manifest["input_digests"] == [hashlib.sha256(input_path.read_bytes()).hexdigest()]
