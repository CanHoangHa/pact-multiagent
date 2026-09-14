"""Structural design sensitivities; never consumes model/conflict outcomes."""
from __future__ import annotations
import csv
import itertools
import random
from collections import Counter, defaultdict
from .audit import support_rows
from .core import (NS, TIERS, describe, digest, linear_quantile, metrics, quantile_tier,
                   read_json, read_rows, write_json, write_rows)

METRICS = ("delta", "rho", "q", "average_degree", "degree_max", "lcc_fraction", "connected_component_count")


def distributions(episodes, scope, label="tier"):
    rows = []
    for n, tier in itertools.product(NS, TIERS):
        group = [e for e in episodes if e["N"] == n and e[label] == tier]
        for metric in METRICS:
            rows.append({"scope": scope, "N": n, "tier": tier, "metric": metric,
                         **describe(e[metric] for e in group),
                         "stratum_counts": dict(Counter(e["stratum"] for e in group))})
    return rows


def intersections(episodes, scope, label="tier"):
    cells = {(n, t): {e["repository_id"] for e in episodes if e["N"] == n and e[label] == t} for n, t in itertools.product(NS, TIERS)}
    rows = []
    for (na, ta), (nb, tb) in itertools.product(cells, cells):
        a, b = cells[(na, ta)], cells[(nb, tb)]
        common = a & b
        rows.append({"scope": scope, "N_a": na, "tier_a": ta, "N_b": nb, "tier_b": tb,
                     "intersection_count": len(common), "union_count": len(a | b),
                     "repo_jaccard": len(common) / len(a | b) if a | b else None,
                     "repository_ids": sorted(common)})
    common = {"scope": scope, "all_15_cells": sorted(set.intersection(*cells.values())),
              "all_tiers_by_N": {str(n): sorted(set.intersection(*(cells[(n, t)] for t in TIERS))) for n in NS},
              "all_N_by_tier": {t: sorted(set.intersection(*(cells[(n, t)] for n in NS))) for t in TIERS}}
    return rows, common


def quantiles(episodes, ctx, scope):
    thresholds, labeled, weighted_labeled = [], [], []
    for n in NS:
        group = [e for e in episodes if e["N"] == n]
        values = [e["delta"] for e in group]
        weighted = [e["delta"] for e in group for _ in range(e["source_weight"])]
        q1, q2 = linear_quantile(values, 1 / 3), linear_quantile(values, 2 / 3)
        w1, w2 = linear_quantile(weighted, 1 / 3), linear_quantile(weighted, 2 / 3)
        thresholds.append({"scope": scope, "N": n, "unique_episodes": len(group),
                           "weighted_source_rows": len(weighted), "q1": q1, "q2": q2,
                           "q1_frequency_weighted": w1, "q2_frequency_weighted": w2,
                           "q1_equals_q2": q1 == q2,
                           "rule": "delta<=q1 LOW; q1<delta<=q2 MEDIUM; delta>q2 HIGH"})
        if not group:
            continue
        labeled.extend(dict(e, quantile_tier=quantile_tier(e["delta"], q1, q2)) for e in group)
        weighted_labeled.extend(dict(e, quantile_tier=quantile_tier(e["delta"], w1, w2)) for e in group)
    return thresholds, labeled, weighted_labeled


def actual_delta_sensitivity(episodes, scope):
    rows, matched = [], []
    # Exact actual-delta matching avoids silently treating equal tier labels as equal exposure.
    for tier in TIERS:
        for na, nb in itertools.combinations(NS, 2):
            groups = [{(e["repository_id"], e["delta"]): [] for e in episodes if e["N"] == n and e["tier"] == tier} for n in (na, nb)]
            for n, group in zip((na, nb), groups):
                for e in episodes:
                    if e["N"] == n and e["tier"] == tier:
                        group[(e["repository_id"], e["delta"])].append(e)
            overlap = sorted(groups[0].keys() & groups[1].keys())
            for repo, delta in overlap:
                ga, gb = groups[0][(repo, delta)], groups[1][(repo, delta)]
                matched.append({"scope": scope, "N_a": na, "N_b": nb, "tier": tier,
                                "repository_id": repo, "actual_delta": delta,
                                "episodes_a": len(ga), "episodes_b": len(gb),
                                "mean_rho_a": sum(e["rho"] for e in ga) / len(ga),
                                "mean_rho_b": sum(e["rho"] for e in gb) / len(gb),
                                "weighting": "one row per repository and exact delta; no outcome weights"})
            rows.append({"scope": scope, "N_a": na, "N_b": nb, "tier": tier,
                         "exact_delta_matched_repositories": len({r for r, _ in overlap}),
                         "repo_delta_groups": len(overlap), "actual_delta_values": sorted({d for _, d in overlap}),
                         "outcome_effect": None, "outcome_status": "NOT_RUN"})
    return rows, matched


