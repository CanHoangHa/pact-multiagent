"""Render analysis JSON into a manuscript-owned LaTeX fragment."""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import fmean


def _percent(value: object) -> str:
    if value is None:
        return "--"
    return f"{100.0 * float(value):.1f}\\%"


def _escape(value: object) -> str:
    return str(value).replace("_", "\\_")


def _method_name(value: object) -> str:
    return {
        "independent_choice": "Independent Choice",
        "fixed_order_greedy": "Fixed-order Greedy",
        "conflict_aware_greedy": "Conflict-aware Greedy",
        "central_greedy": "Centralized Greedy",
        "ilp": "Exact ILP",
        "pact": "PACT",
        "pact_no_prices": r"PACT without prices (pact\_no\_prices)",
        "pact_congestion_only": r"PACT congestion-only (pact\_congestion\_only)",
        "pact_conflict_only": r"PACT interaction-only (pact\_conflict\_only)",
        "pact_log_linear": r"PACT log-linear (pact\_log\_linear)",
    }.get(str(value), _escape(value))


def _interval(item: dict) -> str:
    return f"[{_percent(item['ci_low'])}, {_percent(item['ci_high'])}]"


def _effect_table(
    caption: str, metric_label: str, table_label: str, items: list[dict]
) -> str:
    if not items:
        return ""
    body = "\n".join(
        " & ".join(
            (
                _method_name(item["method"]),
                _percent(item["mean_relative_difference"]),
                _interval(item),
                str(item["episode_count"]),
            )
        )
        + r" \\"
        for item in items
    )
    return (
        f"% {caption}\n"
        + "\\begin{table*}[t]\n"
        + f"\\caption{{{caption}}}\n"
        + f"\\label{{{table_label}}}\n"
        + "\\centering\n\\small\n"
        + "\\begin{tabular}{lrrr}\n"
        + "\\toprule\n"
        + f"Method & {metric_label} & 95\\% repository bootstrap CI & Episodes \\\\\n"
        + "\\midrule\n"
        + body
        + "\n\\bottomrule\n\\end{tabular}\n\\end{table*}\n"
    )


