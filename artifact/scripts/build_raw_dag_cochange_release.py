"""Build and independently certify a new COCHANGE G release from the raw Git DAG."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

from pact_artifact.data.benchmark.concurrent_swe.freeze_interaction_graph import (
    audit_graph_rows,
    read_git_history,
)
from pact_artifact.data.benchmark.concurrent_swe.artifact_labels import (
    ArtifactLabels,
    validate_labels,
)
from pact_artifact.data.benchmark.concurrent_swe.materialize_temporal_graph import promote
from pact_artifact.data.benchmark.concurrent_swe.reextract_cochange_temporal import reextract_temporal
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import (
    read_rows,
    sha256,
    write_json,
)


def _scope(episodes: Path, h_nodes: Path) -> dict[str, set[str]]:
    episode_rows = read_rows(episodes, ["repository_id", "task_ids"])
    nodes = {row["instance_id"]: row for row in read_rows(h_nodes, ["instance_id", "repository_id", "target_files"])}
    scope: dict[str, set[str]] = defaultdict(set)
    for episode in episode_rows:
        for task_id in episode["task_ids"]:
            node = nodes[task_id]
            scope[episode["repository_id"]].update(str(x).replace("\\", "/") for x in node["target_files"])
    return dict(scope)


def build_release(*, episodes: Path, h_nodes: Path, extraction_manifest: Path,
                  repo_cache: Path, output_root: Path, root: Path | None = None) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    episodes, h_nodes, extraction_manifest, repo_cache, output_root = tuple(
        path.resolve() for path in (episodes, h_nodes, extraction_manifest, repo_cache, output_root)
    )
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty output: {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    temporal_root = output_root / "temporal_raw_dag"
    production_root = output_root / "production"
    temporal_report = reextract_temporal(
        episodes=episodes, h_nodes=h_nodes, extraction_manifest=extraction_manifest,
        repo_cache=repo_cache, output_root=temporal_root, root=root,
        git_history_policy="original_dag",
    )
    extraction = {row["repository"]: row for row in read_rows(extraction_manifest)}
    scope = _scope(episodes, h_nodes)
    histories = {}
    for repository, resources in sorted(scope.items()):
        source = extraction[repository]
        histories[repository] = read_git_history(
            Path(source["cache_path"]), source["base_commit_full"],
            source["population_hash"], resources,
        )
    temporal_edges = temporal_root / "cochange_edges_temporal_v2.parquet"
    production = promote(
        episodes=episodes, h_nodes=h_nodes, temporal_edges=temporal_edges,
        temporal_report=temporal_root / "temporal_extraction_report.json",
        output_root=production_root, root=root,
    )
    graph_rows = read_rows(production_root / "cochange_edges_production_v2.parquet")
    resources = read_rows(production_root / "resource_inventory.parquet")
    audit = audit_graph_rows(graph_rows, resources, scope, histories)
    if audit["future_ancestry_events"] != 0:
        raise ValueError("raw-DAG graph audit found future ancestry evidence")
    labels = ArtifactLabels(
        artifact_role="interaction_graph_release",
        evidence_class="official",
        validation_status="PASS",
        freeze_status="FROZEN",
        execution_status="NOT_RUN",
        supersedes=None,
    )
    validate_labels(labels)
    release_report = {
        **production,
        **labels.to_json(),
        "schema": "pact.swesmith-cochange-graph-production/v3",
        "git_history_policy": "original_dag",
        "scope": "G=COCHANGE-only; temporal v2; original Git DAG; H unchanged",
        "source_graph_release": "new release; existing candidate/confirmatory v2/v3 manifests remain byte-identical and remain bound to their original G",
        "independent_audit": audit,
        "outputs": production["outputs"],
    }
    release_report["report_payload_sha256"] = hashlib.sha256(
        (json.dumps(release_report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    ).hexdigest()
    report_path = output_root / "cochange_graph_production_v3_dag_report.json"
    write_json(report_path, release_report)
    release = {
        "schema": "pact.swesmith-cochange-graph-release/v1",
        "status": "PASS",
        **labels.to_json(),
        "graph_report": {"path": report_path.relative_to(root).as_posix(), "sha256": sha256(report_path)},
        "raw_dag_policy": "git --no-replace-objects; ancestry membership authoritative; timestamps retained as audit metadata",
        "manifest_binding": "not applied to existing v2/v3 manifests; a future manifest release is required",
    }
    write_json(output_root / "g_release_manifest.json", release)
    return release_report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("episodes", "h-nodes", "extraction-manifest", "repo-cache", "output-root"):
        parser.add_argument(f"--{name}", dest=name.replace("-", "_"), type=Path, required=True)
    print(json.dumps(build_release(**vars(parser.parse_args(argv))), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
