"""Render the pre-declared RQ1/RQ2/RQ4 figures from episode-level CSV files."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.analysis import (  # noqa: E402
    read_episode_rows,
    validate_analysis_inputs,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    DEFAULT_RUNTIME_PROTOCOL_PATH,
    load_runtime_protocol,
)


def _pyplot():
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as error:  # pragma: no cover - environment dependent
        raise RuntimeError(
            'figure rendering requires `python -m pip install -e ".[analysis]"`'
        ) from error
    return plt


def _eligible(row: dict[str, str]) -> bool:
    return row["termination"] in {"completed", "converged"} or (
        row["method"] == "pact_log_linear"
        and row["termination"] == "budget_exhausted"
    )


def _mean_series(rows, x_column, y_column):
    grouped = defaultdict(list)
    for row in rows:
        if _eligible(row):
            grouped[(row["method"], float(row[x_column]))].append(float(row[y_column]))
    result = defaultdict(list)
    for (method, x_value), values in grouped.items():
        result[method].append((x_value, fmean(values)))
    return {method: sorted(points) for method, points in result.items()}


def density_tradeoff(rows, destination: Path) -> None:
    plt = _pyplot()
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.8), constrained_layout=True)
    for axis, column, ylabel in (
        (axes[0], "modeled_social_cost", "Modeled social cost"),
        (axes[1], "normalized_realized_exposure", "Normalized pair exposure"),
    ):
        for method, points in _mean_series(rows, "interaction_density", column).items():
            axis.plot(*zip(*points), marker="o", label=method)
        axis.set_xlabel("Interaction density")
        axis.set_ylabel(ylabel)
        axis.grid(alpha=0.25)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower center", ncol=3, fontsize=7)
    fig.savefig(destination, bbox_inches="tight")
    plt.close(fig)


def optimality_gap(rows, destination: Path) -> bool:
    by_episode = defaultdict(dict)
    for row in rows:
        key = (
            row["manifest_checksum"],
            row.get("gamma", ""),
            row.get("seed_slot", ""),
            row.get("repetition_index", ""),
        )
        by_episode[key][row["method"]] = row
    methods = ("fixed_order_greedy", "conflict_aware_greedy", "central_greedy", "pact")
    gaps = {method: [] for method in methods}
    for episode in by_episode.values():
        exact = episode.get("ilp")
        if not exact or not (
            exact.get("solver_status") == "optimal"
            and str(exact.get("solver_solution_verified", "")).lower() == "true"
            and str(exact.get("solver_optimality_proven", "")).lower() == "true"
            and str(exact.get("solver_allocation_is_reportable", "")).lower() == "true"
            and str(exact.get("solver_process_gone", "")).lower() == "true"
        ):
            continue
        optimum = float(exact["modeled_social_cost"])
        if optimum <= 0:
            continue
        for method in methods:
            row = episode.get(method)
            if row and _eligible(row):
                gaps[method].append((float(row["modeled_social_cost"]) - optimum) / optimum)
    present = [(method, values) for method, values in gaps.items() if values]
    if not present:
        return False
    plt = _pyplot()
    fig, axis = plt.subplots(figsize=(6.4, 3.0), constrained_layout=True)
    axis.boxplot([values for _, values in present])
    axis.set_xticks(range(1, len(present) + 1), [name for name, _ in present])
    axis.set_ylabel("Relative optimality gap")
    axis.tick_params(axis="x", rotation=20)
    axis.grid(axis="y", alpha=0.25)
    fig.savefig(destination, bbox_inches="tight")
    plt.close(fig)
    return True


def scaling(rows, destination: Path) -> None:
    plt = _pyplot()
    fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.8), constrained_layout=True)
    specifications = (("decisions", "Decisions"), ("activation_count", "Activations"))
    for axis, (column, ylabel) in zip(axes[:2], specifications):
        for method, points in _mean_series(rows, "task_count", column).items():
            axis.plot(*zip(*points), marker="o", label=method)
        axis.set_xlabel("Tasks")
        axis.set_ylabel(ylabel)
        axis.grid(alpha=0.25)
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["method"], int(row["task_count"]))].append(
            row["termination"] in {"completed", "converged"}
        )
    for method in sorted({key[0] for key in grouped}):
        points = sorted(
            (count, fmean(grouped[(method, count)]))
            for name, count in grouped
            if name == method
        )
        axes[2].plot(*zip(*points), marker="o", label=method)
    axes[2].set(xlabel="Tasks", ylabel="Convergence rate", ylim=(-0.02, 1.02))
    axes[2].grid(alpha=0.25)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower center", ncol=3, fontsize=7)
    fig.savefig(destination, bbox_inches="tight")
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument("--summary", required=True, help="analysis summary JSON")
    parser.add_argument(
        "--protocol",
        default=str(DEFAULT_RUNTIME_PROTOCOL_PATH),
        help="checked-in runtime/analysis protocol YAML",
    )
    parser.add_argument("--output-dir", default="manuscript/figures/generated")
    parser.add_argument("--allow-nonconfirmatory", action="store_true")
    args = parser.parse_args(argv)
    try:
        rows = read_episode_rows(args.input)
        summary = json.loads(Path(args.summary).read_text(encoding="utf-8"))
        provenance = summary.get("provenance") or {}
        analysis_checksum = summary.get("analysis_protocol_checksum")
        if not isinstance(analysis_checksum, str) or not analysis_checksum:
            raise ValueError("summary is missing analysis_protocol_checksum")
        if provenance.get("analysis_protocol_checksum") != analysis_checksum:
            raise ValueError("summary analysis provenance checksum does not match")
        protocol = load_runtime_protocol(args.protocol)
        if provenance.get("protocol_checksum") != protocol.checksum:
            raise ValueError("summary protocol checksum does not match requested protocol")
        summary_gamma = summary.get("gamma")
        if isinstance(summary_gamma, bool) or not isinstance(summary_gamma, (int, float)):
            raise ValueError("summary is missing a numeric gamma")
        try:
            protocol.validate_gamma(float(summary_gamma))
        except ValueError as error:
            raise ValueError("summary gamma is not registered") from error
        summary_gamma = float(summary_gamma)
        current_input_checksums = [
            hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in args.input
        ]
        summary_input_files = summary.get("input_files")
        if not isinstance(summary_input_files, list) or not summary_input_files:
            raise ValueError("summary is missing ordered input_files digests")
        current_input_paths = [str(Path(path).resolve()) for path in args.input]
        summary_input_paths = [
            item.get("path") if isinstance(item, dict) else None
            for item in summary_input_files
        ]
        if any(not isinstance(path, str) or not path for path in summary_input_paths):
            raise ValueError("summary input_files contain an invalid path")
        summary_input_checksums = [
            item.get("sha256") if isinstance(item, dict) else None
            for item in summary_input_files
        ]
        if any(not isinstance(checksum, str) or not checksum for checksum in summary_input_checksums):
            raise ValueError("summary input_files contain an invalid digest")
        if (
            current_input_paths != summary_input_paths
            or current_input_checksums != summary_input_checksums
        ):
            raise ValueError("figure inputs do not match the analysis summary inputs")
        validate_analysis_inputs(
            rows, protocol, allow_nonconfirmatory=args.allow_nonconfirmatory
        )
        evidence = sorted({row["evidence_class"] for row in rows})
        if evidence != ["confirmatory"] and not args.allow_nonconfirmatory:
            raise ValueError(f"refusing figures from evidence classes {evidence}")
        selected_rows = [
            row for row in rows if float(row["gamma"]) == summary_gamma
        ]
        if not selected_rows:
            raise ValueError(f"summary gamma={summary_gamma} has no input rows")
        required = {
            "interaction_density",
            "task_count",
            "normalized_realized_exposure",
            "activation_count",
            "decisions",
        }
        missing = required - set(selected_rows[0])
        if missing:
            raise ValueError(f"episode rows are missing figure columns {sorted(missing)}")
        destination = Path(args.output_dir)
        destination.mkdir(parents=True, exist_ok=True)
        density_tradeoff(selected_rows, destination / "density_tradeoff.pdf")
        scaling(selected_rows, destination / "scaling.pdf")
        exact_rendered = optimality_gap(
            selected_rows, destination / "optimality_gap.pdf"
        )
        generated = ["density_tradeoff.pdf", "scaling.pdf"]
        if exact_rendered:
            generated.append("optimality_gap.pdf")
        manifest = {
            "schema_version": "1.0.0",
            "evidence_classes": evidence,
            "reportable": bool(summary.get("reportable", evidence == ["confirmatory"])),
            "gamma": summary_gamma,
            "selected_row_count": len(selected_rows),
            "summary_sha256": hashlib.sha256(
                Path(args.summary).read_bytes()
            ).hexdigest(),
            "analysis_protocol_checksum": analysis_checksum,
            "protocol_checksum": provenance.get("protocol_checksum"),
            "method_registry_checksum": provenance.get("method_registry_checksum"),
            "parameters_checksums": provenance.get("parameters_checksums", []),
            "exclusions": summary.get("exclusions", {}),
            "inputs": [
                {
                    "path": str(Path(path).resolve()),
                    "sha256": checksum,
                }
                for path, checksum in zip(args.input, current_input_checksums)
            ],
            "input_digests": current_input_checksums,
            "generated": generated,
        }
        (destination / "figure_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except (RuntimeError, ValueError) as error:
        print(f"figure rendering refused: {error}", file=sys.stderr)
        return 2
    print(f"figures -> {destination}")
    if not exact_rendered:
        print("optimality_gap.pdf skipped: no positive exact ILP reference rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