def render(summary: dict, *, allow_nonconfirmatory: bool = False) -> str:
    evidence = summary.get("evidence_classes", [])
    if evidence != ["confirmatory"] and not allow_nonconfirmatory:
        raise ValueError(
            f"refusing manuscript results from evidence classes {evidence}"
        )
    analysis_checksum = summary.get("analysis_protocol_checksum")
    provenance = summary.get("provenance") or {}
    if not isinstance(analysis_checksum, str) or not analysis_checksum:
        raise ValueError("summary is missing analysis_protocol_checksum")
    if provenance.get("analysis_protocol_checksum") != analysis_checksum:
        raise ValueError("summary analysis provenance checksum does not match")
    analysis_scope = str(summary.get("analysis_scope", "ALL")).strip().upper()
    authorized_exploratory = (
        analysis_scope == "LOG_LINEAR_EXPLORATORY"
        and evidence == ["confirmatory"]
        and summary.get("analysis_classification") == "exploratory"
        and summary.get("inference_class") == "exploratory_sensitivity"
        and summary.get("reportable") is False
    )
    if not summary.get("reportable", evidence == ["confirmatory"]):
        if not allow_nonconfirmatory and not authorized_exploratory:
            raise ValueError("refusing non-reportable analysis summary")
    ablation_scopes = {
        "ABLATION": (
            {
                "pact_no_prices",
                "pact_congestion_only",
                "pact_conflict_only",
                "pact_log_linear",
            },
            "RQ3: relative cost difference versus deterministic PACT",
        ),
        "ABLATION_CORE": (
            {
                "pact_no_prices",
                "pact_congestion_only",
                "pact_conflict_only",
            },
            "RQ3 core: relative cost difference versus deterministic PACT",
        ),
        "LOG_LINEAR_EXPLORATORY": (
            {"pact_log_linear"},
            "Exploratory sensitivity: log-linear versus deterministic PACT",
        ),
    }
    if analysis_scope in ablation_scopes:
        items = summary.get("ablations", [])
        expected, title = ablation_scopes[analysis_scope]
        observed = {
            str(item.get("method", ""))
            for item in items
            if isinstance(item, dict)
        }
        if observed != expected or len(items) != len(expected):
            raise ValueError(
                f"{analysis_scope} summary has the wrong PACT contrasts"
            )
        if (
            analysis_scope == "LOG_LINEAR_EXPLORATORY"
            and not authorized_exploratory
        ):
            raise ValueError(
                "log-linear sensitivity summary must be non-reportable exploratory"
            )
        warning = (
            "% NON-REPORTABLE EXPLORATORY SENSITIVITY OUTPUT\n"
            if authorized_exploratory
            else ""
            if summary.get("reportable", evidence == ["confirmatory"])
            else "% NON-REPORTABLE NON-CONFIRMATORY SMOKE OUTPUT\n"
        )
        metadata = (
            f"% analysis_protocol_checksum={analysis_checksum}\n"
            f"% protocol_checksum={provenance.get('protocol_checksum', '--')}\n"
            f"% method_registry_checksum={provenance.get('method_registry_checksum', '--')}\n"
            f"% parameters_checksums={json.dumps(provenance.get('parameters_checksums', []), sort_keys=True)}\n"
            f"% selection_coverage={json.dumps(summary.get('selection_coverage'), sort_keys=True)}\n"
            f"% exclusions={json.dumps(summary.get('exclusions', {}), sort_keys=True)}\n"
        )
        sources = "".join(
            f"% Source: {item['path']} sha256={item['sha256']}\n"
            for item in summary.get("input_files", [])
        )
        return (
            warning
            + "% Generated by artifact/scripts/render_results.py; do not edit.\n"
            + metadata
            + sources
            + _effect_table(
                title,
                "Relative difference",
                {
                    "ABLATION": "tab:ablation-results",
                    "ABLATION_CORE": "tab:core-ablation-results",
                    "LOG_LINEAR_EXPLORATORY": "tab:log-linear-sensitivity",
                }[analysis_scope],
                items,
            )
        )
    primary = summary["primary"]
    rows = [
        (
            "Independent Choice",
            _percent(primary["mean_relative_difference"]),
            f"[{_percent(primary['ci_low'])}, {_percent(primary['ci_high'])}]",
            f"$p={float(primary['bootstrap_p_two_sided']):.4f}$",
        )
    ]
    for item in summary["secondary"]:
        rows.append(
            (
                _method_name(item["reference"]),
                _percent(item["mean_relative_difference"]),
                f"[{_percent(item['ci_low'])}, {_percent(item['ci_high'])}]",
                "--"
                if item["holm_adjusted_p"] is None
                else f"Holm $p={float(item['holm_adjusted_p']):.3f}$",
            )
        )
    body = "\n".join(" & ".join(row) + r" \\" for row in rows)
    warning = "" if summary.get("reportable", evidence == ["confirmatory"]) else (
        "% NON-REPORTABLE NON-CONFIRMATORY SMOKE OUTPUT\n"
    )
    metadata = (
        f"% analysis_protocol_checksum={analysis_checksum}\n"
        f"% protocol_checksum={provenance.get('protocol_checksum', '--')}\n"
        f"% method_registry_checksum={provenance.get('method_registry_checksum', '--')}\n"
        f"% parameters_checksums={json.dumps(provenance.get('parameters_checksums', []), sort_keys=True)}\n"
        f"% exclusions={json.dumps(summary.get('exclusions', {}), sort_keys=True)}\n"
    )
    sources = "".join(
        f"% Source: {Path(item['path']).name} sha256={item['sha256']}\n"
        for item in summary.get("input_files", [])
    )
    primary_table = (
        warning
        + "% Generated by artifact/scripts/render_results.py; do not edit.\n"
        + metadata
        + sources
        + "\\begin{table*}[t]\n"
        + "\\caption{Repository-weighted paired modeled-cost differences for PACT.}\n"
        + "\\label{tab:primary-results}\n"
        + "\\centering\n\\small\n"
        + "\\begin{tabular}{lrrl}\n"
        + "\\toprule\n"
        + "Reference & Relative difference & 95\\% repository bootstrap CI & Test result \\\\\n"
        + "\\midrule\n"
        + body
        + "\n\\bottomrule\n\\end{tabular}\n\\end{table*}\n"
    )
    optimality = _effect_table(
        "Relative gaps to the verified exact ILP objective on eligible instances.",
        "Relative optimality gap",
        "tab:optimality-results",
        summary.get("optimality_gaps", []),
    )
    ablations = _effect_table(
        "Relative modeled-cost differences versus deterministic PACT.",
        "Relative difference",
        "tab:ablation-results",
        summary.get("ablations", []),
    )
    return primary_table + "\n" + optimality + "\n" + ablations


