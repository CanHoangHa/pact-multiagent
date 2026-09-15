"""Bounded structural search with checkable clique-cover certificates and resume."""
from __future__ import annotations
import itertools
import random
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from .audit import support_rows
from .core import absolute_tier, digest, metrics, read_json, sha256, validate_episode, write_json, write_rows


def clique_cover(targets):
    """Partition all tasks into shared-file cliques; size upper-bounds alpha(H)."""
    remaining = set(targets)
    postings = defaultdict(set)
    for task, files in targets.items():
        for name in files:
            postings[name].add(task)
    cover = []
    while remaining:
        choices = [(len(tasks & remaining), f) for f, tasks in postings.items()]
        size, chosen = max(choices, default=(0, ""), key=lambda r: (r[0], r[1]))
        if not size:
            cover.extend({"shared_file": None, "task_ids": [task]} for task in sorted(remaining))
            break
        tasks = sorted(postings[chosen] & remaining)
        cover.append({"shared_file": chosen, "task_ids": tasks})
        remaining.difference_update(tasks)
    return cover


def check_certificate(targets, cover):
    listed = [t for group in cover for t in group["task_ids"]]
    if len(listed) != len(set(listed)) or set(listed) != set(targets):
        return False
    return all(len(group["task_ids"]) == 1 or
               (group["shared_file"] is not None and all(group["shared_file"] in targets[t] for t in group["task_ids"])) for group in cover)


def infeasibility(targets, n, tier, cover):
    if len(targets) < n:
        return {"proven": True, "reason": "eligible_task_count<N", "task_count": len(targets), "N": n}
    allowed = [m for m in range(n + 1) if m != 1 and absolute_tier(m, n) == tier]
    if not allowed:
        return {"proven": True, "reason": "no_attainable_integer_overlap_count", "N": n, "tier": tier}
    if not allowed:
        return {"proven": True, "reason": "no_allowed_overlap_count", "task_count": len(targets), "N": n,
                "allowed_overlap_task_counts": []}
    required_alpha = min(n if m == 0 else n - m + 1 for m in allowed)
    # Isolated vertices plus one positive-degree vertex form an independent set.
    return {"proven": len(cover) < required_alpha, "reason": "clique_cover_upper_bound_on_independence",
            "alpha_upper_bound": len(cover), "required_alpha_lower_bound": required_alpha,
            "allowed_overlap_task_counts": allowed,
            "proof": "For m>0, the N-m isolated tasks plus any one overlapping task form an independent set. At most one task can be chosen from each clique in the certified cover. For m=0 alpha>=N."}


def jobs_for(ctx):
    supported = {(e["repository_id"], e["N"], e["tier"]) for e in ctx.pool}
    jobs, covers = [], {}
    algorithm_hash = digest({p: sha256(__import__("pathlib").Path(__file__).parent / p) for p in ("search.py", "core.py")})
    for repo in sorted(ctx.repos):
        targets = {t: sorted(set(r["target_files"])) for t, r in ctx.nodes.items() if r["repository_id"] == repo}
        cover = clique_cover(targets)
        if not check_certificate(targets, cover):
            raise ValueError("internal invalid clique cover")
        covers[repo] = cover
        for n, tier in ctx.config["search"]["cells"]:
            proof = infeasibility(targets, n, tier, cover)
            existing = (repo, n, tier) in supported
            if existing and proof["proven"]:
                raise ValueError("certificate contradicts validated witness")
            status = "TARGET_MET" if existing else ("SEARCH_SPACE_PROVEN_INFEASIBLE" if proof["proven"] else "PENDING")
            seed = int(digest([ctx.config["seed_namespace"], ctx.config["seed"], repo, n, tier])[:16], 16)
            job = {"repository_id": repo, "base_commit_full": ctx.bases[repo], "N": n, "tier": tier,
                   "targets": targets, "seed": seed, "seed_namespace": ctx.config["seed_namespace"],
                   "budget": ctx.config["search"], "status": status, "proof": proof,
                   "existing_witness": existing, "design_id": ctx.design_id,
                   "population_hash": ctx.resolved["frozen_population_identity"], "algorithm_hash": algorithm_hash}
            job["identity"] = digest(job)
            jobs.append(job)
    return sorted(jobs, key=lambda r: (ctx.config["search"]["cells"].index([r["N"], r["tier"]]), r["repository_id"])), covers


