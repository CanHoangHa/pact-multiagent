"""Independent file-overlap oracle, strict identities and deterministic IO."""
from __future__ import annotations
import csv
import hashlib
import itertools
import json
import math
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq

NS = (4, 8, 16, 32, 64)
TIERS = ("LOW", "MEDIUM", "HIGH")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_rows(path, columns=None):
    return [r for batch in pq.ParquetFile(path).iter_batches(columns=columns, batch_size=1024) for r in batch.to_pylist()]


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_rows(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".parquet":
        table = pa.Table.from_pylist(rows) if rows else pa.table({"empty": pa.array([], pa.bool_())})
        pq.write_table(table, path, compression="zstd")
    elif path.suffix == ".jsonl":
        path.write_text("".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in rows), encoding="utf-8")
    else:
        keys = list(dict.fromkeys(k for row in rows for k in row))
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=keys or ["empty"])
            writer.writeheader()
            writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in r.items()} for r in rows)


def absolute_tier(m, n):
    if not isinstance(n, int) or not isinstance(m, int) or n <= 0 or not 0 <= m <= n:
        raise ValueError("invalid overlap numerator or N")
    return "LOW" if 3 * m < n else ("MEDIUM" if 3 * m < 2 * n else "HIGH")


def linear_quantile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * fraction
    lo, hi = math.floor(position), math.ceil(position)
    return values[lo] + (position - lo) * (values[hi] - values[lo])


def quantile_tier(delta, q1, q2):
    return "LOW" if delta <= q1 else ("MEDIUM" if delta <= q2 else "HIGH")


def describe(values):
    values = list(values)
    if not values:
        return {"count": 0, "mean": None, "min": None, "p25": None, "median": None, "p75": None, "max": None}
    return {"count": len(values), "mean": sum(values) / len(values), "min": min(values), "p25": linear_quantile(values, .25), "median": linear_quantile(values, .5), "p75": linear_quantile(values, .75), "max": max(values)}


def episode_key(repository_id, base_commit_full, task_ids):
    if not isinstance(task_ids, list) or not task_ids or any(not isinstance(t, str) or not t for t in task_ids):
        raise ValueError("task IDs must be a nonempty list of strings")
    if len(task_ids) != len(set(task_ids)):
        raise ValueError("duplicate task ID before deduplication")
    if not repository_id or not re.fullmatch(r"[0-9a-f]{40}", base_commit_full or ""):
        raise ValueError("full pinned 40-character base commit required")
    return repository_id, base_commit_full, tuple(sorted(task_ids))


def metrics(task_ids, targets):
    """Reconstruct induced H directly from target files, not persisted metrics."""
    if not task_ids or len(task_ids) != len(set(task_ids)):
        raise ValueError("empty episode or duplicate task")
    adj = {t: set() for t in task_ids}
    files = {t: set(targets[t]) for t in task_ids}
    for a, b in itertools.combinations(task_ids, 2):
        if files[a] & files[b]:
            adj[a].add(b)
            adj[b].add(a)
    degrees = sorted(map(len, adj.values()))
    unseen, components = set(task_ids), []
    while unseen:
        stack = [min(unseen)]
        unseen.remove(stack[0])
        size = 0
        while stack:
            node = stack.pop()
            size += 1
            neighbors = adj[node] & unseen
            unseen -= neighbors
            stack.extend(sorted(neighbors))
        components.append(size)
    n, m, q = len(task_ids), sum(d > 0 for d in degrees), sum(degrees) // 2
    return {"N": n, "m": m, "q": q, "delta": m / n, "rho": 2 * q / (n * (n - 1)) if n > 1 else 0.,
            "average_degree": 2 * q / n, "degree_min": min(degrees), "degree_median": linear_quantile(degrees, .5), "degree_max": max(degrees),
            "max_degree_fraction": max(degrees) / (n - 1) if n > 1 else 0., "degrees": degrees, "component_sizes": sorted(components, reverse=True),
            "connected_component_count": len(components), "lcc_fraction": max(components) / n, "isolated_tasks": n - m,
            "distinct_target_file_count": len(set().union(*files.values())), "tier": absolute_tier(m, n)}


