"""Read-only forensics for the Git DAG used to construct existing COCHANGE rows."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pact_artifact.data.benchmark.concurrent_swe.freeze_interaction_graph import (
    _create_json, audit_graph_rows, read_git_history,
)
from pact_artifact.data.benchmark.concurrent_swe.reextract_cochange_temporal import _history
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import read_rows, sha256


def git(cache, *args):
    return subprocess.run(["git", "--git-dir", str(cache), *args], check=True,
                          capture_output=True, text=True, encoding="utf-8", timeout=180).stdout.strip()


def audit(graph_report: Path, extraction_manifest: Path, root: Path):
    graph = json.loads(graph_report.read_text(encoding="utf-8"))
    edge_path = root / graph["outputs"]["edges"]["path"]
    resource_path = root / graph["outputs"]["resources"]["path"]
    edges, resources = read_rows(edge_path), read_rows(resource_path)
    source = {row["repository"]: row for row in read_rows(extraction_manifest)}
    scope, by_repo = defaultdict(set), defaultdict(list)
    for row in resources:
        scope[row["repository_id"]].add(row["resource"])
    for row in edges:
        by_repo[row["repository_id"]].append(row)
    effective, affected = {}, []
    for number, repo in enumerate(sorted(scope), 1):
        entry = source[repo]
        cache, base = Path(entry["cache_path"]), entry["base_commit_full"]
        if not cache.is_absolute():
            cache = root / cache
        print(f"Replacement audit {number}/{len(scope)}: {repo}", flush=True)
        commits, cutoff = _history(cache, base, scope[repo])
        effective[repo] = {
            "base_commit_full": base, "population_hash": entry["population_hash"],
            "cutoff_timestamp_utc": cutoff.isoformat().replace("+00:00", "Z"),
            "ancestors": set(git(cache, "rev-list", base).splitlines()),
            "commits": [{**item, "timestamp": item["timestamp"].isoformat().replace("+00:00", "Z")}
                        for item in commits],
        }
        refs = git(cache, "for-each-ref", "--format=%(refname) %(objectname)", "refs/replace")
        graft_path = cache / "info" / "grafts"
        if not refs and not graft_path.exists():
            continue
        raw = read_git_history(cache, base, entry["population_hash"], scope[repo])
        files = defaultdict(set)
        for commit in raw["commits"]:
            for name in commit["files"]:
                files[name].add(commit["commit"])
        mentions, outside, changed_weights, disappeared = 0, set(), 0, 0
        affected_pairs = []
        for row in by_repo[repo]:
            left, right = files[row["resource_a"]], files[row["resource_b"]]
            joint, union = left & right, left | right
            weight = len(joint) / len(union) if union else 0.0
            extra = set(row["evidence_commits"]) - raw["ancestors"]
            mentions += len(extra)
            outside.update(extra)
            changed_weights += weight != row["cochange_jaccard"]
            disappeared += not joint
            if extra or weight != row["cochange_jaccard"]:
                affected_pairs.append({
                    "resource_a": row["resource_a"], "resource_b": row["resource_b"],
                    "stored_joint_commits": row["joint_commit_count"], "raw_dag_joint_commits": len(joint),
                    "stored_weight": row["cochange_jaccard"], "raw_dag_weight": weight,
                    "evidence_commits_outside_raw_ancestry": sorted(extra),
                })
        affected.append({
            "repository_id": repo, "base_commit_full": base,
            "replacement_refs": [{"ref": line.split()[0], "replacement_object": line.split()[1]}
                                 for line in refs.splitlines()],
            "legacy_grafts_sha256": sha256(graft_path) if graft_path.exists() else None,
            "raw_ancestor_commits": len(raw["ancestors"]),
            "effective_ancestor_commits": len(effective[repo]["ancestors"]),
            "stored_evidence_mentions_outside_raw_ancestry": mentions,
            "unique_stored_evidence_commits_outside_raw_ancestry": sorted(outside),
            "edges_with_different_raw_dag_weight": changed_weights,
            "edges_absent_from_raw_dag": disappeared,
            "affected_edges": affected_pairs,
        })
    result = audit_graph_rows(edges, resources, scope, effective)
    return {
        "schema": "pact.interaction-graph-git-replacement-forensics/v1",
        "evidence_class": "audit_only", "execution_status": "NOT_RUN",
        "scientific_inputs_modified": False,
        "effective_history_row_validation": "PASS",
        "effective_history_counts": {key: value for key, value in result.items() if key != "repository_audit"},
        "promotion_status": "BLOCKED_PENDING_GIT_HISTORY_POLICY" if affected else "NO_REPLACEMENT_REFS_FOUND",
        "repositories_with_replacement_or_graft_state": len(affected),
        "stored_evidence_mentions_outside_raw_ancestry": sum(
            row["stored_evidence_mentions_outside_raw_ancestry"] for row in affected),
        "edges_with_different_raw_dag_weight": sum(row["edges_with_different_raw_dag_weight"] for row in affected),
        "edges_absent_from_raw_dag": sum(row["edges_absent_from_raw_dag"] for row in affected),
        "affected_repositories": affected,
        "inputs": {"graph_report_sha256": sha256(graph_report), "graph_edges_sha256": sha256(edge_path),
                   "resource_inventory_sha256": sha256(resource_path),
                   "extraction_manifest_sha256": sha256(extraction_manifest)},
        "statement": "Stored rows match effective Git history. Replacement/graft provenance and its admissibility must be decided explicitly before certifying raw historical ancestry.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("graph-report", "extraction-manifest", "root", "report"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.graph_report, args.extraction_manifest, args.root)
    _create_json(args.report, report)
    print(json.dumps({key: value for key, value in report.items() if key != "affected_repositories"}, indent=2))


if __name__ == "__main__":
    main()