def dry_run(ctx):
    jobs, covers = jobs_for(ctx)
    pending = [j for j in jobs if j["status"] == "PENDING"]
    workers = ctx.config["workers"]
    if not 1 <= workers <= 2:
        raise ValueError("conservative repository concurrency requires workers in [1,2]")
    completed = 0
    for job in pending:
        path = ctx.out / "checkpoints/search" / (job["identity"] + ".json")
        if path.exists() and read_json(path).get("identity") == job["identity"]:
            completed += 1
    result = {"schema": "pact.swesmith-search-estimate/v1", "workers": workers,
              "repository_cell_jobs": len(jobs), "reused_existing_support": sum(j["existing_witness"] for j in jobs),
              "proved_infeasible_jobs": sum(j["status"] == "SEARCH_SPACE_PROVEN_INFEASIBLE" for j in jobs),
              "pending_search_jobs": len(pending) - completed, "compatible_completed_checkpoints": completed,
              "wall_upper_estimate_seconds": (len(pending) - completed) * ctx.config["search"]["max_seconds_per_repository"] / workers,
              "disk_estimate_MiB": 32, "estimate_scope": "incremental search, certificates and ledger; no git hydration or builds",
              "search_budget": ctx.config["search"], "seed_namespace": ctx.config["seed_namespace"],
              "scope": "all eligible N-subsets of fixed repository/base task population", "no_model_outcomes": True}
    write_json(ctx.out / "reports/search_dry_run.json", result)
    write_json(ctx.out / "data/clique_cover_certificates.json", covers)
    return result


def search_job(job):
    started = time.perf_counter()
    targets = {t: set(files) for t, files in job["targets"].items()}
    n, tier, budget = job["N"], job["tier"], job["budget"]
    candidates, evaluated, rejects = {}, 0, Counter()
    best = None
    stop = "SEARCH_EXHAUSTED_WITHIN_BUDGET"
    termination = "RESTART_BUDGET"
    if job["status"] != "PENDING":
        return {k: v for k, v in job.items() if k != "targets"} | {"candidates": [], "candidates_evaluated": 0, "rejections": {}, "runtime_seconds": time.perf_counter() - started, "termination_reason": "EXISTING_VALID_WITNESS" if job["existing_witness"] else "CHECKABLE_CERTIFICATE"}
    rng = random.Random(job["seed"])
    ids = sorted(targets)
    postings = defaultdict(list)
    for task in ids:
        for f in sorted(targets[task]):
            postings[f].append(task)
    allowed = [m for m in range(n + 1) if m != 1 and absolute_tier(m, n) == tier]
    lo, hi = min(allowed), max(allowed)

    def evaluate(selected):
        nonlocal evaluated, best
        evaluated += 1
        mm = metrics(selected, targets)
        distance = max(lo - mm["m"], 0, mm["m"] - hi)
        score = (distance, mm["q"])
        if best is None or score < best[0]:
            best = (score, list(selected), mm)
        if mm["tier"] == tier:
            row = {**mm, "repository_id": job["repository_id"], "base_commit_full": job["base_commit_full"], "task_ids": sorted(selected)}
            candidates[digest(sorted(selected))] = row
        else:
            rejects["OUTSIDE_REQUESTED_TIER"] += 1
        return score

    def exhausted():
        nonlocal termination
        if evaluated >= budget["max_candidates_per_job"]:
            termination = "CANDIDATE_BUDGET"
            return True
        if time.perf_counter() - started >= budget["max_seconds_per_repository"]:
            termination = "WALL_BUDGET"
            return True
        return False

    for restart in range(budget["restarts"]):
        if exhausted() or candidates:
            break
        # Dense core from a common file, padded with mutually disjoint footprints.
        shuffled = ids[:]
        rng.shuffle(shuffled)
        tie = {t: i for i, t in enumerate(shuffled)}
        core_m = hi if restart % 3 else lo
        options = sorted(postings, key=lambda f: (-len(postings[f]), f))
        core = []
        if core_m >= 2:
            usable = [f for f in options if len(postings[f]) >= core_m]
            if usable:
                f = usable[restart % len(usable)]
                core = sorted(postings[f], key=lambda t: (len(targets[t]), tie[t]))[:core_m]
        selected, used = core[:], set().union(*(targets[t] for t in core)) if core else set()
        order = sorted(ids, key=lambda t: (len(targets[t]), tie[t]))
        for task in order:
            if len(selected) == n:
                break
            if task not in selected and not (targets[task] & used):
                selected.append(task)
                used.update(targets[task])
        # If no isolated padding fits, finish a full candidate then bounded local swaps.
        while len(selected) < n:
            remaining = [t for t in ids if t not in selected]
            chosen = min(remaining, key=lambda t: (len(targets[t] & used), tie[t]))
            selected.append(chosen)
            used.update(targets[chosen])
        score = evaluate(selected)
        for _ in range(budget["swap_proposals_per_restart"]):
            if exhausted() or candidates:
                break
            out_index = rng.randrange(n)
            incoming = ids[rng.randrange(len(ids))]
            if incoming in selected:
                rejects["DUPLICATE_SWAP_TASK"] += 1
                continue
            trial = selected[:]
            trial[out_index] = incoming
            trial_score = evaluate(trial)
            if trial_score < score or (trial_score == score and rng.random() < .15):
                selected, score = trial, trial_score
    if candidates:
        stop, termination = "TARGET_MET", "FIRST_VALID_WITNESS"
    result = {k: v for k, v in job.items() if k != "targets"}
    result.update(status=stop, termination_reason=termination, candidates=list(candidates.values()), candidates_evaluated=evaluated, rejections=dict(rejects), best_delta=best[2]["delta"] if best else None, runtime_seconds=time.perf_counter() - started)
    return result