def random_null(ctx):
    samples, analytic = [], []
    for repo in sorted(ctx.repos):
        targets = {t: set(r["target_files"]) for t, r in ctx.nodes.items() if r["repository_id"] == repo}
        ids, total = sorted(targets), len(targets)
        postings = defaultdict(set)
        for t, files in targets.items():
            for f in files:
                postings[f].add(t)
        degrees = [len(set().union(*(postings[f] for f in targets[t])) - {t}) if targets[t] else 0 for t in ids]
        for n in NS:
            if total < n:
                continue
            p_isolated = []
            for degree in degrees:
                prob = 1.
                for k in range(n - 1):
                    prob *= max(0, total - 1 - degree - k) / (total - 1 - k)
                p_isolated.append(prob)
            analytic.append({"repository_id": repo, "N": n, "stratum": ctx.repos[repo]["repository_size_stratum"],
                             "candidate_tasks": total, "expected_delta_uniform_without_replacement": 1 - sum(p_isolated) / total,
                             "expected_rho_uniform_without_replacement": sum(degrees) / (total * (total - 1)) if total > 1 else 0,
                             "formula": "E[delta]=1-average_t C(T-1-degree(t),N-1)/C(T-1,N-1)"})
        for replicate in range(ctx.config["null_samples_per_repository"]):
            seed = int(digest([ctx.config["seed_namespace"], "null", ctx.config["seed"], repo, replicate])[:16], 16)
            permutation = ids[:]
            random.Random(seed).shuffle(permutation)
            for n in NS:
                if n > total:
                    continue
                mm = metrics(permutation[:n], targets)
                samples.append({"repository_id": repo, "stratum": ctx.repos[repo]["repository_size_stratum"],
                                "replicate": replicate, "seed": str(seed), "N": n,
                                "delta": mm["delta"], "rho": mm["rho"], "q": mm["q"], "any_overlap": mm["m"] > 0})
    write_rows(ctx.out / "data/random_null_episodes.parquet", samples)
    write_rows(ctx.out / "data/random_null_analytic.csv", analytic)
    summary = []
    common = {r for r, row in ctx.repos.items() if row["candidate_task_count"] >= max(NS)}
    for scope, repos in (("N_feasible_repositories", set(ctx.repos)), ("same_repositories_all_N", common)):
        for n in NS:
            group = [r for r in samples if r["N"] == n and r["repository_id"] in repos]
            summary.append({"scope": scope, "N": n, "repositories": len({r["repository_id"] for r in group}),
                            "samples": len(group), "probability_any_overlap_MC": sum(r["any_overlap"] for r in group) / len(group),
                            **{f"delta_{k}": v for k, v in describe(r["delta"] for r in group).items()},
                            "interpretation": "uniform structural null; not observed contention/conflict; nested task prefixes couple N within replicate"})
    write_rows(ctx.out / "data/random_null_summary.csv", summary)
    return summary


