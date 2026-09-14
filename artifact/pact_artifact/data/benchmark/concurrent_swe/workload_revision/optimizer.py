"""Deterministic episode selection with explicit lower bounds and diversity guards.

No solver dependency is installed. This is bounded coordinate optimization,
not a claim of exact optimality. Every published incumbent is independently
validated; the reported bound is valid even when coordinate search stalls.
"""
from __future__ import annotations
import itertools
import math
import time
from collections import Counter, defaultdict
from .analysis import METRICS, distributions
from .core import (assignment_key, describe, digest, read_rows, reuse_audit,
                   validate_episode, validate_selection, write_json, write_rows)


def lower_bound(original, pool):
    grouped = defaultdict(list)
    for e in pool:
        grouped[assignment_key(e)].append(set(e["task_ids"]))
    by_repo = defaultdict(list)
    for e in original:
        key = assignment_key(e)
        if not grouped[key]:
            raise ValueError("empty assignment candidate group")
        by_repo[(e["repository_id"], e["base_commit_full"])].append(key)
    rows = []
    for (repo, base), keys in sorted(by_repo.items()):
        mandatory = set().union(*(set.intersection(*grouped[k]) for k in keys))
        # For each group at least min |candidate \ mandatory| additional tasks
        # are required; take maximum, because additional tasks may be shared.
        extra = max(min(len(tasks - mandatory) for tasks in grouped[k]) for k in keys)
        bound = max(max(k[2] for k in keys), len(mandatory) + extra)
        rows.append({"repository_id": repo, "base_commit_full": base, "bound": bound,
                     "mandatory_tasks": len(mandatory), "max_N": max(k[2] for k in keys),
                     "candidate_groups": len(keys)})
    return {"bound": sum(r["bound"] for r in rows), "per_repository": rows,
            "scope": "finite validated candidate pool with fixed assignments; dropping diversity constraints is a relaxation",
            "derivation": "sum over disjoint repositories max(max_N, mandatory-union size + max_group min_candidate additional tasks outside mandatory union)"}


def structure_distance(a, b):
    n = a["N"]
    ca, cb = a["component_sizes"], b["component_sizes"]
    size = max(len(ca), len(cb))
    component = sum(abs(x - y) for x, y in zip(ca + [0] * (size - len(ca)), cb + [0] * (size - len(cb)))) / n
    return (abs(a["delta"] - b["delta"]) + abs(a["rho"] - b["rho"])
            + abs(a["lcc_fraction"] - b["lcc_fraction"]) + component)


def jaccard(a, b):
    return len(a & b) / len(a | b)


