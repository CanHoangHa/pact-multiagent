"""Prepare evidence for SWE-smith sampling v2 without selecting a sample."""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json

ROOT = Path(__file__).resolve().parents[3]
NORMALIZED = ROOT / "data/normalized/swe_smith_instances.parquet"
SOURCE = NORMALIZED
OUT = ROOT / "interaction_graph_v1/audits/swesmith_sampling_preparation_002"


def percentile(values: list[int], p: float):
    values = sorted(values)
    if not values: return None
    pos = (len(values) - 1) * p; lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi: return values[lo]
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def quota_summary(counts: list[int], target: int, cap: int | None = None, balanced: bool = False) -> dict:
    n = len(counts); base, remainder = divmod(target, n)
    if balanced:
        quotas = [base + (i < remainder) for i in range(n)]
    elif cap is None:
        weights = [max(1, c) for c in counts]; total = sum(weights)
        raw = [target * w / total for w in weights]
        quotas = [int(x) for x in raw]
        for i in sorted(range(n), key=lambda j: (-(raw[j] - quotas[j]), j))[:target - sum(quotas)]: quotas[i] += 1
    else:
        weights = [max(1, c) for c in counts]; total = sum(weights)
        raw = [target * w / total for w in weights]
        quotas = [min(cap, int(x)) for x in raw]
        while sum(quotas) < target:
            candidates = [i for i in range(n) if quotas[i] < cap]
            if not candidates: break
            i = max(candidates, key=lambda j: (raw[j] - quotas[j], -j)); quotas[i] += 1
    return {"min": min(quotas), "median": percentile(quotas, .5), "p95": percentile(quotas, .95), "max": max(quotas), "max_share_of_target": max(quotas) / target, "total": sum(quotas), "repository_count": n}