def run_search(ctx):
    jobs, covers = jobs_for(ctx)
    records, pending = [], []
    for job in jobs:
        path = ctx.out / "checkpoints/search" / (job["identity"] + ".json")
        if path.exists():
            result = read_json(path)
            if result.get("identity") != job["identity"]:
                raise ValueError("incompatible checkpoint")
            # Resume is fail-closed on candidate tampering.
            for row in result["candidates"]:
                validate_episode(row, ctx.nodes, ctx.bases)
            records.append(result)
        else:
            pending.append(job)
    def save(result):
        write_json(ctx.out / "checkpoints/search" / (result["identity"] + ".json"), result)
        records.append(result)
    if ctx.config["workers"] == 1:
        for job in pending:
            save(search_job(job))
    else:
        # Only repository jobs run concurrently, with an explicit maximum of two.
        if ctx.config["workers"] != 2:
            raise ValueError("workers must be one or two")
        with ProcessPoolExecutor(max_workers=2) as executor:
            for result in executor.map(search_job, pending, chunksize=1):
                save(result)
    records.sort(key=lambda r: (r["N"], r["tier"], r["repository_id"]))
    found = []
    for result in records:
        for row in result["candidates"]:
            e = validate_episode(row, ctx.nodes, ctx.bases)
            e.update(stratum=ctx.repos[e["repository_id"]]["repository_size_stratum"], source_weight=1,
                     source_refs=[str(ctx.out / "checkpoints/search" / (result["identity"] + ".json"))],
                     construction_seed=str(result["seed"]), origin="revision_targeted_search", base_resolution="pinned_freeze")
            found.append(e)
    merged = {e["episode_id"]: e for e in ctx.pool + found}
    write_rows(ctx.out / "data/search_candidates.parquet", found)
    write_rows(ctx.out / "data/post_search_witnesses.parquet", list(merged.values()))
    write_rows(ctx.out / "data/search_ledger.jsonl", [{k: v for k, v in r.items() if k != "candidates"} | {"valid_candidates": len(r["candidates"])} for r in records])
    support = support_rows(list(merged.values()), ctx)
    summary = []
    for n, tier in ctx.config["search"]["cells"]:
        rr = [r for r in records if r["N"] == n and r["tier"] == tier]
        actual = next(r["repositories"] for r in support if r["N"] == n and r["tier"] == tier)
        maximum = 64 - sum(r["status"] == "SEARCH_SPACE_PROVEN_INFEASIBLE" for r in rr)
        status = "TARGET_MET" if actual >= 20 else ("SEARCH_SPACE_PROVEN_INFEASIBLE" if maximum < 20 else "SEARCH_EXHAUSTED_WITHIN_BUDGET")
        summary.append({"N": n, "tier": tier, "support_repositories": actual, "target_repositories": 20,
                        "shortfall": max(0, 20 - actual), "support_upper_bound_certified": maximum, "status": status,
                        "repository_status_counts": dict(Counter(r["status"] for r in rr)),
                        "evaluated_candidates": sum(r["candidates_evaluated"] for r in rr),
                        "proof_scope": "all N-task subsets of current eligible task metadata at each Frozen-64 pinned full base; fixed target-file overlap definition"})
    result = {"cells": summary, "new_valid_episodes": len(found), "checkpoint_count": len(records),
              "workers": ctx.config["workers"], "resumed_checkpoints": len(records) - len(pending),
              "runtime_sum_repository_seconds": sum(r["runtime_seconds"] for r in records)}
    write_rows(ctx.out / "data/support_absolute_post_search.csv", support)
    write_json(ctx.out / "reports/search_summary.json", result)
    return result