def optimize(original, pool, budget, mode, settings):
    started = time.perf_counter()
    if mode not in {"minimal-churn", "minimum-unique-task", "balanced"}:
        raise ValueError("unknown optimization mode")
    options = defaultdict(dict)
    for row in pool + original:
        if not row.get("source_refs"):
            continue
        options[assignment_key(row)][row["episode_id"]] = row
    options = {k: sorted(v.values(), key=lambda e: e["episode_id"]) for k, v in options.items()}
    selected = list(original)
    sets = {e["episode_id"]: set(e["task_ids"]) for e in pool + original}
    counts = Counter(t for e in selected for t in e["task_ids"])
    before_counts = counts.copy()
    before_square = sum(c * c for c in counts.values())
    square = before_square
    total = sum(counts.values())
    max_square = before_square / (1 - settings["max_effective_diversity_loss_fraction"])
    repo_indices = defaultdict(list)
    for i, row in enumerate(selected):
        repo_indices[row["repository_id"]].append(i)
    pair_count = sum(len(ii) * (len(ii) - 1) // 2 for ii in repo_indices.values())
    pair_sum = sum(jaccard(sets[selected[i]["episode_id"]], sets[selected[j]["episode_id"]])
                   for ii in repo_indices.values() for i, j in itertools.combinations(ii, 2))
    max_pair_sum = pair_sum + settings["max_mean_within_repo_jaccard_increase"] * pair_count
    log, rejection_counts = [], Counter()
    considered, iteration = 0, 0
    initial_unique = len(counts)
    bound = lower_bound(original, pool + original)
    termination = "MAX_PASSES"
    for iteration in range(settings["max_passes"]):
        if len(counts) <= budget and mode != "minimum-unique-task":
            termination = "BUDGET_MET"
            break
        best = None
        for index, current in enumerate(selected):
            oldset = sets[current["episode_id"]]
            for trial in options[assignment_key(current)]:
                if trial["episode_id"] == current["episode_id"]:
                    continue
                considered += 1
                newset = sets[trial["episode_id"]]
                removed, added = oldset - newset, newset - oldset
                saving = sum(counts[t] == 1 for t in removed) - sum(counts[t] == 0 for t in added)
                if saving <= 0:
                    rejection_counts["NO_UNIQUE_TASK_IMPROVEMENT"] += 1
                    continue
                if any(counts[t] + 1 > before_counts[t] + settings["max_reuse_increase"] for t in added):
                    rejection_counts["TASK_REUSE_CAP"] += 1
                    continue
                new_square = square + sum(2 * counts[t] + 1 for t in added) + sum(-2 * counts[t] + 1 for t in removed)
                if new_square > max_square + 1e-10:
                    rejection_counts["EFFECTIVE_DIVERSITY_FLOOR"] += 1
                    continue
                reference = original[index]
                if mode == "balanced" and (abs(reference["delta"] - trial["delta"]) > settings["max_delta_change_balanced"] or abs(reference["rho"] - trial["rho"]) > settings["max_rho_change_balanced"]):
                    rejection_counts["BALANCED_METRIC_DRIFT_CAP"] += 1
                    continue
                pair_delta = sum(jaccard(newset, sets[selected[j]["episode_id"]]) - jaccard(oldset, sets[selected[j]["episode_id"]]) for j in repo_indices[current["repository_id"]] if j != index)
                if pair_sum + pair_delta > max_pair_sum + 1e-10:
                    rejection_counts["CROSS_SLOT_JACCARD_CAP"] += 1
                    continue
                drift = structure_distance(reference, trial)
                churn_increment = int(trial["episode_id"] != reference["episode_id"]) - int(current["episode_id"] != reference["episode_id"])
                score = (-saving, churn_increment, drift, new_square, pair_delta, index, trial["episode_id"])
                if mode == "balanced":
                    score = (-saving / (1 + 8 * drift), churn_increment, drift, -saving, new_square, index, trial["episode_id"])
                if best is None or score < best[0]:
                    best = (score, index, trial, saving, new_square, pair_delta, removed, added)
        if best is None:
            termination = "COORDINATE_LOCAL_OPTIMUM_WITH_DIVERSITY_GUARDS"
            break
        _, index, trial, saving, square, pair_delta, removed, added = best
        current = selected[index]
        for t in removed:
            counts[t] -= 1
            if not counts[t]:
                del counts[t]
        counts.update(added)
        selected[index] = trial
        pair_sum += pair_delta
        log.append({"step": len(log) + 1, "assignment_index": index,
                    "repository_id": trial["repository_id"], "N": trial["N"], "tier": trial["tier"],
                    "before_episode_id": current["episode_id"], "after_episode_id": trial["episode_id"],
                    "unique_task_reduction": saving, "unique_tasks_after": len(counts),
                    "structural_distance_from_original": structure_distance(original[index], trial),
                    "reason": "valid same-assignment episode reduces task union subject to explicit diversity guards"})
    # Remove avoidable churn while retaining budget. This is deterministic repair,
    # not a certificate of global minimum replacement count.
    if mode != "minimum-unique-task" and len(counts) <= budget:
        for index in reversed(range(len(selected))):
            if selected[index]["episode_id"] == original[index]["episode_id"]:
                continue
            trial_selection = selected[:]
            trial_selection[index] = original[index]
            trial_counts = Counter(t for e in trial_selection for t in e["task_ids"])
            trial_pairs = sum(jaccard(sets[trial_selection[i]["episode_id"]], sets[trial_selection[j]["episode_id"]]) for ii in repo_indices.values() for i, j in itertools.combinations(ii, 2))
            if len(trial_counts) <= budget and sum(c * c for c in trial_counts.values()) <= max_square and trial_pairs <= max_pair_sum and all(c <= before_counts[t] + settings["max_reuse_increase"] for t, c in trial_counts.items()):
                selected, counts, pair_sum = trial_selection, trial_counts, trial_pairs
    churn = sum(a["episode_id"] != b["episode_id"] for a, b in zip(original, selected))
    result = {"mode": mode, "status": "BUDGET_MET" if len(counts) <= budget else "NOT_MET_ON_CURRENT_CANDIDATE_POOL",
              "unique_tasks_before": initial_unique, "unique_tasks_after": len(counts), "changed_assignments": churn,
              "termination_reason": termination, "candidate_replacements_evaluated": considered,
              "rejected_replacements": dict(rejection_counts), "iterations": iteration + 1,
              "lower_bound": bound, "unique_task_absolute_gap": len(counts) - bound["bound"],
              "unique_task_relative_gap_upper_bound": (len(counts) - bound["bound"]) / max(1, len(counts)),
              "optimality": "NOT_PROVEN; deterministic bounded coordinate search; lower bound is a relaxation",
              "minimal_churn_lower_bound": math.ceil(max(0, initial_unique - budget) / max(e["N"] for e in original)),
              "task_reuse_cap": "count_after(task)<=count_before(task)+max_reuse_increase",
              "diversity_guards": settings, "log": log, "runtime_seconds": time.perf_counter() - started}
    return selected, result


def twin_candidates(ctx, references):
    """Same-footprint task substitutions preserve every induced graph metric."""
    by_signature = defaultdict(list)
    selected_tasks = {t for e in ctx.original for t in e["task_ids"]}
    usage = Counter(t for e in ctx.original for t in e["task_ids"])
    for task in sorted(selected_tasks):
        row = ctx.nodes[task]
        by_signature[(row["repository_id"], tuple(sorted(set(row["target_files"]))))].append(task)
    candidates = []
    for e in references:
        for attempt in range(ctx.config["optimizer"]["targeted_generation_per_assignment"]):
            ids = set(e["task_ids"])
            for outgoing in sorted(e["task_ids"], key=lambda t: (usage[t], digest([ctx.config["seed"], attempt, t]))):
                signature = (e["repository_id"], tuple(sorted(set(ctx.nodes[outgoing]["target_files"]))))
                available = [t for t in by_signature[signature] if t not in ids and usage[t] > usage[outgoing]]
                if available:
                    incoming = min(available, key=lambda t: (-usage[t], digest([attempt, t])))
                    ids.remove(outgoing)
                    ids.add(incoming)
            if ids == set(e["task_ids"]):
                continue
            candidate = validate_episode({"repository_id": e["repository_id"], "base_commit_full": e["base_commit_full"], "N": e["N"], "tier": e["tier"], "task_ids": sorted(ids)}, ctx.nodes, ctx.bases)
            candidate.update(stratum=e["stratum"], source_refs=e["source_refs"] + ["generated:same-footprint substitution"], source_weight=1, construction_seed=str(ctx.config["seed"]), origin="revision_structural_twins", base_resolution="pinned_freeze",
                             template_episode_id=e["episode_id"], generation_attempt=attempt,
                             seed_namespace=ctx.config["seed_namespace"] + ".structural_twins")
            candidates.append(candidate)
    return sorted({e["episode_id"]: e for e in candidates}.values(), key=lambda r: r["episode_id"])


def remap_runs(ctx, selected, mode):
    mapping = {a["episode_id"]: b["episode_id"] for a, b in zip(ctx.original, selected)}
    candidate_design_id = digest([ctx.design_id, mode, sorted(mapping.items())])
    runs = [{**r, "source_design_id": r["design_id"], "design_id": candidate_design_id,
             "episode_id": mapping[r["episode_id"]], "artifact_status": "CANDIDATE_NOT_PROMOTED"} for r in ctx.runs]
    return runs, candidate_design_id


def publish_mode(ctx, selected, report):
    mode = report["mode"]
    dest = ctx.out / "data/candidates" / mode
    validation = validate_selection(ctx.original, selected, ctx.nodes, ctx.bases,
                                    ctx.config["task_budget"] if report["status"] == "BUDGET_MET" else None)
    runs, candidate_id = remap_runs(ctx, selected, mode)
    slots = list({r["workload_slot_id"]: r for r in runs}.values())
    reuse, tasks, pairs = reuse_audit(selected, slots)
    before, _, _ = reuse_audit(ctx.original, ctx.slots)
    diff = []
    for a, b in zip(ctx.original, selected):
        if a["episode_id"] == b["episode_id"]:
            continue
        diff.append({"repository_id": a["repository_id"], "base_commit_full": a["base_commit_full"], "N": a["N"], "tier": a["tier"], "source_episode_id": a["source_episode_id"], "before_canonical_episode_id": a["episode_id"], "after_episode_id": b["episode_id"],
                     "tasks_removed_from_episode": sorted(set(a["task_ids"]) - set(b["task_ids"])), "tasks_added_to_episode": sorted(set(b["task_ids"]) - set(a["task_ids"])), "episode_task_jaccard": jaccard(set(a["task_ids"]), set(b["task_ids"])),
                     **{f"{k}_before": a[k] for k in METRICS}, **{f"{k}_after": b[k] for k in METRICS},
                     "component_sizes_before": a["component_sizes"], "component_sizes_after": b["component_sizes"], "source_refs": b["source_refs"], "reason": "episode selection to satisfy task budget under unchanged repo/base/N/absolute-tier assignment"})
    cell_drift = []
    for n, tier in itertools.product((4, 8, 16, 32, 64), ("LOW", "MEDIUM", "HIGH")):
        aa = [e for e in ctx.original if e["N"] == n and e["tier"] == tier]
        bb = [e for e in selected if e["N"] == n and e["tier"] == tier]
        row = {"N": n, "tier": tier, "assignments_before": len(aa), "assignments_after": len(bb),
               "changed_episodes": sum(r["N"] == n and r["tier"] == tier for r in diff),
               "repo_set_changed": {e["repository_id"] for e in aa} != {e["repository_id"] for e in bb},
               "stratum_before": dict(Counter(e["stratum"] for e in aa)), "stratum_after": dict(Counter(e["stratum"] for e in bb))}
        for metric in METRICS:
            va, vb = sorted(e[metric] for e in aa), sorted(e[metric] for e in bb)
            row[f"{metric}_mean_change"] = sum(vb) / len(vb) - sum(va) / len(va) if va else None
            row[f"{metric}_wasserstein1"] = sum(abs(a - b) for a, b in zip(va, vb)) / len(va) if va else None
        row["mean_component_structure_L1"] = sum(structure_distance(a, b) for a, b in zip(ctx.original, selected) if a["N"] == n and a["tier"] == tier) / len(aa) if aa else None
        cell_drift.append(row)
    report.update(candidate_design_id=candidate_id, hard_constraint_validation=validation,
                  reuse_before=before, reuse_after=reuse,
                  effective_diversity_change_fraction=reuse["effective_diversity_inverse_simpson"] / before["effective_diversity_inverse_simpson"] - 1,
                  mean_within_repo_jaccard_change=reuse["pairwise_jaccard_within_repo"]["mean"] - before["pairwise_jaccard_within_repo"]["mean"],
                  workload_slots=len(slots), scenario_rows=len(runs), unique_episodes=len({e["episode_id"] for e in selected}),
                  promotion="FORBIDDEN_PENDING_SUPERVISOR_APPROVAL", preserves_target20=True,
                  known_shortfall_note="preserves 288 current assignments and 1728 slots; does not fill missing 12 assignments/72 slots to original 300/1800 target")
    write_rows(dest / "episode_manifest.parquet", selected)
    write_rows(dest / "run_manifest.parquet", runs)
    write_rows(dest / "task_pool_candidate.parquet", [{"task_id": t, "repository_id": ctx.nodes[t]["repository_id"], "base_commit_full": ctx.nodes[t]["base_commit_full"]} for t in sorted({t for e in selected for t in e["task_ids"]})])
    write_rows(dest / "task_reuse.csv", tasks)
    write_rows(dest / "pairwise_jaccard.parquet", pairs)
    write_rows(dest / "manifest_diff.jsonl", diff)
    write_rows(dest / "structural_drift_by_cell.csv", cell_drift)
    write_rows(dest / "metric_distributions.csv", distributions(selected, mode))
    write_json(ctx.out / "reports" / f"optimization_{mode}.json", report)


def run_optimization(ctx):
    source = ctx.out / "data/post_search_witnesses.parquet"
    pool = read_rows(source) if source.exists() else ctx.pool
    valid = []
    for e in pool:
        validate_episode(e, ctx.nodes, ctx.bases)
        if e.get("source_refs"):
            valid.append(e)
    results, generation = [], []
    for mode in ctx.config["optimizer"]["modes"]:
        chosen, report = optimize(ctx.original, valid, ctx.config["task_budget"], mode, ctx.config["optimizer"])
        report["candidate_pool_size"] = len(valid)
        report["candidate_generation"] = "NOT_NEEDED"
        if report["status"] != "BUDGET_MET":
            if not generation:
                generation = twin_candidates(ctx, ctx.original)
                write_rows(ctx.out / "data/targeted_budget_candidates.parquet", generation)
            chosen, second = optimize(ctx.original, valid + generation, ctx.config["task_budget"], mode, ctx.config["optimizer"])
            second["existing_pool_attempt"] = report
            second["candidate_generation"] = {"method": "same_footprint_twins", "count": len(generation), "bounded_attempts_per_assignment": ctx.config["optimizer"]["targeted_generation_per_assignment"]}
            report = second
            if report["status"] != "BUDGET_MET":
                report["status"] = "NOT_MET_AFTER_BOUNDED_TARGETED_SEARCH"
        publish_mode(ctx, chosen, report)
        results.append({k: report[k] for k in ("mode", "status", "unique_tasks_before", "unique_tasks_after", "changed_assignments", "optimality", "unique_task_absolute_gap", "unique_task_relative_gap_upper_bound", "effective_diversity_change_fraction", "mean_within_repo_jaccard_change", "candidate_generation", "candidate_design_id")})
    summary = {"schema": "pact.swesmith-budget-optimization/v1", "design_id": ctx.design_id,
               "task_budget": ctx.config["task_budget"], "source_unique_tasks": 3090, "modes": results,
               "solver": "deterministic bounded coordinate optimization; no exact solver dependency installed",
               "optimization_scope": "fixed current assignment set, absolute tiers; missing target-20 assignments remain explicit",
               "candidate_pool_size": len(valid), "promoted": False}
    write_json(ctx.out / "reports/task_budget_optimization_report.json", summary)
    return summary