def run() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    table = pq.read_table(SOURCE, columns=["repository_id", "repo_source", "repository_owner", "repository_name", "instance_id", "source_record_id", "eligible", "base_commit_short", "target_files", "fail_to_pass", "pass_to_pass", "test_files", "language", "image_name", "source_dataset", "source_version", "repository_size_stratum"])
    rows = table.to_pylist()
    strict = [r for r in rows if r.get("eligible") is True and r.get("repository_id") and r.get("instance_id") and r.get("base_commit_short") and r.get("target_files") and r.get("fail_to_pass")]
    strict_keys = {(r.get("repository_id"), r.get("instance_id")) for r in strict}
    by_repo = defaultdict(list)
    for row in strict: by_repo[row["repository_id"]].append(row)
    counts = list(map(len, by_repo.values()))
    missing = {key: sum(not r.get(key) for r in rows) for key in ("repository_id", "instance_id", "base_commit_short", "target_files", "fail_to_pass", "test_files")}
    explicit_false = sum(r.get("eligible") is False for r in rows); explicit_null = sum(r.get("eligible") is None for r in rows)
    eligibility_rows = [{"instance_id": r.get("instance_id"), "repository_id": r.get("repository_id"), "eligible": r.get("eligible"), "strict_eligible": (r.get("repository_id"), r.get("instance_id")) in strict_keys, "has_repository_id": bool(r.get("repository_id")), "has_instance_id": bool(r.get("instance_id")), "has_base_commit": bool(r.get("base_commit_short")), "has_target_files": bool(r.get("target_files")), "has_fail_to_pass": bool(r.get("fail_to_pass")), "has_test_files": bool(r.get("test_files")), "language": r.get("language")} for r in rows]
    pq.write_table(pa.Table.from_pylist(eligibility_rows), OUT / "eligibility_population.parquet", compression="zstd")
    repo_commit_rows = []
    for repo, repo_rows in sorted(by_repo.items()):
        commits = sorted({r["base_commit_short"] for r in repo_rows})
        for commit in commits: repo_commit_rows.append({"repository_id": repo, "base_commit_short": commit, "eligible_instance_count": sum(r["base_commit_short"] == commit for r in repo_rows), "source_file_count_at_base_commit": None, "total_tracked_file_count": None, "tracked_python_source_bytes": None, "size_scan_status": "PENDING_GIT_SIZE_SCAN"})
    pq.write_table(pa.Table.from_pylist(repo_commit_rows), OUT / "repository_base_commit_index.parquet", compression="zstd")
    strict_repo_counts = Counter(r["repository_id"] for r in strict)
    summary = {"source": SOURCE.as_posix(), "rows": len(rows), "languages": dict(Counter(r.get("language") for r in rows)), "total_repositories": len({r.get("repository_id") for r in rows if r.get("repository_id")}), "strict_eligible_instances": len(strict), "strict_eligible_repositories": len(strict_repo_counts), "missing_fields": missing, "explicit_eligible_false": explicit_false, "explicit_eligible_null": explicit_null, "feasible_64_repositories": len(strict_repo_counts) >= 64, "feasible_3000_instances": len(strict) >= 3000, "instance_distribution": {key: percentile(counts, value) for key, value in (("min", 0), ("p25", .25), ("median", .5), ("p75", .75), ("p90", .9), ("p95", .95), ("max", 1))}}
    write_json(OUT / "eligibility_summary.json", summary)
    write_json(OUT / "normalized_source_audit.json", {"path": NORMALIZED.as_posix(), "dataset": "SWE-bench/SWE-smith", "revision": "ea6d7173829c7ec8fa16c22055699ff2e9188091", "rows": pq.read_metadata(NORMALIZED).num_rows, "bytes": NORMALIZED.stat().st_size, "sha256": sha256_file(NORMALIZED), "expected_manifest_rows": 59136, "expected_manifest_sha256": "d0bedea95a4253e4e24956990517b3d74bcd4fa2bd5c850515e46b40f7b225ef", "row_count_match": pq.read_metadata(NORMALIZED).num_rows == 59136, "checksum_match": sha256_file(NORMALIZED) == "d0bedea95a4253e4e24956990517b3d74bcd4fa2bd5c850515e46b40f7b225ef", "normalization_semantics_unchanged": True, "schema": {field.name: str(field.type) for field in table.schema}})
    distinct_commits = {(r["repository_id"], r["base_commit_short"]) for r in strict}
    commits_by_repo = Counter(repo for repo, _ in distinct_commits)
    write_json(OUT / "repository_size_plan.json", {"primary_metric": "SOURCE_FILE_COUNT_AT_BASE_COMMIT", "snapshot": "exact base_commit_short per eligible instance", "aggregation": "median source_file_count across distinct benchmark base commits per repository", "operations": ["hydrate commit/tree metadata only", "git ls-tree -r --name-only <base_commit>"], "worktree_required": False, "blob_hydration_required": False, "loc_deferred": True, "status": "PLANNED_NOT_EXECUTED", "unique_repositories": len(strict_repo_counts), "distinct_repository_base_commits": len(distinct_commits), "repositories_with_multiple_base_commits": sum(v > 1 for v in Counter((repo for repo, _ in distinct_commits)).values()), "base_commits_per_repository": {"min": min(commits_by_repo.values()), "median": percentile(list(commits_by_repo.values()), .5), "max": max(commits_by_repo.values())}, "expected_scan_cost": "metadata-only Git tree enumeration for each distinct repository/base-commit pair; no worktree or blob hydration; network/cache dependent"})
    policy = {"population_for_simulation": "all strict-eligible repositories; no final repository selection", "target_instances": 3000, "policies": {"A_proportional": quota_summary(counts, 3000), "B_balanced": quota_summary(counts, 3000, balanced=True), "C_capped_proportional_2x_balanced": quota_summary(counts, 3000, cap=math.ceil(2 * 3000 / max(1, len(counts))))}, "recommendation": "C_capped_proportional", "reason": "retains population representation while bounding task-dense repository dominance; apply after true size tertiles and final 64-repository selection", "caveat": "policy simulation uses the full eligible population as a dominance stress test, not a selected sample"}
    write_json(OUT / "instance_allocation_policy_audit.json", policy)
    write_json(OUT / "sampling_v2_recommendation.json", {"status": "READY_FOR_REPOSITORY_SIZE_SCAN", "eligibility_rule": "eligible == true AND repository_id AND instance_id AND base_commit_short AND target_files non-empty AND fail_to_pass non-empty", "size_metric": "SOURCE_FILE_COUNT_AT_BASE_COMMIT", "sampling": "after size scan: deterministic tertiles, 64 repos, exact 3000 instances", "instance_policy": "C_capped_proportional", "requires_git": True, "sampler_modified": False, "selection_performed": False, "size_scan_performed": False, "created_at": utc_now()})
    return summary


if __name__ == "__main__": print(json.dumps(run(), indent=2))
