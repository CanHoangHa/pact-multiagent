"""Promote temporally audited scoped COCHANGE edges into the workload graph."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import pyarrow.parquet as pq

from .workload_revision.core import read_rows, sha256, write_json, write_rows


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def promote(*, episodes: Path, h_nodes: Path, temporal_edges: Path, temporal_report: Path, output_root: Path, root: Path | None = None, report_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    episodes, h_nodes, temporal_edges, temporal_report, output_root = tuple(path.resolve() for path in (episodes, h_nodes, temporal_edges, temporal_report, output_root))
    for path in (episodes, h_nodes, temporal_edges, temporal_report):
        if not path.exists():
            raise FileNotFoundError(path)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    episode_rows = read_rows(episodes, ["episode_id", "repository_id", "task_ids"])
    node_rows = read_rows(h_nodes, ["instance_id", "repository_id", "target_files"])
    used = {task for row in episode_rows for task in row["task_ids"]}
    resources = {(row["repository_id"], resource.replace("\\", "/")) for episode in episode_rows for task in episode["task_ids"] for row in node_rows if row["instance_id"] == task for resource in row["target_files"]}
    edges = read_rows(temporal_edges)
    if any(row["future_evidence_count"] != 0 for row in edges):
        raise ValueError("temporal graph contains ancestry future evidence")
    edge_path = output_root / "cochange_edges_production_v2.parquet"
    resource_path = output_root / "resource_inventory.parquet"
    support_path = output_root / "repository_graph_support.parquet"
    report_path = output_root / "cochange_graph_production_report.json"
    promoted = []
    for row in edges:
        item = dict(row)
        item["weight_candidate"] = float(item["cochange_jaccard"])
        item["weight_status"] = "FROZEN_COCHANGE_JACCARD_V1"
        promoted.append(item)
    write_rows(edge_path, promoted)
    write_rows(resource_path, [{"repository_id": repo, "resource": resource, "resource_id": f"{repo}::{resource}"} for repo, resource in sorted(resources)])
    counts = Counter(row["repository_id"] for row in promoted)
    write_rows(support_path, [{"repository_id": repo, "edge_count": counts.get(repo, 0), "status": "PASS"} for repo in sorted({row["repository_id"] for row in episode_rows})])
    temporal = json.loads(temporal_report.read_text(encoding="utf-8"))
    report = {"schema": "pact.swesmith-cochange-graph-production/v2", "status": "PASS", "evidence_class": "candidate", "scope": "G=COCHANGE-only; temporal v2; H unchanged", "weight_status": "FROZEN_COCHANGE_JACCARD_V1", "temporal_status": "PASS_ANCESTRY_ZERO_FUTURE_EVIDENCE", "timestamp_anomaly_events": temporal["timestamp_after_cutoff_events"], "episodes": len(episode_rows), "used_tasks": len(used), "resources": len(resources), "repositories": len({row["repository_id"] for row in episode_rows}), "edges": len(promoted), "inputs": {"episodes": {"path": _rel(episodes, root), "sha256": sha256(episodes)}, "h_nodes": {"path": _rel(h_nodes, root), "sha256": sha256(h_nodes)}, "temporal_edges": {"path": _rel(temporal_edges, root), "sha256": sha256(temporal_edges)}, "temporal_report": {"path": _rel(temporal_report, root), "sha256": sha256(temporal_report)}}, "outputs": {"edges": {"path": _rel(edge_path, root), "sha256": sha256(edge_path)}, "resources": {"path": _rel(resource_path, root), "sha256": sha256(resource_path)}, "support": {"path": _rel(support_path, root), "sha256": sha256(support_path)}}}
    if report_overrides:
        report.update(report_overrides)
    report["report_payload_sha256"] = hashlib.sha256((json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()).hexdigest()
    write_json(report_path, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--temporal-edges", type=Path, required=True)
    parser.add_argument("--temporal-report", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    print(json.dumps(promote(**vars(parser.parse_args(argv))), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