def run_analysis(ctx):
    canonical = read_rows(ctx.out / "data/canonical_witness_metrics.parquet")
    thresholds, labeled, weighted = quantiles(canonical, ctx, "canonical_current")
    old = list(csv.DictReader((ctx.source / "quantile_thresholds.csv").open(encoding="utf-8")))
    mismatches = []
    for actual, reported in zip(thresholds, old):
        for key, source in (("q1", "q1_unweighted_unique"), ("q2", "q2_unweighted_unique"), ("q1_frequency_weighted", "q1_frequency_weighted"), ("q2_frequency_weighted", "q2_frequency_weighted")):
            if abs(actual[key] - float(reported[source])) > 1e-12:
                mismatches.append({"N": actual["N"], "field": key, "actual": actual[key], "reported": reported[source]})
    threshold_all, labeled_all, _ = quantiles(ctx.pool, ctx, "all_existing_unique")
    support = support_rows(labeled, ctx, "quantile_tier")
    weighted_support = support_rows(weighted, ctx, "quantile_tier")
    write_rows(ctx.out / "data/quantile_thresholds.csv", thresholds + threshold_all)
    write_rows(ctx.out / "data/support_quantile_current.csv", support)
    write_rows(ctx.out / "data/support_quantile_frequency_weighted.csv", weighted_support)
    write_rows(ctx.out / "data/support_quantile_all_existing.csv", support_rows(labeled_all, ctx, "quantile_tier"))
    distributions_all, intersection_rows, common = [], [], []
    for episodes, scope, label in ((ctx.original, "current_manifest", "tier"), (canonical, "canonical_absolute", "tier"), (labeled, "canonical_quantile", "quantile_tier"), (ctx.pool, "all_existing_absolute", "tier")):
        distributions_all.extend(distributions(episodes, scope, label))
        rr, cc = intersections(episodes, scope, label)
        intersection_rows.extend(rr)
        common.append(cc)
    write_rows(ctx.out / "data/metric_distributions_N_tier.csv", distributions_all)
    write_rows(ctx.out / "data/repository_intersection_matrix.csv", intersection_rows)
    write_json(ctx.out / "reports/common_support.json", common)
    sensitivity, matched = [], []
    for episodes, scope in ((ctx.original, "current_manifest"), (canonical, "canonical_witnesses")):
        rr, mm = actual_delta_sensitivity(episodes, scope)
        sensitivity.extend(rr)
        matched.extend(mm)
    write_rows(ctx.out / "data/actual_delta_common_support.csv", sensitivity)
    write_rows(ctx.out / "data/actual_delta_matched_groups.csv", matched)
    # Repo-conditioned distributions restricted to the 15-cell common support.
    common_distribution = []
    for episodes, scope in ((ctx.original, "current_manifest"), (canonical, "canonical_absolute")):
        repos = set(next(c for c in common if c["scope"] == scope)["all_15_cells"])
        common_distribution.extend(distributions([e for e in episodes if e["repository_id"] in repos], scope + "_all_15_common_repos"))
    write_rows(ctx.out / "data/common_support_metric_distributions.csv", common_distribution)
    transition = Counter(f"{e['tier']}->{e['quantile_tier']}" for e in labeled)
    # Search-method sensitivity excludes one origin at a time and leaves thresholds explicit.
    origin_sensitivity = []
    for origin in sorted({e["origin"] for e in canonical}):
        subset = [e for e in canonical if e["origin"] != origin]
        if subset:
            th, lab, _ = quantiles(subset, ctx, "exclude_origin_" + origin)
            origin_sensitivity.append({"excluded_origin": origin, "thresholds": th,
                                       "support": support_rows(lab, ctx, "quantile_tier")})
    quantile_report = {"status": "PASS" if not mismatches else "BLOCKED", "mismatches": mismatches,
                       "thresholds": thresholds, "transitions": dict(transition),
                       "N64_LOW_can_have_47_of_64_overlap": any(e["N"] == 64 and e["m"] == 47 and e["quantile_tier"] == "LOW" for e in labeled),
                       "weighted_empty_cells": [r for r in weighted_support if not r["unique_episodes"]],
                       "quantile_all_cells_support_ge20": all(r["repositories"] >= 20 for r in support),
                       "frequency_weights_are_search_attempt_counts_not_population_weights": True,
                       "pool_change_sensitivity": threshold_all, "leave_origin_out_sensitivity": origin_sensitivity,
                       "semantics": "relative within N and observed search pool; empirical tertiles with ties, not calibrated conflict severity",
                       "primary_changed": False, "outcome_validation": "NOT_RUN"}
    write_json(ctx.out / "reports/quantile_validation_report.json", quantile_report)
    if mismatches:
        report = read_json(ctx.out / "reports/mismatch_report.json")
        report["blocking"].extend({"kind": "QUANTILE_RECOMPUTATION", **r} for r in mismatches)
        report["optimization_gate"] = "BLOCKED"
        write_json(ctx.out / "reports/mismatch_report.json", report)
        audit = read_json(ctx.out / "reports/audit_summary.json")
        audit.update(status="BLOCKED", mismatch_count=len(report["blocking"]))
        write_json(ctx.out / "reports/audit_summary.json", audit)
        raise ValueError("quantile mismatch; stop optimization")
    null = random_null(ctx)
    write_json(ctx.out / "reports/N_overlap_confounding.json", {
        "random_null_summary": null, "N_definition": "episode task count", "A_definition": "maximum simultaneously running agents",
        "A_manifest_field_present": False, "N_equals_A_execution_evidence": "UNDETERMINED: no registered SWE-smith execution harness; current schema cannot distinguish them",
        "historical_terminology_issue": "artifact/README.md says delta changes with concurrency while manifest only stores N; do not infer A=N",
        "protocol_change": "NOT_APPLIED", "proposal": "Hold A fixed (e.g. 4 for all N>=4) to study N; separately cross N and A with A<=N to study both; record effective concurrency and queueing.",
        "proposed_model": "outcome ~ Method + factor(N) + f(delta) + g(rho) + Method:f(delta) + factor(A) + N:A + CI_capacity + stratum + log(source_files) + task_footprint + component_structure + (1|repository) + (1|episode)",
        "covariate_warning": "delta, rho, degree and components can be collinear; predeclare a parsimonious primary model plus structural sensitivities; N*delta and stratum calibration; no extrapolation outside common support",
        "uncertainty": "repository-cluster bootstrap, paired method contrasts, seed repeats nested in episode; task-sharing dependence sensitivity; no causal claim"})
