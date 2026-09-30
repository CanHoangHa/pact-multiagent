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
    ANALYSIS_SCOPES,
    log_linear_selection_provenance,
    read_episode_rows,
    validate_analysis_inputs,
)
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CELL_PLAN_FAMILIES,
    LOG_LINEAR_EXPLORATORY_FAMILY,
)
from pact_artifact.coordination.evaluator import (  # noqa: E402
    is_exact_reference_eligible,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    DEFAULT_RUNTIME_PROTOCOL_PATH,
    EXACT_REFERENCE_MAX_TASKS,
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


def optimality_gap(
    rows,
    destination: Path,
    *,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
) -> bool:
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
        if not exact or not is_exact_reference_eligible(
            exact, exact_reference_max_tasks=exact_reference_max_tasks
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




def _submission_pyplot():
    plt = _pyplot()
    import numpy as np
    return plt, np


def _repo_interval(values, *, seed=2027, samples=10_000):
    import numpy as np
    from statistics import fmean
    ordered = np.asarray(list(values.values()), dtype=float)
    if not len(ordered):
        raise ValueError("cannot plot an empty repository population")
    draws = np.random.default_rng(seed).choice(
        ordered, size=(samples, len(ordered)), replace=True
    ).mean(axis=1)
    low, high = np.quantile(draws, [0.025, 0.975])
    return fmean(ordered), float(low), float(high)


def _grouped_repository_means(rows, method, x_column, y_column):
    by_manifest = defaultdict(list)
    manifest_info = {}
    for row in rows:
        if row["method"] != method or not _eligible(row):
            continue
        manifest = row["manifest_checksum"]
        x = float(row[x_column])
        repository = row["repository"]
        key = (manifest, x)
        by_manifest[key].append(float(row[y_column]))
        manifest_info[key] = repository
    by_x_repo = defaultdict(list)
    for key, values in by_manifest.items():
        by_x_repo[(key[1], manifest_info[key])].append(fmean(values))
    result = defaultdict(dict)
    for (x, repository), values in by_x_repo.items():
        result[x][repository] = fmean(values)
    return result


def _paired_repo_effects(rows, target, reference, filters=None):
    import render_results
    values, _, _ = render_results._paired_repo_means(
        rows, target, reference, filters=filters
    )
    return {repository: stats["relative_total"] for repository, stats in values.items()}


def _repository_manifest_effects(rows, target, reference):
    by_cell = defaultdict(dict)
    for row in rows:
        if row["method"] in {target, reference}:
            key = tuple(row[name] for name in ("manifest_checksum", "gamma", "seed_slot", "repetition_index"))
            by_cell[key][row["method"]] = (
                row["repository"], row["termination"], float(row["modeled_social_cost"])
            )
    by_manifest = defaultdict(list)
    manifest_repository = {}
    for key, methods in by_cell.items():
        treatment, baseline = methods.get(target), methods.get(reference)
        if not treatment or not baseline:
            continue
        if treatment[1] not in {"completed", "converged"} or baseline[1] not in {"completed", "converged"}:
            continue
        if treatment[0] != baseline[0] or baseline[2] == 0:
            continue
        manifest = key[0]
        manifest_repository[manifest] = treatment[0]
        by_manifest[manifest].append((treatment[2] - baseline[2]) / baseline[2])
    result = defaultdict(list)
    for manifest, effects in by_manifest.items():
        result[manifest_repository[manifest]].append(fmean(effects))
    return result


def _within_repository_interval(values, seed):
    import numpy as np
    sample = np.asarray(values, dtype=float)
    rng = np.random.default_rng(seed)
    means = rng.choice(sample, size=(2_000, len(sample)), replace=True).mean(axis=1)
    return float(sample.mean()), *map(float, np.quantile(means, [0.025, 0.975]))


def render_submission_figures(
    primary_rows,
    core_rows,
    log_rows,
    primary_summary,
    core_summary,
    log_summary,
    destination: Path,
) -> list[str]:
    """Render the five registered result figures with repository-level uncertainty."""
    import render_results

    plt, np = _submission_pyplot()
    destination.mkdir(parents=True, exist_ok=True)
    outputs = []

    effects = _repository_manifest_effects(primary_rows, "pact", "independent_choice")
    ordered = sorted(effects.items(), key=lambda item: fmean(item[1]))
    summary = primary_summary["primary"]
    fig, axis = plt.subplots(figsize=(7.0, 3.8), constrained_layout=True)
    y_values = list(range(len(ordered) + 1))
    for index, (_, manifest_effects) in enumerate(ordered):
        mean, low, high = _within_repository_interval(manifest_effects, 2027 + index)
        axis.errorbar(mean * 100, y_values[index], xerr=[[(mean - low) * 100], [(high - mean) * 100]], fmt="o", color="#276678", capsize=2, markersize=3, zorder=3)
    axis.set_yticks(y_values, [f"R{index:02d}" for index in range(1, len(ordered) + 1)] + ["All repositories"])
    axis.errorbar(
        summary["mean_relative_difference"] * 100,
        y_values[-1],
        xerr=[[(summary["mean_relative_difference"] - summary["ci_low"]) * 100],
              [(summary["ci_high"] - summary["mean_relative_difference"]) * 100]],
        fmt="D",
        color="#b23a48",
        capsize=3,
        zorder=4,
    )
    axis.axvline(0, color="#444444", linewidth=0.8)
    axis.axvline(-10, color="#b23a48", linestyle="--", linewidth=0.9, label="10% practical-effect threshold")
    axis.set_xlabel("PACT relative modeled-cost difference vs Independent Choice (%)")
    axis.grid(axis="x", alpha=0.2)
    axis.legend(loc="lower right", fontsize=7)
    axis.invert_yaxis()
    fig.savefig(destination / "primary_effect.pdf", bbox_inches="tight")
    plt.close(fig)
    outputs.append("primary_effect.pdf")

    selected_methods = ("independent_choice", "central_greedy", "pact")
    labels = {
        "independent_choice": "Independent Choice",
        "central_greedy": "Centralized Greedy",
        "pact": "PACT",
    }
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.9), constrained_layout=True)
    for axis, metric, ylabel in (
        (axes[0], "modeled_social_cost", "Modeled social cost"),
        (axes[1], "normalized_realized_exposure", "Normalized pair exposure"),
    ):
        for method_index, method in enumerate(selected_methods):
            grouped = _grouped_repository_means(primary_rows, method, "interaction_density", metric)
            xs, means, lows, highs = [], [], [], []
            for x in sorted(grouped):
                mean, low, high = _repo_interval(grouped[x], seed=2027 + method_index)
                xs.append(x)
                means.append(mean)
                lows.append(low)
                highs.append(high)
            axis.plot(xs, means, marker=".", markersize=2.2, linewidth=0.9, label=labels[method])
            axis.fill_between(xs, lows, highs, alpha=0.12)
        axis.set_xlabel("Interaction density")
        axis.set_ylabel(ylabel)
        axis.grid(alpha=0.2)
    axes[0].legend(fontsize=7, loc="best")
    fig.savefig(destination / "density_tradeoff.pdf", bbox_inches="tight")
    plt.close(fig)
    outputs.append("density_tradeoff.pdf")

    gap_items = {item["method"]: item for item in primary_summary["optimality_gaps"]}
    methods = ("pact", "central_greedy", "conflict_aware_greedy", "fixed_order_greedy")
    fig, axis = plt.subplots(figsize=(6.7, 2.7), constrained_layout=True)
    for index, method in enumerate(methods):
        item = gap_items[method]
        mean = item["mean_relative_difference"] * 100
        low, high = item["ci_low"] * 100, item["ci_high"] * 100
        axis.errorbar(mean, index, xerr=[[mean - low], [high - mean]], fmt="o", capsize=3, label=f"{labels.get(method, {'pact_conflict_only': 'PACT interaction-only'}.get(method, method))}")
    axis.axvline(0, color="#444444", linewidth=0.8)
    axis.set_yticks(range(len(methods)), ["PACT", "Centralized Greedy", "Conflict-aware Greedy", "Fixed-order Greedy"])
    axis.set_xlabel("Relative gap to verified exact objective (%)")
    axis.set_title(f"Exact-eligible paired cells: {gap_items['pact']['episode_count']:,}; repositories: {gap_items['pact']['repository_count']}")
    axis.grid(axis="x", alpha=0.2)
    fig.savefig(destination / "optimality_gap.pdf", bbox_inches="tight")
    plt.close(fig)
    outputs.append("optimality_gap.pdf")

    core_items = {item["method"]: item for item in core_summary["ablations"]}
    log_item = log_summary["ablations"][0]
    variant_data = []
    for method in ("pact_no_prices", "pact_congestion_only", "pact_conflict_only"):
        paired, _, _ = render_results._paired_repo_means(core_rows, method, "pact")
        variant_data.append((method, core_items[method], paired, "common cohort"))
    paired_log, _, _ = render_results._paired_repo_means(log_rows, "pact_log_linear", "pact")
    variant_data.append(("pact_log_linear", log_item, paired_log, "separate log-linear cohort"))
    names = ["No prices", "Congestion only", "Interaction only", "Log-linear"]
    fig, axes = plt.subplots(1, 3, figsize=(7.0, 3.2), constrained_layout=True)
    for axis, metric, ylabel in (
        (axes[0], "relative_total", "Total relative difference (%)"),
        (axes[1], "delta_congestion_cost", "Congestion cost delta"),
        (axes[2], "delta_conflict_cost", "Conflict cost delta"),
    ):
        for index, (_, item, paired, _) in enumerate(variant_data):
            if metric == "relative_total":
                mean, low, high = (item[key] * 100 for key in ("mean_relative_difference", "ci_low", "ci_high"))
            else:
                by_repo = {repo: values[metric] for repo, values in paired.items()}
                mean, low, high = _repo_interval(by_repo)
            axis.errorbar(mean, index, xerr=[[mean - low], [high - mean]], fmt="o", capsize=2.5)
        axis.axvline(0, color="#444444", linewidth=0.8)
        axis.set_xlabel(ylabel)
        axis.set_yticks(range(len(names)), names)
        axis.grid(axis="x", alpha=0.2)
    axes[0].axhline(2.5, color="#777777", linestyle=":", linewidth=0.8)
    axes[0].text(0.02, 3.25, "Log-linear uses a separate cohort", fontsize=6.5)
    fig.savefig(destination / "ablation.pdf", bbox_inches="tight")
    plt.close(fig)
    outputs.append("ablation.pdf")

    task_levels = sorted({row["task_count"] for row in primary_rows}, key=float)
    capacity_levels = sorted({row["validation_capacity"] for row in primary_rows}, key=float)
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.8), constrained_layout=True)
    for axis, factor, levels, label in (
        (axes[0], "task_count", task_levels, "Task count"),
        (axes[1], "validation_capacity", capacity_levels, "Validation-capacity multiplier"),
    ):
        points = []
        for level in levels:
            by_repo = _paired_repo_effects(
                primary_rows, "pact", "independent_choice", {factor: level}
            )
            if by_repo:
                points.append((float(level), _repo_interval(by_repo)))
        xs = [point[0] for point in points]
        means = [point[1][0] * 100 for point in points]
        lows = [point[1][1] * 100 for point in points]
        highs = [point[1][2] * 100 for point in points]
        axis.errorbar(xs, means, yerr=[np.subtract(means, lows), np.subtract(highs, means)], fmt="o-", capsize=3, color="#276678")
        axis.axhline(0, color="#444444", linewidth=0.8)
        axis.axhline(-10, color="#b23a48", linestyle="--", linewidth=0.8)
        axis.set_xlabel(label)
        axis.set_ylabel("PACT relative modeled-cost difference (%)")
        axis.grid(alpha=0.2)
    fig.savefig(destination / "scaling.pdf", bbox_inches="tight")
    plt.close(fig)
    outputs.append("scaling.pdf")
    return outputs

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
    parser.add_argument(
        "--analysis-scope",
        choices=ANALYSIS_SCOPES,
        help="method population matching the analysis summary",
    )
    parser.add_argument(
        "--cell-plan-family",
        choices=CELL_PLAN_FAMILIES,
        help="cell-plan family matching the analysis summary",
    )
    parser.add_argument("--selection-root")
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
        summary_scope = str(summary.get("analysis_scope", "ALL")).strip().upper()
        if summary_scope not in ANALYSIS_SCOPES:
            raise ValueError(f"summary has invalid analysis_scope: {summary_scope!r}")
        if args.analysis_scope is not None and args.analysis_scope != summary_scope:
            raise ValueError(
                "requested analysis_scope does not match the analysis summary: "
                f"{args.analysis_scope!r} != {summary_scope!r}"
            )
        analysis_scope = args.analysis_scope or summary_scope
        summary_family = str(summary.get("cell_plan_family", "primary_gamma"))
        if args.cell_plan_family is not None and args.cell_plan_family != summary_family:
            raise ValueError(
                "requested cell-plan family does not match the analysis summary: "
                f"{args.cell_plan_family!r} != {summary_family!r}"
            )
        cell_plan_family = args.cell_plan_family or summary_family
        if cell_plan_family == LOG_LINEAR_EXPLORATORY_FAMILY:
            if not args.selection_root:
                raise ValueError(
                    "log-linear sensitivity figures require --selection-root"
                )
            selection = log_linear_selection_provenance(rows, args.selection_root)
            selection_identity = str(selection["selection_identity_sha256"])
            selection_lock_checksum = str(selection["selection_lock_checksum"])
            if provenance.get("selection_identity_sha256") != selection_identity:
                raise ValueError(
                    "selection identity does not match the analysis summary"
                )
            if provenance.get("selection_lock_checksum") != selection_lock_checksum:
                raise ValueError(
                    "selection lock checksum does not match the analysis summary"
                )
            if (
                summary.get("analysis_classification") != "exploratory"
                or summary.get("inference_class") != "exploratory_sensitivity"
                or summary.get("reportable") is not False
            ):
                raise ValueError(
                    "log-linear sensitivity summary must be non-reportable exploratory"
                )
        elif args.selection_root:
            raise ValueError(
                "--selection-root is only valid for log-linear sensitivity"
            )
        else:
            selection_identity = None
            selection_lock_checksum = None
        current_input_checksums = [
            hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in args.input
        ]
        summary_input_checksums = [
            item.get("sha256") for item in summary.get("input_files", [])
        ]
        if summary_input_checksums and current_input_checksums != summary_input_checksums:
            raise ValueError("figure inputs do not match the analysis summary inputs")
        validate_analysis_inputs(
            rows,
            protocol,
            allow_nonconfirmatory=args.allow_nonconfirmatory,
            analysis_scope=analysis_scope,
            cell_plan_family=cell_plan_family,
            selection_identity_sha256=selection_identity,
            selection_lock_checksum=selection_lock_checksum,
        )
        evidence = sorted({row["evidence_class"] for row in rows})
        if evidence != ["confirmatory"] and not args.allow_nonconfirmatory:
            raise ValueError(f"refusing figures from evidence classes {evidence}")
        required = {
            "interaction_density",
            "task_count",
            "normalized_realized_exposure",
            "activation_count",
            "decisions",
        }
        missing = required - set(rows[0])
        if missing:
            raise ValueError(f"episode rows are missing figure columns {sorted(missing)}")
        destination = Path(args.output_dir)
        destination.mkdir(parents=True, exist_ok=True)
        density_tradeoff(rows, destination / "density_tradeoff.pdf")
        scaling(rows, destination / "scaling.pdf")
        exact_rendered = optimality_gap(
            rows,
            destination / "optimality_gap.pdf",
            exact_reference_max_tasks=int(
                protocol.analysis.get(
                    "exact_reference_max_tasks", EXACT_REFERENCE_MAX_TASKS
                )
            ),
        )
        generated = ["density_tradeoff.pdf", "scaling.pdf"]
        if exact_rendered:
            generated.append("optimality_gap.pdf")
        manifest = {
            "schema_version": "1.0.0",
            "evidence_classes": evidence,
            "reportable": bool(summary.get("reportable", evidence == ["confirmatory"])),
            "analysis_scope": analysis_scope,
            "analysis_classification": summary.get("analysis_classification"),
            "inference_class": summary.get("inference_class"),
            "selection_identity_sha256": selection_identity,
            "selection_lock_checksum": selection_lock_checksum,
            "analysis_protocol_checksum": analysis_checksum,
            "protocol_checksum": provenance.get("protocol_checksum"),
            "method_registry_checksum": provenance.get("method_registry_checksum"),
            "parameters_checksums": provenance.get("parameters_checksums", []),
            "exclusions": summary.get("exclusions", {}),
            "inputs": [
                {
                    "path": Path(path).name,
                    "sha256": checksum,
                }
                for path, checksum in zip(args.input, current_input_checksums)
            ],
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
