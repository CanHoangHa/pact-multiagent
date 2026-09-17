"""Read-only full validation for a generated candidate manifest release."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.manifest import EpisodeManifest, TaskEntry
from pact_artifact.coordination.workload.placement import CandidateGeneration
from pact_artifact.coordination.workload.routable import AbstractInteraction, RoutableConflictReport
from .artifact_labels import ArtifactLabels, validate_labels
from .workload_revision.core import read_rows, sha256, write_json


def checksum_views(raw: bytes, index_sha256: str) -> dict[str, Any]:
    """Return explicit raw-byte and canonical-LF checksum views.

    The release index's historical ``sha256`` field is bound to the bytes after
    CRLF-to-LF normalization.  The raw view is retained for forensic identity;
    it is not a validation failure when only line endings differ.
    """
    canonical = raw.replace(b"\r\n", b"\n")
    crlf = raw.count(b"\r\n")
    bare_cr = raw.replace(b"\r\n", b"").count(b"\r")
    bare_lf = raw.replace(b"\r\n", b"").count(b"\n")
    if crlf and not bare_cr and not bare_lf:
        newline_style = "CRLF"
    elif bare_lf and not crlf and not bare_cr:
        newline_style = "LF"
    elif not crlf and not bare_lf and not bare_cr:
        newline_style = "NONE"
    else:
        newline_style = "MIXED"
    raw_sha256 = hashlib.sha256(raw).hexdigest()
    canonical_lf_sha256 = hashlib.sha256(canonical).hexdigest()
    raw_matches = raw_sha256 == str(index_sha256)
    canonical_matches = canonical_lf_sha256 == str(index_sha256)
    if canonical_matches and not raw_matches:
        variance = "NEWLINE_ONLY"
    elif raw_matches:
        variance = "NONE"
    else:
        variance = "CONTENT_OR_FORMAT_MISMATCH"
    return {
        "index_sha256": str(index_sha256),
        "raw_sha256": raw_sha256,
        "canonical_lf_sha256": canonical_lf_sha256,
        "raw_matches_index": raw_matches,
        "canonical_lf_matches_index": canonical_matches,
        "raw_byte_length": len(raw),
        "canonical_lf_byte_length": len(canonical),
        "crlf_count": crlf,
        "bare_cr_count": bare_cr,
        "bare_lf_count": bare_lf,
        "newline_style": newline_style,
        "raw_byte_variance": variance,
    }


def checksum_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "index_sha256_semantics": "canonical_lf_bytes",
        "manifests": len(records),
        "raw_checksum_matches": sum(bool(row.get("raw_matches_index")) for row in records),
        "canonical_lf_checksum_matches": sum(bool(row.get("canonical_lf_matches_index")) for row in records),
        "canonical_json_checksum_matches": sum(bool(row.get("canonical_json_matches_index")) for row in records),
        "newline_styles": dict(sorted(Counter(str(row.get("newline_style", "UNKNOWN")) for row in records).items())),
        "raw_byte_variance": dict(sorted(Counter(str(row.get("raw_byte_variance", "UNKNOWN")) for row in records).items())),
    }


def _write_checksum_sidecar(path: Path, records: list[dict[str, Any]]) -> None:
    if path.exists():
        raise FileExistsError(f"refusing to overwrite checksum sidecar: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"".join(
        (json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        for record in records
    )
    path.write_bytes(payload)


def _fail(failures: list[dict[str, str]], check: str, manifest_id: str, message: str) -> None:
    failures.append({"check": check, "manifest_id": manifest_id, "message": message})


def _parse_manifest_structure(payload: dict[str, Any]) -> EpisodeManifest:
    """Parse and run structural closure checks without recomputing routability.

    ``EpisodeManifest.from_json`` also recomputes the graph-derived routable report.
    That is appropriate at construction time, but repeating the full graph scan for
    9,261 manifests is needlessly quadratic.  This validator checks the recorded
    report's schema and all structural closures separately below.
    """
    routable = payload["routable_conflict"]
    manifest = EpisodeManifest(
        schema_version=payload["schema_version"], episode_id=payload["episode_id"],
        repository=payload["repository"], revision=payload["revision"],
        tasks=tuple(TaskEntry.from_json(item) for item in payload["tasks"]),
        candidate_generation=CandidateGeneration.from_json(payload["candidate_generation"]),
        # G closure is checked from the raw edge payload below.  Avoid expanding
        # the same potentially large graph object for every manifest.
        interaction=AbstractInteraction(edges={}),
        interaction_provenance=payload["interaction_provenance"], seed=payload["seed"],
        activation_order=tuple(payload["activation_order"]),
        routable=RoutableConflictReport(
            x_min=routable["x_min"], x_max=routable["x_max"],
            share=routable["routable_conflict_share"], pair_count=routable["pair_count"],
            routable_pairs=routable["routable_pairs"], constant_pairs=routable["constant_pairs"],
        ), parameters_file_checksum=payload.get("parameters_file_checksum"),
        notes=payload.get("notes", {}),
    )
    if manifest.schema_version != "1.1.0" or not manifest.tasks:
        raise ValueError("invalid schema version or empty task list")
    if len({entry.demand.task_id for entry in manifest.tasks}) != len(manifest.tasks):
        raise ValueError("task identifiers are not unique")
    if sorted(manifest.activation_order) != sorted(entry.demand.task_id for entry in manifest.tasks):
        raise ValueError("activation order is not a task permutation")
    manifest.candidate_generation.topology.validate_size()
    for entry in manifest.tasks:
        entry.validate()
        for placement in entry.placements:
            if placement.workspace_id >= manifest.candidate_generation.topology.workspace_replicas:
                raise ValueError(f"task {entry.demand.task_id}: workspace outside topology")
            if placement.worker_id >= manifest.candidate_generation.topology.validation_workers:
                raise ValueError(f"task {entry.demand.task_id}: worker outside topology")
    return manifest


def validate_release(*, index: Path, release_root: Path, repo_root: Path,
                     episodes: Path, task_pool: Path, h_nodes: Path, h_edges: Path,
                     graph_edges: Path, demands: Path, candidates: Path,
                     parameters: Path, temporal_report: Path,
                     expected_evidence_class: str = "candidate",
                     expected_count: int = 9261,
                     capacity_level: str | None = None,
                     checksum_sidecar: Path | None = None) -> dict[str, Any]:
    rows = read_rows(index)
    if capacity_level is not None:
        rows = [row for row in rows if str(row.get("capacity_level")) == capacity_level]
    failures: list[dict[str, str]] = []
    ids = [str(row["manifest_id"]) for row in rows]
    if len(rows) != expected_count:
        _fail(failures, "manifest_count", "<index>", f"expected {expected_count}, found {len(rows)}")
    if len(ids) != len(set(ids)):
        _fail(failures, "manifest_ids", "<index>", "manifest IDs are not unique")
    shard_values = [str(row.get("shard", "")) for row in rows]
    if any(shard_values) and len(set(shard_values)) != 8:
        _fail(failures, "shards", "<index>", "expected eight disjoint shards when shard field is present")

    episode_rows = {str(r["episode_id"]): r for r in read_rows(episodes)}
    pool = {str(r["task_id"]): r for r in read_rows(task_pool)}
    nodes = {str(r["instance_id"]): r for r in read_rows(h_nodes)}
    demands_by_id = {str(r["task_id"]): r for r in read_rows(demands)}
    candidate_rows = read_rows(candidates)
    candidate_by_key = {(str(r["episode_id"]), str(r["capacity_level"]), str(r["task_id"])): r for r in candidate_rows}
    h_pairs = {
        (str(r["repository_id"]), tuple(sorted([str(r["task_i"]), str(r["task_j"])])))
        for r in read_rows(h_edges, columns=["repository_id", "task_i", "task_j"])
    }
    g_pairs = {
        (str(r["repository_id"]), tuple(sorted([str(r["resource_a"]), str(r["resource_b"])])))
        for r in read_rows(graph_edges, columns=["repository_id", "resource_a", "resource_b"])
    }
    parameter_sha = sha256(parameters)
    temporal = json.loads(temporal_report.read_text(encoding="utf-8"))
    if temporal.get("future_ancestry_events") != 0:
        _fail(failures, "future_ancestry", "<release>", "temporal report is not ancestry-zero")

    checksum_records: list[dict[str, Any]] = []
    for row in rows:
        manifest_id = str(row["manifest_id"])
        path = repo_root / str(row["path"])
        if not path.exists():
            _fail(failures, "manifest_file", manifest_id, f"missing {path}")
            continue
        try:
            raw = path.read_bytes()
            checksum = checksum_views(raw, str(row["sha256"]))
            checksum["manifest_id"] = manifest_id
            checksum_records.append(checksum)
            if not checksum["canonical_lf_matches_index"]:
                _fail(failures, "manifest_canonical_checksum", manifest_id, "canonical LF checksum differs from index")
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            _fail(failures, "json_deserialization", manifest_id, f"{type(error).__name__}: {error}")
            continue
        try:
            manifest = _parse_manifest_structure(payload)
        except Exception as error:
            _fail(failures, "manifest_semantic_validation", manifest_id, f"{type(error).__name__}: {error}")
            continue
        canonical_sha = hashlib.sha256((json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf-8")).hexdigest()
        checksum_records[-1]["canonical_json_sha256"] = canonical_sha
        checksum_records[-1]["canonical_json_matches_index"] = canonical_sha == str(row["sha256"])
        if canonical_sha != str(row["sha256"]):
            _fail(failures, "manifest_canonical_json_checksum", manifest_id, "canonical JSON serialization checksum differs from index")
        if manifest.evidence_class != expected_evidence_class:
            _fail(failures, "evidence_class", manifest_id, f"expected {expected_evidence_class}, found {manifest.evidence_class}")
        if expected_evidence_class == "confirmatory" and payload.get("notes", {}).get("freeze_status") != "FROZEN":
            _fail(failures, "freeze_status", manifest_id, "confirmatory manifest is not FROZEN")
        if manifest.parameters_file_checksum != parameter_sha:
            _fail(failures, "parameters", manifest_id, "parameter-file checksum mismatch")
        base_episode, level = manifest_id.split("__", 1)
        episode = episode_rows.get(base_episode)
        if episode is None:
            _fail(failures, "episode_identity", manifest_id, "episode absent from workload")
            continue
        expected_tasks = set(map(str, episode["task_ids"]))
        actual_tasks = {entry.demand.task_id for entry in manifest.tasks}
        if actual_tasks != expected_tasks:
            _fail(failures, "task_membership", manifest_id, "manifest task set differs from episode")
        expected_topology = None
        for entry in manifest.tasks:
            task_id = entry.demand.task_id
            source = candidate_by_key.get((base_episode, level, task_id))
            if source is None:
                _fail(failures, "A_i", manifest_id, f"missing candidate row for {task_id}")
                continue
            if [p.to_json() for p in entry.placements] != source["placements"]:
                _fail(failures, "A_i", manifest_id, f"candidate placement mismatch for {task_id}")
            topo = (int(source["workspace_replicas"]), int(source["validation_workers"]))
            expected_topology = topo if expected_topology is None else expected_topology
            if topo != expected_topology:
                _fail(failures, "topology_source", manifest_id, "source candidate rows disagree")
            demand = demands_by_id.get(task_id)
            if demand is None or tuple(entry.demand.repo_resources) != tuple(demand["repo_resources"]) or tuple(entry.demand.required_tests) != tuple(demand["required_tests"]):
                _fail(failures, "D_i", manifest_id, f"demand mismatch for {task_id}")
            node = nodes.get(task_id)
            if node is None or manifest.repository != node["repository_id"] or manifest.revision != node["base_commit_full"]:
                _fail(failures, "repository_revision", manifest_id, f"identity mismatch for {task_id}")
            if task_id not in pool:
                _fail(failures, "task_pool", manifest_id, f"task not in frozen pool: {task_id}")
        actual_topology = (manifest.candidate_generation.topology.workspace_replicas, manifest.candidate_generation.topology.validation_workers)
        if expected_topology is not None and actual_topology != expected_topology:
            _fail(failures, "topology", manifest_id, f"serialized {actual_topology}, authoritative {expected_topology}")
        embedded = {tuple(sorted((str(pair[0]), str(pair[1])))) for pair in payload.get("notes", {}).get("h_edges", []) if len(pair) == 2}
        if any((manifest.repository, pair) not in h_pairs for pair in embedded):
            _fail(failures, "H", manifest_id, "embedded H edge absent from source")
        for edge in payload.get("interaction", {}).get("edges", []):
            pair = tuple(sorted((str(edge["left"]), str(edge["right"]))))
            if (manifest.repository, pair) not in g_pairs:
                _fail(failures, "G", manifest_id, f"edge absent from source: {pair}")

    if checksum_sidecar is not None:
        _write_checksum_sidecar(checksum_sidecar, checksum_records)
    status = "PASS" if not failures else "FAIL"
    labels = ArtifactLabels("manifest_release_validation", "audit_only", status,
                            "NOT_APPLICABLE", "NOT_RUN", None)
    validate_labels(labels)
    report = {"schema": "pact.swesmith-manifest-release-validation/v2", "status": status,
              **labels.to_json(), "manifests": len(rows), "failures": failures,
              "checksum_contract": {"index_field": "sha256", "index_semantics": "canonical_lf_bytes", "canonicalization": "replace CRLF with LF; preserve all other bytes", "raw_byte_identity_is_reported_separately": True}, "checksum_audit": checksum_summary(checksum_records), "inputs": {"index_sha256": sha256(index), "parameters_sha256": parameter_sha, "temporal_future_ancestry_events": temporal.get("future_ancestry_events")}}
    if checksum_sidecar is not None:
        report["outputs"] = {"checksum_sidecar": {"path": str(checksum_sidecar), "sha256": sha256(checksum_sidecar)}}
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    for name in ("episodes", "task-pool", "h-nodes", "h-edges", "graph-edges", "demands", "candidates", "parameters", "temporal-report"):
        parser.add_argument(f"--{name}", dest=name.replace("-", "_"), type=Path, required=True)
    parser.add_argument("--expected-evidence-class", default="candidate")
    parser.add_argument("--expected-count", type=int, default=9261)
    parser.add_argument("--capacity-level")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--checksum-sidecar", type=Path)
    args = parser.parse_args()
    values = vars(args).copy()
    values.pop("report")
    report = validate_release(**values)
    write_json(args.report, report)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