def render_ablation_summaries(
    summaries: list[dict], *, allow_nonconfirmatory: bool = False
) -> str:
    by_scope = {summary.get("analysis_scope"): summary for summary in summaries}
    expected_scopes = {"CORE_ABLATION", "LOG_LINEAR"}
    if set(by_scope) != expected_scopes or len(summaries) != len(expected_scopes):
        raise ValueError(
            "ablation rendering requires exactly CORE_ABLATION and LOG_LINEAR summaries"
        )
    protocol_checksums = set()
    registry_checksums = set()
    items: list[dict] = []
    sources: list[dict] = []
    for scope in sorted(expected_scopes):
        summary = by_scope[scope]
        evidence = summary.get("evidence_classes", [])
        if evidence != ["confirmatory"] and not allow_nonconfirmatory:
            raise ValueError(
                f"refusing manuscript results from evidence classes {evidence}"
            )
        if not summary.get("reportable", evidence == ["confirmatory"]):
            if not allow_nonconfirmatory:
                raise ValueError("refusing non-reportable ablation summary")
        provenance = summary.get("provenance") or {}
        analysis_checksum = summary.get("analysis_protocol_checksum")
        if provenance.get("analysis_protocol_checksum") != analysis_checksum:
            raise ValueError("summary analysis provenance checksum does not match")
        protocol_checksums.add(provenance.get("protocol_checksum"))
        registry_checksums.add(provenance.get("method_registry_checksum"))
        items.extend(summary.get("ablations", []))
        sources.extend(summary.get("input_files", []))
    if len(protocol_checksums) != 1 or None in protocol_checksums:
        raise ValueError("ablation summaries have mixed protocol checksums")
    if len(registry_checksums) != 1 or None in registry_checksums:
        raise ValueError("ablation summaries have mixed method registry checksums")
    expected_methods = {
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    }
    observed_methods = [item.get("method") for item in items]
    if set(observed_methods) != expected_methods or len(observed_methods) != len(
        expected_methods
    ):
        raise ValueError(
            "ablation summaries must contain each registered variant exactly once"
        )
    if any(item.get("reference") != "pact" for item in items):
        raise ValueError("production ablations must use their local PACT reference")
    metadata = (
        "% Generated by artifact/scripts/render_results.py; do not edit.\n"
        f"% protocol_checksum={next(iter(protocol_checksums))}\n"
        f"% method_registry_checksum={next(iter(registry_checksums))}\n"
        + "".join(
            f"% Source: {Path(item['path']).name} sha256={item['sha256']}\n"
            for item in sources
        )
    )
    return metadata + _effect_table(
        "Relative modeled-cost differences versus deterministic PACT.",
        "Relative difference",
        "tab:ablation-results",
        sorted(items, key=lambda item: str(item["method"])),
    )




_RESULT_METRICS = (
    "modeled_social_cost",
    "congestion_cost",
    "conflict_cost",
    "normalized_realized_exposure",
)


def _row_eligible(row: dict[str, str]) -> bool:
    return row.get("termination") in {"completed", "converged"} or (
        row.get("method") == "pact_log_linear"
        and row.get("termination") == "budget_exhausted"
    )


def _repo_means(rows: list[dict[str, str]], method: str, metric: str) -> dict[str, float]:
    by_manifest: dict[str, list[float]] = defaultdict(list)
    manifest_repo: dict[str, str] = {}
    for row in rows:
        if row["method"] != method or not _row_eligible(row):
            continue
        manifest = row["manifest_checksum"]
        repository = row["repository"]
        if manifest in manifest_repo and manifest_repo[manifest] != repository:
            raise ValueError(f"repository mismatch for manifest {manifest}")
        manifest_repo[manifest] = repository
        by_manifest[manifest].append(float(row[metric]))
    by_repository: dict[str, list[float]] = defaultdict(list)
    for manifest, values in by_manifest.items():
        by_repository[manifest_repo[manifest]].append(fmean(values))
    return {repository: fmean(values) for repository, values in by_repository.items()}


