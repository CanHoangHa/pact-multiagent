"""Materialize candidate COCHANGE evidence for the frozen density episodes."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .workload_revision.core import read_rows, sha256, write_json, write_rows


SCHEMA = "pact.swesmith-cochange-graph-candidate/v1"
OUTPUT_SCHEMA = pa.schema(
    [
        ("repository_id", pa.string()),
        ("base_commit_full", pa.string()),
        ("resource_a", pa.string()),
        ("resource_b", pa.string()),
        ("population_hash", pa.string()),
        ("ordinary_joint_commit_count", pa.int64()),
        ("merge_joint_commit_count", pa.int64()),
        ("joint_commit_count", pa.int64()),
        ("file_a_commit_count", pa.int64()),
        ("file_b_commit_count", pa.int64()),
        ("union_commit_count", pa.int64()),
        ("cochange_jaccard", pa.float64()),
        ("weight_candidate", pa.float64()),
        ("weight_status", pa.string()),
        ("evidence_type", pa.string()),
        ("source_shard", pa.string()),
    ]
)


def _sha256(path: Path) -> str:
    return sha256(path)


def _repo_relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _payload_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        (json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    ).hexdigest()


def materialize_cochange_graph(
    *,
    episodes: Path,
    h_nodes: Path,
    extraction_manifest: Path,
    cochange_shards: Path,
    output_root: Path,
    root: Path | None = None,
) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    episodes = episodes.resolve()
    h_nodes = h_nodes.resolve()
    extraction_manifest = extraction_manifest.resolve()
    cochange_shards = cochange_shards.resolve()
    output_root = output_root.resolve()
    for path in (episodes, h_nodes, extraction_manifest, cochange_shards):
        if not path.exists():
            raise FileNotFoundError(path)

    episode_rows = read_rows(episodes, ["episode_id", "repository_id", "base_commit_full", "task_ids"])
    used_tasks = {task for row in episode_rows for task in row["task_ids"]}
    node_rows = read_rows(h_nodes, ["instance_id", "repository_id", "base_commit_full", "target_files"])
    nodes = {row["instance_id"]: row for row in node_rows}
    missing = sorted(used_tasks - set(nodes))
    if missing:
        raise ValueError(f"episode workload references absent H nodes: {missing[:5]}")

    resources: set[tuple[str, str]] = set()
    base_by_repo: dict[str, str] = {}
    for task_id in used_tasks:
        node = nodes[task_id]
        repo, base = node["repository_id"], node["base_commit_full"]
        if base_by_repo.setdefault(repo, base) != base:
            raise ValueError(f"multiple base commits in repository {repo}")
        for resource in node["target_files"]:
            if not isinstance(resource, str) or not resource:
                raise ValueError(f"empty target resource for {task_id}")
            resources.add((repo, resource.replace("\\", "/")))

    extraction = read_rows(extraction_manifest)
    extraction_by_repo = {row["repository"]: row for row in extraction}
    missing_manifest = sorted(set(base_by_repo) - set(extraction_by_repo))
    if missing_manifest:
        raise ValueError(f"missing Git extraction manifest rows: {missing_manifest}")
    for repo, base in base_by_repo.items():
        row = extraction_by_repo[repo]
        if row["extraction_status"] != "COMPLETE" or row["base_commit_full"] != base:
            raise ValueError(f"Git extraction is not complete/pinned for {repo}")

    shard_paths = sorted(cochange_shards.glob("*.cochange_edges.parquet"))
    if not shard_paths:
        raise FileNotFoundError(f"no cochange shards under {cochange_shards}")
    scope_table = pa.Table.from_pylist(
        [{"repository_id": repo, "resource": resource} for repo, resource in sorted(resources)]
    )
    repo_identity = pa.Table.from_pylist(
        [{"repository_id": repo, "base_commit_full": base} for repo, base in sorted(base_by_repo.items())]
    )
    output_root.mkdir(parents=True, exist_ok=True)
    edge_path = output_root / "cochange_edges_candidate.parquet"
    resource_path = output_root / "resource_inventory.parquet"
    support_path = output_root / "repository_graph_support.parquet"
    report_path = output_root / "cochange_graph_build_report.json"
    if edge_path.exists() or resource_path.exists() or support_path.exists() or report_path.exists():
        raise FileExistsError(f"refusing to overwrite candidate graph output: {output_root}")

    resource_rows = [
        {"repository_id": repo, "resource": resource, "resource_id": f"{repo}::{resource}"}
        for repo, resource in sorted(resources)
    ]
    write_rows(resource_path, resource_rows)
    con = duckdb.connect()
    con.register("resource_scope", scope_table)
    con.register("repo_identity", repo_identity)
    writer: pq.ParquetWriter | None = None
    edge_counts: Counter[str] = Counter()
    try:
        for shard in shard_paths:
            query = """
                SELECT
                    c.repository AS repository_id,
                    ri.base_commit_full,
                    s1.resource AS resource_a,
                    s2.resource AS resource_b,
                    c.population_hash,
                    c.ordinary_joint_commit_count,
                    c.merge_joint_commit_count,
                    c.joint_commit_count,
                    c.file_a_commit_count,
                    c.file_b_commit_count,
                    c.union_commit_count,
                    c.cochange_jaccard,
                    c.cochange_jaccard AS weight_candidate,
                    'PROVISIONAL_COCHANGE_JACCARD' AS weight_status,
                    'COCHANGE' AS evidence_type,
                    ? AS source_shard
                FROM read_parquet(?) c
                JOIN repo_identity ri
                  ON ri.repository_id = c.repository
                JOIN resource_scope s1
                  ON s1.repository_id = c.repository AND s1.resource = c.file_a
                JOIN resource_scope s2
                  ON s2.repository_id = c.repository AND s2.resource = c.file_b
                WHERE c.file_a < c.file_b
            """
            table = con.execute(query, [_repo_relative(shard, root), str(shard)]).to_arrow_table()
            if table.num_rows == 0:
                continue
            table = table.cast(OUTPUT_SCHEMA)
            if writer is None:
                writer = pq.ParquetWriter(edge_path, OUTPUT_SCHEMA, compression="zstd")
            writer.write_table(table)
            edge_counts.update(table.column("repository_id").to_pylist())
    finally:
        if writer is not None:
            writer.close()
        con.close()
    if writer is None:
        pq.write_table(pa.Table.from_pylist([], schema=OUTPUT_SCHEMA), edge_path, compression="zstd")

    support_rows = []
    shard_by_repo = {
        shard.name.removesuffix(".cochange_edges.parquet").replace("__", "/"): shard
        for shard in shard_paths
    }
    for repo in sorted(base_by_repo):
        source = extraction_by_repo[repo]
        shard_present = repo in shard_by_repo
        support_rows.append(
            {
                "repository_id": repo,
                "base_commit_full": base_by_repo[repo],
                "episode_count": sum(row["repository_id"] == repo for row in episode_rows),
                "resource_count": sum(item["repository_id"] == repo for item in resource_rows),
                "cochange_edge_count": edge_counts.get(repo, 0),
                "extraction_status": source["extraction_status"],
                "population_hash": source["population_hash"],
                "source_cochange_pairs": source["cochange_pairs"],
                "source_shard_present": shard_present,
                "status": "PASS" if shard_present and source["extraction_status"] == "COMPLETE" else "FAIL",
            }
        )
    write_rows(support_path, support_rows)
    report = {
        "schema": SCHEMA,
        "status": "PASS",
        "evidence_class": "candidate",
        "scope": "G=COCHANGE-only; H unchanged",
        "weight_field": "cochange_jaccard",
        "weight_status": "PROVISIONAL_COCHANGE_JACCARD",
        "weight_decision_required_before_confirmatory_freeze": True,
        "temporal_evidence_status": "repository_snapshot_bound; edge_rows_have_no_event_timestamp",
        "temporal_evidence_note": (
            "The extraction manifest binds each shard to a pinned base commit and completed run, "
            "but the co-change edge schema has no per-edge timestamp/cutoff field."
        ),
        "episodes": len(episode_rows),
        "used_tasks": len(used_tasks),
        "resources": len(resources),
        "repositories": len(base_by_repo),
        "cochange_edges": sum(edge_counts.values()),
        "repositories_with_edges": sum(value > 0 for value in edge_counts.values()),
        "repositories_without_edges": sum(value == 0 for repo, value in ((repo, edge_counts.get(repo, 0)) for repo in base_by_repo)),
        "inputs": {
            "episodes": {"path": _repo_relative(episodes, root), "sha256": _sha256(episodes)},
            "h_nodes": {"path": _repo_relative(h_nodes, root), "sha256": _sha256(h_nodes)},
            "extraction_manifest": {"path": _repo_relative(extraction_manifest, root), "sha256": _sha256(extraction_manifest)},
            "cochange_shards_directory": _repo_relative(cochange_shards, root),
        },
        "outputs": {
            "edges": {"path": _repo_relative(edge_path, root), "sha256": _sha256(edge_path)},
            "resources": {"path": _repo_relative(resource_path, root), "sha256": _sha256(resource_path)},
            "support": {"path": _repo_relative(support_path, root), "sha256": _sha256(support_path)},
        },
    }
    report["report_payload_sha256"] = _payload_sha256(report)
    write_json(report_path, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--extraction-manifest", type=Path, required=True)
    parser.add_argument("--cochange-shards", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(materialize_cochange_graph(**vars(args)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