def validate_episode(row, nodes, bases):
    repo = row.get("repository_id")
    base = row.get("base_commit_full", row.get("base_commit"))
    ids = row.get("task_ids")
    if ids is None:
        try:
            ids = json.loads(row["task_ids_json"])
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("malformed task IDs") from exc
    key = episode_key(repo, base, ids)
    if repo not in bases or bases[repo] != base:
        raise ValueError("repo/base outside pinned Frozen-64")
    if row.get("N") != len(ids):
        raise ValueError("N differs from task count")
    for task in ids:
        node = nodes.get(task)
        if node is None or (node["repository_id"], node["base_commit_full"]) != (repo, base):
            raise ValueError("task membership/base violation")
    computed = metrics(ids, {t: nodes[t]["target_files"] for t in ids})
    for name in ("m", "q", "delta", "rho", "average_degree", "max_degree_fraction", "lcc_fraction", "connected_component_count"):
        if name in row and row[name] is not None:
            value = row[name]
            if not isinstance(value, (float, int)) or not math.isfinite(value) or abs(value - computed[name]) > 1e-10:
                raise ValueError(f"stale metric {name}: {value} != {computed[name]}")
    if row.get("tier", row.get("absolute_tier", computed["tier"])) != computed["tier"]:
        raise ValueError("tier boundary violation")
    return {**computed, "episode_id": digest(key), "repository_id": repo, "base_commit_full": base, "task_ids": sorted(ids)}


def assignment_key(episode):
    return (episode["repository_id"], episode.get("base_commit_full", episode.get("base_commit")), episode["N"], episode["tier"])


def validate_selection(original, selected, nodes, bases, budget=None):
    if len(original) != len(selected) or Counter(map(assignment_key, original)) != Counter(map(assignment_key, selected)):
        raise ValueError("assignment, repo/base/N/tier coverage changed")
    for row in selected:
        validate_episode(row, nodes, bases)
        if not row.get("source_refs"):
            raise ValueError("candidate missing provenance")
    unique = len({t for row in selected for t in row["task_ids"]})
    if budget is not None and unique > budget:
        raise ValueError("task budget exceeded")
    return {"valid": True, "assignments": len(selected), "unique_tasks": unique}


def reuse_audit(episodes, slots=None):
    counts = Counter(t for e in episodes for t in e["task_ids"])
    task_episodes, by_repo = defaultdict(list), defaultdict(list)
    for e in episodes:
        by_repo[e["repository_id"]].append(e)
        for task in e["task_ids"]:
            task_episodes[task].append(e)
    pairs = []
    for repo, ee in sorted(by_repo.items()):
        for a, b in itertools.combinations(ee, 2):
            sa, sb = set(a["task_ids"]), set(b["task_ids"])
            pairs.append({"repository_id": repo, "episode_a": a["episode_id"], "episode_b": b["episode_id"], "jaccard": len(sa & sb) / len(sa | sb), "shared_tasks": len(sa & sb), "same_N": a["N"] == b["N"], "same_tier": a["tier"] == b["tier"]})
    total = sum(counts.values())
    slot_counts, slot_seeds = Counter(), defaultdict(set)
    lookup = {e["episode_id"]: e for e in episodes}
    for slot in slots or []:
        for task in lookup[slot["episode_id"]]["task_ids"]:
            slot_counts[task] += 1
            slot_seeds[task].add(slot["seed_slot"])
    task_rows = [{"task_id": task, "episode_reuse": count, "workload_slot_reuse": slot_counts.get(task), "distinct_N": len({e["N"] for e in task_episodes[task]}), "distinct_tiers": len({e["tier"] for e in task_episodes[task]}), "distinct_seed_slots": len(slot_seeds[task]) if slots is not None else None} for task, count in sorted(counts.items())]
    summary = {"unique_tasks": len(counts), "task_memberships_episode": total, "reuse_histogram_episode": dict(sorted(Counter(counts.values()).items())), "reuse_histogram_workload_slot": dict(sorted(Counter(slot_counts.values()).items())), "max_episode_reuse": max(counts.values(), default=0), "effective_diversity_inverse_simpson": total * total / sum(c * c for c in counts.values()) if total else 0,
               "effective_diversity_definition": "(sum task episode memberships)^2 / sum task membership counts^2; not outcome effective sample size", "tasks_multiple_N": sum(r["distinct_N"] > 1 for r in task_rows), "tasks_multiple_tiers": sum(r["distinct_tiers"] > 1 for r in task_rows), "tasks_multiple_seed_slots": sum((r["distinct_seed_slots"] or 0) > 1 for r in task_rows), "pairwise_jaccard_within_repo": describe(p["jaccard"] for p in pairs), "cross_repo_pairs_zero_by_identity": len(episodes) * (len(episodes) - 1) // 2 - len(pairs), "source_note": "episode units deduplicated; slots are repeated exposures; capacity scenarios are not additional episodes"}
    return summary, task_rows, pairs
