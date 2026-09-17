"""Re-extract scoped COCHANGE edges with commit-level temporal provenance."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from .workload_revision.core import read_rows, sha256, write_json, write_rows


COMMIT_LINE = re.compile(r"^[0-9a-f]{40}\t")
SCHEMA = "pact.swesmith-cochange-graph-temporal/v2"


HISTORY_POLICIES = ("replacement_aware", "original_dag")


def _git(repo: Path, *args: str, git_history_policy: str = "replacement_aware") -> str:
    if git_history_policy not in HISTORY_POLICIES:
        raise ValueError(f"unknown git history policy: {git_history_policy}")
    prefix = ["git"]
    if git_history_policy == "original_dag":
        prefix.append("--no-replace-objects")
    result = subprocess.run([*prefix, "--git-dir", str(repo), *args], check=True, capture_output=True, text=True)
    return result.stdout


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _history(repo: Path, base: str, scoped: set[str], *, git_history_policy: str = "replacement_aware") -> tuple[list[dict[str, Any]], datetime]:
    text = _git(repo, "log", "--root", "--no-renames", "--name-only", "--format=%H%x09%cI%x09%P", base, git_history_policy=git_history_policy)
    commits: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in text.splitlines():
        if COMMIT_LINE.match(line):
            if current is not None:
                current["files"] = sorted(set(current["files"]) & scoped)
                commits.append(current)
            commit, timestamp, parents = line.split("\t", 2)
            current = {"commit": commit, "timestamp": _parse_timestamp(timestamp), "parents": parents.split() if parents else [], "files": []}
        elif current is not None and line.strip():
            current["files"].append(line.replace("\\", "/"))
    if current is not None:
        current["files"] = sorted(set(current["files"]) & scoped)
        commits.append(current)
    cutoff = _parse_timestamp(_git(repo, "show", "-s", "--format=%cI", base, git_history_policy=git_history_policy).strip())
    return commits, cutoff


def reextract_temporal(*, episodes: Path, h_nodes: Path, extraction_manifest: Path, repo_cache: Path, output_root: Path, root: Path | None = None, git_history_policy: str = "replacement_aware") -> dict[str, Any]:
    if git_history_policy not in HISTORY_POLICIES:
        raise ValueError(f"unknown git history policy: {git_history_policy}")
    root = (root or Path.cwd()).resolve()
    episodes, h_nodes, extraction_manifest, repo_cache, output_root = tuple(path.resolve() for path in (episodes, h_nodes, extraction_manifest, repo_cache, output_root))
    for path in (episodes, h_nodes, extraction_manifest, repo_cache):
        if not path.exists():
            raise FileNotFoundError(path)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    episode_rows = read_rows(episodes, ["episode_id", "repository_id", "base_commit_full", "task_ids"])
    node_rows = read_rows(h_nodes, ["instance_id", "repository_id", "base_commit_full", "target_files"])
    nodes = {row["instance_id"]: row for row in node_rows}
    scoped: dict[str, set[str]] = defaultdict(set)
    for episode in episode_rows:
        for task_id in episode["task_ids"]:
            node = nodes[task_id]
            scoped[episode["repository_id"]].update(str(x).replace("\\", "/") for x in node["target_files"])
    extraction = {row["repository"]: row for row in read_rows(extraction_manifest)}
    edge_acc: dict[tuple[str, str, str], dict[str, Any]] = {}
    repo_reports = []
    for repo in sorted(scoped):
        source = extraction[repo]
        cache = Path(source["cache_path"])
        if not cache.is_absolute():
            cache = (root / cache).resolve()
        commits, cutoff = _history(cache, source["base_commit_full"], scoped[repo], git_history_policy=git_history_policy)
        ancestor_set = {row["commit"] for row in commits}
        future_ancestry_events = 0
        timestamp_anomaly_events = 0
        event_count = 0
        for commit in commits:
            files = commit["files"]
            if len(files) < 2:
                continue
            kind = "MERGE" if len(commit["parents"]) > 1 else "ORDINARY"
            for left, right in itertools.combinations(files, 2):
                key = (repo, left, right)
                item = edge_acc.setdefault(key, {"repository_id": repo, "resource_a": left, "resource_b": right, "ordinary_joint_commit_count": 0, "merge_joint_commit_count": 0, "joint_commit_count": 0, "evidence_commit_count": 0, "earliest": commit["timestamp"], "latest": commit["timestamp"], "latest_commit": commit["commit"], "future_evidence_count": 0, "evidence_commits": []})
                item["joint_commit_count"] += 1
                item["evidence_commit_count"] += 1
                item["evidence_commits"].append(commit["commit"])
                item["ordinary_joint_commit_count" if kind == "ORDINARY" else "merge_joint_commit_count"] += 1
                if commit["timestamp"] < item["earliest"]:
                    item["earliest"] = commit["timestamp"]
                if commit["timestamp"] >= item["latest"]:
                    item["latest"], item["latest_commit"] = commit["timestamp"], commit["commit"]
                if commit["commit"] not in ancestor_set:
                    item["future_evidence_count"] += 1
                    future_ancestry_events += 1
                if commit["timestamp"] > cutoff:
                    item.setdefault("timestamp_after_cutoff_count", 0)
                    item["timestamp_after_cutoff_count"] += 1
                    timestamp_anomaly_events += 1
                event_count += 1
        repo_reports.append({"repository_id": repo, "base_commit_full": source["base_commit_full"], "cutoff_timestamp_utc": cutoff.isoformat().replace("+00:00", "Z"), "ancestor_commits": len(commits), "scoped_resources": len(scoped[repo]), "scoped_pair_events": event_count, "future_ancestry_events": future_ancestry_events, "timestamp_after_cutoff_events": timestamp_anomaly_events, "status": "PASS" if future_ancestry_events == 0 else "FAIL"})
    edge_rows = []
    for item in sorted(edge_acc.values(), key=lambda x: (x["repository_id"], x["resource_a"], x["resource_b"])):
        repo = item["repository_id"]
        source = extraction[repo]
        a_count = 0
        b_count = 0
        # File marginal counts are reconstructed from all scoped pair events below.
        edge_rows.append({"repository_id": repo, "base_commit_full": source["base_commit_full"], "resource_a": item["resource_a"], "resource_b": item["resource_b"], "population_hash": source["population_hash"], "ordinary_joint_commit_count": item["ordinary_joint_commit_count"], "merge_joint_commit_count": item["merge_joint_commit_count"], "joint_commit_count": item["joint_commit_count"], "file_a_commit_count": a_count, "file_b_commit_count": b_count, "union_commit_count": 0, "cochange_jaccard": 0.0, "weight_candidate": 0.0, "weight_status": "FROZEN_COCHANGE_JACCARD_V1", "evidence_type": "COCHANGE", "evidence_commit_count": item["evidence_commit_count"], "earliest_evidence_timestamp_utc": item["earliest"].isoformat().replace("+00:00", "Z"), "latest_evidence_timestamp_utc": item["latest"].isoformat().replace("+00:00", "Z"), "latest_evidence_commit": item["latest_commit"], "cutoff_commit": source["base_commit_full"], "cutoff_timestamp_utc": next(x["cutoff_timestamp_utc"] for x in repo_reports if x["repository_id"] == repo), "future_evidence_count": item["future_evidence_count"], "timestamp_after_cutoff_count": item.get("timestamp_after_cutoff_count", 0), "evidence_commits": sorted(set(item["evidence_commits"]))})
    # Compute Jaccard from the same scoped evidence stream, using commit sets per file.
    file_commits: dict[tuple[str, str], set[str]] = defaultdict(set)
    for repo in sorted(scoped):
        source = extraction[repo]
        commits, _ = _history(Path(source["cache_path"]), source["base_commit_full"], scoped[repo], git_history_policy=git_history_policy)
        for commit in commits:
            for file in commit["files"]:
                file_commits[(repo, file)].add(commit["commit"])
    for row in edge_rows:
        left = file_commits[(row["repository_id"], row["resource_a"])]
        right = file_commits[(row["repository_id"], row["resource_b"])]
        union = left | right
        row["file_a_commit_count"], row["file_b_commit_count"], row["union_commit_count"] = len(left), len(right), len(union)
        row["cochange_jaccard"] = row["weight_candidate"] = row["joint_commit_count"] / len(union) if union else 0.0
    edge_path = output_root / "cochange_edges_temporal_v2.parquet"
    report_path = output_root / "temporal_extraction_report.json"
    repo_path = output_root / "repository_temporal_support.parquet"
    write_rows(edge_path, edge_rows)
    write_rows(repo_path, repo_reports)
    report = {"schema": SCHEMA, "status": "PASS" if all(x["status"] == "PASS" for x in repo_reports) else "FAIL", "evidence_class": "candidate", "scope": "final episode target resources; ancestor history through base commit", "weight_status": "FROZEN_COCHANGE_JACCARD_V1", "git_history_policy": git_history_policy, "edge_rows": len(edge_rows), "repositories": len(repo_reports), "future_ancestry_events": sum(x["future_ancestry_events"] for x in repo_reports), "timestamp_after_cutoff_events": sum(x["timestamp_after_cutoff_events"] for x in repo_reports), "timestamp_policy": "ancestry membership is authoritative for leakage; commit timestamps are retained as audit metadata and anomalies are reported", "inputs": {"episodes": {"path": _relative(episodes, root), "sha256": sha256(episodes)}, "h_nodes": {"path": _relative(h_nodes, root), "sha256": sha256(h_nodes)}, "extraction_manifest": {"path": _relative(extraction_manifest, root), "sha256": sha256(extraction_manifest)}}, "outputs": {"edges": {"path": _relative(edge_path, root), "sha256": sha256(edge_path)}, "repository_support": {"path": _relative(repo_path, root), "sha256": sha256(repo_path)}}}
    report["report_payload_sha256"] = hashlib.sha256((json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()).hexdigest()
    write_json(report_path, report)
    return report


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--extraction-manifest", type=Path, required=True)
    parser.add_argument("--repo-cache", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--git-history-policy", choices=HISTORY_POLICIES, default="replacement_aware")
    print(json.dumps(reextract_temporal(**vars(parser.parse_args(argv))), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