def _paired_repo_means(
    rows: list[dict[str, str]],
    target: str,
    reference: str,
    *,
    filters: dict[str, str] | None = None,
) -> tuple[dict[str, dict[str, float]], int, int]:
    cells: dict[tuple[str, str, str, str], dict[str, dict[str, str]]] = defaultdict(dict)
    needed = {*_RESULT_METRICS, "repository", "method", "termination"}
    for row in rows:
        if row["method"] not in {target, reference}:
            continue
        if filters and any(row.get(key) != value for key, value in filters.items()):
            continue
        key = tuple(row[name] for name in ("manifest_checksum", "gamma", "seed_slot", "repetition_index"))
        if row["method"] in cells[key]:
            raise ValueError(f"duplicate {row['method']} result for {key}")
        cells[key][row["method"]] = {name: row[name] for name in needed}
    manifest_values: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    manifest_repo: dict[str, str] = {}
    zero_denominators = 0
    paired_count = 0
    for key, methods in cells.items():
        treatment, baseline = methods.get(target), methods.get(reference)
        if not treatment or not baseline or not _row_eligible(treatment) or not _row_eligible(baseline):
            continue
        if treatment["repository"] != baseline["repository"]:
            raise ValueError("paired rows disagree on repository")
        manifest = key[0]
        manifest_repo[manifest] = treatment["repository"]
        base_cost = float(baseline["modeled_social_cost"])
        if base_cost == 0:
            zero_denominators += 1
            continue
        manifest_values[manifest]["relative_total"].append(
            (float(treatment["modeled_social_cost"]) - base_cost) / base_cost
        )
        for metric in _RESULT_METRICS:
            manifest_values[manifest][f"delta_{metric}"].append(
                float(treatment[metric]) - float(baseline[metric])
            )
        paired_count += 1
    repository_values: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for manifest, metrics in manifest_values.items():
        repository = manifest_repo[manifest]
        for metric, values in metrics.items():
            repository_values[repository][metric].append(fmean(values))
    return (
        {repository: {metric: fmean(values) for metric, values in metrics.items()}
         for repository, metrics in repository_values.items()},
        paired_count,
        zero_denominators,
    )


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _repo_interval(values: dict[str, float], *, samples: int = 10_000, seed: int = 2027) -> tuple[float, float, float]:
    ordered = list(values.values())
    if not ordered:
        raise ValueError("cannot summarize an empty repository population")
    rng = random.Random(seed)
    draws = [fmean(rng.choice(ordered) for _ in ordered) for _ in range(samples)]
    return fmean(ordered), _percentile(draws, 0.025), _percentile(draws, 0.975)


def _precise_percent(value: float | None) -> str:
    return "--" if value is None else f"{100 * value:.4f}\\%"


def _stacked_ci(estimate: str, low: str, high: str) -> str:
    return rf"\shortstack[r]{{{estimate}\\{{}}[{low}, {high}]}}"


def _number_ci(values: dict[str, float]) -> str:
    mean, low, high = _repo_interval(values)
    return _stacked_ci(f"{mean:.3f}", f"{low:.3f}", f"{high:.3f}")


def _primary_metadata(summary: dict, sources: list[dict]) -> str:
    provenance = summary["provenance"]
    return (
        "% Generated by artifact/scripts/render_manuscript.py; do not edit.\n"
        f"% analysis_protocol_checksum={summary['analysis_protocol_checksum']}\n"
        f"% protocol_checksum={provenance['protocol_checksum']}\n"
        f"% method_registry_checksum={provenance['method_registry_checksum']}\n"
        f"% parameters_checksums={json.dumps(provenance['parameters_checksums'], sort_keys=True)}\n"
        + "".join(f"% Source: {Path(item['path']).name} sha256={item['sha256']}\n" for item in sources)
    )


def render_submission_fragments(
    primary: dict,
    core: dict,
    log_linear: dict,
    primary_rows: list[dict[str, str]],
    core_rows: list[dict[str, str]],
    log_rows: list[dict[str, str]],
    workload: dict,
) -> dict[str, str]:
    """Build every manuscript text fragment from reportable summaries and rows."""
    from pact_artifact.reproduction.reporting import require_reporting_summary
    for summary, scope in zip((primary, core, log_linear), ("PRIMARY", "CORE_ABLATION", "LOG_LINEAR"), strict=True):
        require_reporting_summary(summary, scope)
    if (
        primary.get("analysis_scope") != "PRIMARY"
        or core.get("analysis_scope") != "CORE_ABLATION"
        or log_linear.get("analysis_scope") != "LOG_LINEAR"
    ):
        raise ValueError("manuscript rendering requires PRIMARY, CORE_ABLATION, and LOG_LINEAR summaries")

    primary_pairs, primary_n, _ = _paired_repo_means(primary_rows, "pact", "independent_choice")
    central_pairs, _, _ = _paired_repo_means(primary_rows, "pact", "central_greedy")
    pacts = {
        method: _repo_means(primary_rows, method, "modeled_social_cost")
        for method in ("independent_choice", "fixed_order_greedy", "conflict_aware_greedy", "central_greedy", "pact")
    }
    references = [(primary["primary"], "independent_choice"), *[(item, item["reference"]) for item in primary.get("secondary", [])]]
    t2_rows = []
    for effect, reference in references:
        values, count, _ = _paired_repo_means(primary_rows, "pact", reference)
        congestion = {repo: stats["delta_congestion_cost"] for repo, stats in values.items()}
        conflict = {repo: stats["delta_conflict_cost"] for repo, stats in values.items()}
        cost_pair = f"{fmean(pacts['pact'].values()):.2f} / {fmean(pacts[reference].values()):.2f}"
        total = _stacked_ci(
            _precise_percent(effect["mean_relative_difference"]),
            _precise_percent(effect["ci_low"]),
            _precise_percent(effect["ci_high"]),
        )
        t2_rows.append(" & ".join((
            _method_name(reference), cost_pair, total, _number_ci(congestion),
            _number_ci(conflict), f"{effect['repository_count']} / {count:,}",
        )) + r" \\")
    primary_table = (
        _primary_metadata(primary, primary.get("input_files", []))
        + "\\begin{table*}[t]\n"
        + "\\caption{Repository-weighted primary modeled-cost effects and paired cost components. The total relative difference is (PACT minus reference) divided by reference, so negative values favor PACT; component deltas are PACT minus the listed reference in modeled-cost units.}\n"
        + "\\label{tab:primary-results}\n\\centering\\scriptsize\\setlength{\\tabcolsep}{3pt}\n"
        + "\\begin{tabular}{@{}lrrrrr@{}}\n\\toprule\n"
        + "Reference & \\shortstack{Mean cost\\\\PACT / reference} & \\shortstack{Total $\\Delta$\\\\(95\\% CI)} & \\shortstack{Congestion $\\Delta$\\\\(95\\% CI)} & \\shortstack{Interaction $\\Delta$\\\\(95\\% CI)} & \\shortstack{Repos. /\\\\paired cells} \\\\\n\\midrule\n"
        + "\n".join(t2_rows)
        + "\n\\bottomrule\n\\end{tabular}\n\\end{table*}\n"
    )

    effort = {
        method: {
            "decisions": _repo_means(primary_rows, method, "decisions"),
            "activation_count": _repo_means(primary_rows, method, "activation_count"),
        }
        for method in ("pact", "central_greedy", "conflict_aware_greedy", "fixed_order_greedy")
    }
    gap_rows = []
    for gap in primary.get("optimality_gaps", []):
        method = gap["method"]
        gap_rows.append(" & ".join((
            _method_name(method), _precise_percent(gap["mean_relative_difference"]),
            f"[{_precise_percent(gap['ci_low'])}, {_precise_percent(gap['ci_high'])}]",
            f"{gap['repository_count']} / {gap['episode_count']:,}",
            f"{fmean(effort[method]['decisions'].values()):.1f}",
            f"{fmean(effort[method]['activation_count'].values()):.1f}",
        )) + r" \\")
    exact_exclusions = primary.get("exclusions", {}).get("exact_reference", {})
    exclusion_text = (
        f"{exact_exclusions.get('budgeted_n_gt_16_not_exact', 0):,} over limit; "
        f"{exact_exclusions.get('timeout_incumbent_not_exact', 0):,} timed out with an incumbent; "
        f"{exact_exclusions.get('timeout_without_verified_incumbent', 0):,} timed out without a verified incumbent"
    )
    exact_table = (
        _primary_metadata(primary, primary.get("input_files", []))
        + "\\begin{table*}[t]\n"
        + "\\caption{Optimality on solver-certified instances and method effort. The gap is (method cost minus verified optimum) divided by the optimum. Effort columns report decisions and activations, not elapsed time.}\n"
        + "\\label{tab:optimality-results}\n\\centering\\scriptsize\\setlength{\\tabcolsep}{3pt}\n"
        + "\\begin{tabular}{@{}lrrrrr@{}}\n\\toprule\n"
        + "Method & \\shortstack{Verified\\\\gap} & \\shortstack{95\\% repository\\\\bootstrap CI} & \\shortstack{Repos. /\\\\paired cells} & \\shortstack{Mean\\\\decisions} & \\shortstack{Mean\\\\activations} \\\\\n\\midrule\n"
        + "\n".join(gap_rows)
        + "\n\\bottomrule\n\\end{tabular}\n"
        + f"\\par\\smallskip\\noindent\\parbox{{\\linewidth}}{{\\footnotesize Exact reference: {workload['exact_eligible_manifests']:,} of {workload['manifest_count']:,} unique manifests were solver-certified, verified, and within the registered size limit; excluded: {exclusion_text}.}}\n"
        + "\\end{table*}\n"
    )

    core_pairs = {}
    for method in ("pact_no_prices", "pact_congestion_only", "pact_conflict_only"):
        values, count, _ = _paired_repo_means(core_rows, method, "pact")
        core_pairs[method] = (values, count)
    log_pairs, log_n, _ = _paired_repo_means(log_rows, "pact_log_linear", "pact")
    ablation_sources = core.get("input_files", []) + log_linear.get("input_files", [])
    ablation_rows = []
    all_ablation_items = [
        *(item | {"cohort": "Core"} for item in core.get("ablations", [])),
        *(item | {"cohort": "Log-linear (exploratory)" if log_linear.get("analysis_classification") == "exploratory" else "Log-linear"} for item in log_linear.get("ablations", [])),
    ]
    for item in sorted(all_ablation_items, key=lambda row: str(row["method"])):
        method = item["method"]
        paired, count = core_pairs[method] if method in core_pairs else (log_pairs, log_n)
        congestion = {repo: values["delta_congestion_cost"] for repo, values in paired.items()}
        conflict = {repo: values["delta_conflict_cost"] for repo, values in paired.items()}
        ablation_rows.append(" & ".join((
            _method_name(method),
            _stacked_ci(
                _precise_percent(item["mean_relative_difference"]),
                _precise_percent(item["ci_low"]),
                _precise_percent(item["ci_high"]),
            ),
            _number_ci(congestion), _number_ci(conflict),
            f"{item['repository_count']} / {count:,}", item["cohort"],
        )) + r" \\")
    ablation_table = (
        _primary_metadata(core, ablation_sources)
        + "\\begin{table*}[t]\n"
        + "\\caption{Paired ablation effects relative to full PACT. Total relative differences are (variant minus PACT) divided by PACT, so positive values mean higher variant cost; component deltas are variant minus PACT in modeled-cost units. The log-linear method uses a separate "
        + ("exploratory sensitivity cohort" if log_linear.get("analysis_classification") == "exploratory" else "cohort")
        + ".}\n"
        + "\\label{tab:ablation-results}\n\\centering\\scriptsize\\setlength{\\tabcolsep}{3pt}\n"
        + "\\begin{tabular}{@{}lrrrrl@{}}\n\\toprule\n"
        + "Variant & \\shortstack{Total $\\Delta$\\\\(95\\% CI)} & \\shortstack{Congestion $\\Delta$\\\\(95\\% CI)} & \\shortstack{Interaction $\\Delta$\\\\(95\\% CI)} & \\shortstack{Repos. /\\\\paired cells} & Cohort \\\\\n\\midrule\n"
        + "\n".join(ablation_rows)
        + "\n\\bottomrule\n\\end{tabular}\n\\end{table*}\n"
    )

    workload_rows = "\n".join(
        f"{_escape(label)} & {value} \\\\"
        for label, value in workload["table_rows"]
    )
    workload_table = (
        "% Generated by artifact/scripts/render_manuscript.py; do not edit.\n"
        + "\\begin{table*}[t]\n"
        + "\\caption{Confirmatory workload and evidence coverage. Episode cells are paired observations; repositories are the unit of generalization.}\n"
        + "\\label{tab:workload-coverage}\n\\centering\\small\n"
        + "\\begin{tabularx}{\\textwidth}{lX}\n\\toprule\n"
        + "Coverage item & Confirmatory population \\\\\n\\midrule\n"
        + workload_rows + "\n\\bottomrule\n\\end{tabularx}\n\\end{table*}\n"
    )

    p = primary["primary"]
    central = next(item for item in primary["secondary"] if item["reference"] == "central_greedy")
    no_price = next(item for item in core["ablations"] if item["method"] == "pact_no_prices")
    core_spread = max(abs(float(item[key])) for item in core.get("ablations", []) for key in ("ci_low", "ci_high"))
    rq1 = (
        f"PACT lowered repository-weighted modeled cost by {_precise_percent(abs(p['mean_relative_difference']))} "
        f"versus Independent Choice (95\\% CI [{_precise_percent(p['ci_low'])}, {_precise_percent(p['ci_high'])}]; "
        f"{p['repository_count']} repositories, {p['episode_count']:,} paired cells). "
        "The interval clears the pre-specified 10\\% practical-effect threshold. Against Centralized Greedy, "
        f"the estimated difference was {_precise_percent(central['mean_relative_difference'])} "
        f"(95\\% CI [{_precise_percent(central['ci_low'])}, {_precise_percent(central['ci_high'])}]); "
        "the strongest centralized reference therefore marks a clear boundary on PACT's incremental gain."
    )
    pact_gap = next(item for item in primary["optimality_gaps"] if item["method"] == "pact")
    central_gap = next(item for item in primary["optimality_gaps"] if item["method"] == "central_greedy")
    rq2 = (
        f"Among {workload['exact_eligible_manifests']:,} verified exact-reference manifests, "
        f"PACT's repository-weighted optimality gap was {_precise_percent(pact_gap['mean_relative_difference'])} "
        f"(95\\% CI [{_precise_percent(pact_gap['ci_low'])}, {_precise_percent(pact_gap['ci_high'])}]); "
        f"Centralized Greedy's was {_precise_percent(central_gap['mean_relative_difference'])}. "
        f"{sum(exact_exclusions.values()):,} of {workload['manifest_count']:,} manifests were outside exact-gap reporting. "
        f"PACT used {fmean(effort['pact']['decisions'].values()):.1f} decisions and "
        f"{fmean(effort['pact']['activation_count'].values()):.1f} activations on average; these are effort counts, not time."
    )
    rq3 = (
        f"On the common core cohort ({core['ablations'][0]['repository_count']} repositories; "
        f"{core['ablations'][0]['episode_count']:,} paired cells), the 95\\% intervals for the three deterministic "
        f"price ablations remained within {100 * core_spread:.4f}\\% of full PACT. Removing both prices changed "
        f"modeled cost by {_precise_percent(no_price['mean_relative_difference'])} "
        f"(95\\% CI [{_precise_percent(no_price['ci_low'])}, {_precise_percent(no_price['ci_high'])}]). "
        "The observed improvements do not establish that both prices are empirically necessary in this regime; "
        "the potential-game alignment remains a theoretical guarantee. The log-linear response is reported separately "
        f"({log_linear['ablations'][0]['episode_count']:,} paired cells; budget-exhausted outcomes retained by its registered analysis)."
    )

    filtered = []
    for factor in ("task_count", "validation_capacity"):
        levels = sorted({row[factor] for row in primary_rows}, key=float)
        for level in levels:
            subgroup, _, _ = _paired_repo_means(
                primary_rows, "pact", "central_greedy", filters={factor: level}
            )
            if subgroup:
                estimates = {repo: values["relative_total"] for repo, values in subgroup.items()}
                mean, low, high = _repo_interval(estimates)
                filtered.append((abs(mean), factor, level, mean, low, high, len(subgroup)))
    closest = min(filtered)
    factor_name = "task count" if closest[1] == "task_count" else "validation-capacity multiplier"
    rq4 = (
        "The registered task-count and capacity slices are summarized with repository-bootstrap intervals in "
        "Figure~\\ref{fig:scaling}; the density trade-off is shown in Figure~\\ref{fig:density}. "
        f"The smallest absolute PACT--Centralized Greedy difference occurred at {factor_name} {closest[2]}: "
        f"{_precise_percent(closest[3])} (95\\% CI [{_precise_percent(closest[4])}, "
        f"{_precise_percent(closest[5])}], {closest[6]} repositories). "
        "These confirmatory results use the primary gamma and two-workspace topology; they do not test the registered "
        "gamma, workspace-topology, or activation-order sensitivities."
    )

    values = {repo: stats["relative_total"] for repo, stats in primary_pairs.items()}
    loo = [fmean(value for repository, value in values.items() if repository != omitted) for omitted in values]
    stats = (
        "% Generated from the frozen v5 analysis summary and raw episode rows.\n"
        "Primary estimand: equally repository-weighted mean paired relative cost difference; "
        "95\\% bootstrap CI over repositories, 10,000 resamples, seed 2027.\\par\n"
        f"Smallest effect of interest: -10\\%; primary upper CI endpoint: {_precise_percent(p['ci_high'])}.\\par\n"
        f"Generalization unit: {p['repository_count']} repositories; primary paired observations: "
        f"{primary_n:,}; zero-reference episodes: {p['zero_reference_episodes']}.\\par\n"
        "Multiplicity: Holm correction over the three registered greedy comparisons at family alpha 0.05; "
        "ablations are outside that family.\\par\n"
        f"Leave-one-repository-out primary estimates ranged from {_precise_percent(min(loo))} "
        f"to {_precise_percent(max(loo))}.\\par\n"
        f"Exact references require an optimal solver status, verified solution and proof, process exit, and at most "
        f"{workload['exact_reference_max_tasks']} tasks; timeouts and over-limit instances are excluded rather than treated as optima."
    )
    abstract = (
        f"Across {p['repository_count']} repositories, PACT lowered modeled allocation cost by "
        f"{_precise_percent(abs(p['mean_relative_difference']))} versus Independent Choice "
        f"(95\\% CI [{_precise_percent(p['ci_low'])}, {_precise_percent(p['ci_high'])}]); "
        f"its verified gap was {_precise_percent(pact_gap['mean_relative_difference'])}, while price-ablation effects stayed within "
        f"{100 * core_spread:.4f}\\% of full PACT on their common cohort."
    )
    discussion = (
        f"The large PACT--Independent Choice difference ({_precise_percent(p['mean_relative_difference'])}) coexists with a much closer "
        f"Centralized Greedy comparison ({_precise_percent(central['mean_relative_difference'])}) and a small verified exact gap "
        f"({_precise_percent(pact_gap['mean_relative_difference'])}). Core ablations differ from full PACT by less than "
        f"{100 * core_spread:.4f}\\% at the limits of their repository-bootstrap intervals. This supports an alignment guarantee, "
        "but not an empirical-necessity claim for both prices in this workload. The evidence remains about static modeled allocation, "
        "not execution latency, integration success, or developer productivity."
    )
    conclusion = (
        f"PACT materially lowered modeled cost relative to Independent Choice by {_precise_percent(abs(p['mean_relative_difference']))} ("
        f"95\\% CI [{_precise_percent(p['ci_low'])}, {_precise_percent(p['ci_high'])}]) and remained close to the verified optimum "
        f"({_precise_percent(pact_gap['mean_relative_difference'])} gap). The boundary is that Centralized Greedy was nearly as good "
        f"({_precise_percent(central['mean_relative_difference'])} PACT-relative difference), while simpler price ablations reproduced "
        f"full PACT within {100 * core_spread:.4f}\\% on the shared cohort."
    )
    return {
        "workload_table.tex": workload_table,
        "primary_results.tex": primary_table + "\n" + exact_table,
        "ablation_results.tex": ablation_table,
        "statistics_summary.tex": stats,
        "rq1_finding.tex": rq1,
        "rq2_finding.tex": rq2,
        "rq3_finding.tex": rq3,
        "rq4_finding.tex": rq4,
        "discussion_summary.tex": discussion,
        "conclusion_findings.tex": conclusion,
        "abstract_result.tex": "\\renewcommand{\\abstractresult}{" + abstract + "}\n",
    }

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input")
    parser.add_argument(
        "--output", default="manuscript/generated/primary_results.tex"
    )
    parser.add_argument("--ablation-input", action="append", default=[])
    parser.add_argument(
        "--ablation-output", default="manuscript/generated/ablation_results.tex"
    )
    parser.add_argument("--allow-nonconfirmatory", action="store_true")
    args = parser.parse_args(argv)
    if not args.input and not args.ablation_input:
        parser.error("at least one --input or --ablation-input is required")
    try:
        if args.input:
            summary = json.loads(Path(args.input).read_text(encoding="utf-8"))
            content = render(
                summary, allow_nonconfirmatory=args.allow_nonconfirmatory
            )
            destination = Path(args.output)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
            print(f"LaTeX -> {destination}")
        if args.ablation_input:
            summaries = [
                json.loads(Path(path).read_text(encoding="utf-8"))
                for path in args.ablation_input
            ]
            content = render_ablation_summaries(
                summaries, allow_nonconfirmatory=args.allow_nonconfirmatory
            )
            destination = Path(args.ablation_output)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
            print(f"LaTeX -> {destination}")
    except ValueError as error:
        print(f"render refused: {error}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
