"""Read-only closure validation for the complete Interaction Graph input pipeline.

The validator deliberately consumes already materialized artifacts.  It never builds a
new task pool, graph, candidate set, or execution trace; its only output is a structured
validation report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from pact_artifact.coordination.workload.manifest import EpisodeManifest
from pact_artifact.coordination.workload.routable import RoutableConflictReport

from .artifact_labels import ArtifactLabels, validate_labels
from .audit_workload_inputs import audit_candidates, audit_demands, audit_h
from .validate_manifest_release import checksum_views
from .workload_revision.core import read_rows, sha256, write_json


@dataclass
class DomainValidation:
    domain: str
    status: str = "PASS"
    failures: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)

    def fail(self, check: str, message: str, **context: Any) -> None:
        self.status = "FAIL"
        item: dict[str, Any] = {"check": check, "message": message}
        item.update(context)
        self.failures.append(item)

    def to_json(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "status": self.status,
            "failure_count": len(self.failures),
            "failures": self.failures[:100],
            "counts": self.counts,
        }


@dataclass
class WorkloadInputs:
    nodes: Sequence[dict[str, Any]]
    edges: Sequence[dict[str, Any]]
    episodes: Sequence[dict[str, Any]]
    demands: Sequence[dict[str, Any]] | Mapping[str, dict[str, Any]]
    candidates: Sequence[dict[str, Any]]


@dataclass
class GraphInputs:
    resources: Sequence[dict[str, Any]]
    edges: Sequence[dict[str, Any]]
    report: Mapping[str, Any] | None = None
    temporal: Mapping[str, Any] | None = None


@dataclass
class ReleaseInputs:
    rows: Sequence[dict[str, Any]]
    manifests: Mapping[str, Mapping[str, Any]]
    episodes: Sequence[dict[str, Any]]
    graph_sha256: str | None = None
    parameters_sha256: str | None = None
    expected_evidence_class: str = "candidate"
    manifest_paths: Mapping[str, Path] = field(default_factory=dict)


@dataclass
class PipelineInputs:
    workload: WorkloadInputs
    graph: GraphInputs
    release: ReleaseInputs | None = None


def _domain_from_audit(domain: str, result: Mapping[str, Any]) -> DomainValidation:
    output = DomainValidation(domain=domain, status=str(result.get("status", "FAIL")),
                              failures=list(result.get("failures", [])),
                              counts={key: value for key, value in result.items()
                                      if key not in {"status", "failures", "failure_count"}})
    return output


def validate_h_closure(inputs: WorkloadInputs) -> DomainValidation:
    """Validate H identity, edge coverage, episode reconstruction, and metrics."""

    try:
        return _domain_from_audit("H", audit_h(list(inputs.nodes), list(inputs.edges),
                                                list(inputs.episodes)))
    except Exception as error:  # keep the aggregate validator structured/read-only
        result = DomainValidation("H")
        result.fail("H.exception", f"{type(error).__name__}: {error}")
        return result


def validate_g_closure(inputs: GraphInputs) -> DomainValidation:
    """Validate the materialized COCHANGE graph's local and temporal closure."""

    result = DomainValidation("G")
    resource_keys = {(str(row.get("repository_id")), str(row.get("resource")))
                     for row in inputs.resources}
    if len(resource_keys) != len(inputs.resources):
        result.fail("G.resources.unique", "duplicate repository/resource identity")
    for row in inputs.resources:
        repo = str(row.get("repository_id", ""))
        name = str(row.get("resource", ""))
        if not name or "\\" in name:
            result.fail("G.resources.path", f"non-canonical resource path: {repo}/{name}")
        if row.get("resource_id") != f"{repo}::{name}":
            result.fail("G.resources.identity", f"resource_id mismatch: {repo}/{name}")

    edge_keys: set[tuple[str, str, str]] = set()
    for row in inputs.edges:
        repo = str(row.get("repository_id", ""))
        left, right = str(row.get("resource_a", "")), str(row.get("resource_b", ""))
        key = (repo, left, right)
        if key in edge_keys:
            result.fail("G.edges.unique", f"duplicate edge: {key}")
        edge_keys.add(key)
        if left >= right:
            result.fail("G.order", f"edge endpoints are not canonical: {key}")
        if left == right:
            result.fail("G.self_loop", f"self-loop: {key}")
        if (repo, left) not in resource_keys or (repo, right) not in resource_keys:
            result.fail("G.endpoint", f"edge endpoint absent from resource inventory: {key}")
        weight = row.get("cochange_jaccard", row.get("weight_candidate"))
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(float(weight)) or float(weight) < 0:
            result.fail("G.weight", f"invalid edge weight: {key}")
        if row.get("evidence_type") not in (None, "COCHANGE"):
            result.fail("G.evidence_type", f"non-COCHANGE evidence in release: {key}")
        if int(row.get("future_evidence_count", 0)) != 0:
            result.fail("G.future_ancestry", f"future evidence in edge: {key}")
        if int(row.get("timestamp_after_cutoff_count", 0)) < 0:
            result.fail("G.temporal.count", f"negative timestamp anomaly count: {key}")

    report = inputs.report or {}
    temporal = inputs.temporal or {}
    if report.get("status") not in (None, "PASS"):
        result.fail("G.report.status", f"graph report status is {report.get('status')!r}")
    if report.get("evidence_class") not in (None, "official"):
        result.fail("G.report.evidence_class", f"expected official graph, found {report.get('evidence_class')!r}")
    if report.get("git_history_policy") not in (None, "original_dag"):
        result.fail("G.report.history_policy", "graph is not declared original-DAG")
    if int(report.get("future_ancestry_events", 0)) != 0 or int(temporal.get("future_ancestry_events", 0)) != 0:
        result.fail("G.future_ancestry", "temporal report contains future ancestry events")
    report_edges = report.get("edges")
    if report_edges is not None and int(report_edges) != len(inputs.edges):
        result.fail("G.report.edge_count", f"report={report_edges}, rows={len(inputs.edges)}")
    report_resources = report.get("resources")
    if report_resources is not None and int(report_resources) != len(inputs.resources):
        result.fail("G.report.resource_count", f"report={report_resources}, rows={len(inputs.resources)}")
    result.counts.update({"resources": len(inputs.resources), "edges": len(inputs.edges),
                          "repositories": len({key[0] for key in resource_keys})})
    return result


def validate_demand_closure(inputs: WorkloadInputs) -> DomainValidation:
    task_ids = {str(task) for episode in inputs.episodes for task in episode["task_ids"]}
    try:
        return _domain_from_audit("D_i", audit_demands(list(inputs.nodes), inputs.demands, task_ids))
    except Exception as error:
        result = DomainValidation("D_i")
        result.fail("D_i.exception", f"{type(error).__name__}: {error}")
        return result


_CAPACITY_RE = re.compile(r"^sensitivity_w(?P<w>\d+)_v(?P<v>[0-9.]+)x$")


def _authoritative_topology(row: Mapping[str, Any], episodes: Mapping[str, Mapping[str, Any]]) -> tuple[int, int] | None:
    episode = episodes.get(str(row.get("episode_id")))
    if episode is None:
        return None
    n = int(episode["N"])
    capacity = str(row.get("capacity_level"))
    if capacity == "primary":
        multiplier, workspace = 1.0, 2
    else:
        match = _CAPACITY_RE.match(capacity)
        if match is None:
            return None
        workspace, multiplier = int(match.group("w")), float(match.group("v"))
    # The frozen builder's worker rule is intentionally reused only as a validator
    # oracle; it does not construct or mutate candidate artifacts.
    from .build_demand_candidates import _workers
    return workspace, _workers(n, multiplier)


def validate_candidate_closure(inputs: WorkloadInputs) -> DomainValidation:
    try:
        result = _domain_from_audit("A_i", audit_candidates(list(inputs.episodes), inputs.demands,
                                                             list(inputs.candidates)))
    except Exception as error:
        result = DomainValidation("A_i")
        result.fail("A_i.exception", f"{type(error).__name__}: {error}")
        return result
    episode_map = {str(row["episode_id"]): row for row in inputs.episodes}
    capacities = {str(row["capacity_level"]) for row in inputs.candidates}
    expected_keys = {(str(ep["episode_id"]), capacity, str(task))
                     for ep in inputs.episodes for capacity in capacities
                     for task in ep["task_ids"]}
    actual_keys = {(str(row.get("episode_id")), str(row.get("capacity_level")), str(row.get("task_id")))
                   for row in inputs.candidates}
    for key in sorted(expected_keys - actual_keys):
        result.fail("A_i.coverage", f"missing candidate row: {key}")
    for key in sorted(actual_keys - expected_keys):
        result.fail("A_i.extra", f"candidate row outside episode: {key}")
    for row in inputs.candidates:
        expected = _authoritative_topology(row, episode_map)
        actual = (int(row["workspace_replicas"]), int(row["validation_workers"]))
        if expected is not None and actual != expected:
            result.fail("A_i.topology", f"{row.get('episode_id')}/{row.get('task_id')}: {actual} != {expected}")
    result.counts["rows"] = len(inputs.candidates)
    return result


def _release_failure(result: DomainValidation, check: str, message: str) -> None:
    result.fail(check, message)


def _recompute_routability(manifest: EpisodeManifest) -> RoutableConflictReport:
    """Recompute envelopes without enumerating every Cartesian candidate pair.

    The frozen lift depends on workspace equality, not worker identity.  For each task
    pair, the exact minimum/maximum therefore follow from the two workspace sets and
    the abstract pair weight.  This keeps validation linear in the candidate grid
    rather than quadratic in all candidate pairs for N=32 episodes.
    """

    demands = manifest.demands()
    candidates = manifest.candidates()
    task_ids = sorted(demands)
    minimum_total = maximum_total = 0.0
    routable_pairs = constant_pairs = 0
    for index, left_id in enumerate(task_ids):
        for right_id in task_ids[index + 1:]:
            left = demands[left_id]
            right = demands[right_id]
            pair_weight = manifest.interaction.pair_weight(left, right)
            left_workspaces = {p.workspace_id for p in candidates[left_id]}
            right_workspaces = {p.workspace_id for p in candidates[right_id]}
            low = pair_weight if left_workspaces == right_workspaces == {next(iter(left_workspaces))} else 0.0
            high = pair_weight if left_workspaces & right_workspaces else 0.0
            minimum_total += low
            maximum_total += high
            if math.isclose(low, high, rel_tol=1e-12, abs_tol=1e-12):
                constant_pairs += 1
            else:
                routable_pairs += 1
    share = 0.0 if maximum_total <= 0 else (maximum_total - minimum_total) / maximum_total
    return RoutableConflictReport(minimum_total, maximum_total, share,
                                  len(task_ids) * (len(task_ids) - 1) // 2,
                                  routable_pairs, constant_pairs)


def validate_manifest_release(inputs: ReleaseInputs, *, graph: GraphInputs | None = None) -> DomainValidation:
    """Validate release index identity, labels, G binding, routability, and shards."""

    result = DomainValidation("manifest_release")
    rows = list(inputs.rows)
    ids = [str(row.get("manifest_id")) for row in rows]
    if len(ids) != len(set(ids)):
        _release_failure(result, "release.manifest_id", "manifest IDs are not unique")
    checksums = [str(row.get("sha256")) for row in rows]
    if len(checksums) != len(set(checksums)):
        _release_failure(result, "release.duplicate_checksum", "manifest checksums are not unique")
    shard_ids: dict[str, set[str]] = {}
    for row in rows:
        shard = str(row.get("shard", ""))
        shard_ids.setdefault(shard, set()).add(str(row.get("manifest_id")))
    for shard, shard_set in shard_ids.items():
        if not shard:
            continue
        if len(shard_set) != sum(1 for row in rows if str(row.get("shard", "")) == shard):
            _release_failure(result, "release.cross_shard_duplicate", f"duplicate manifest within shard {shard}")
    seen_global: dict[str, str] = {}
    episode_map = {str(row["episode_id"]): row for row in inputs.episodes}
    graph_pairs: set[tuple[str, str]] = set()
    if graph is not None:
        graph_pairs = {(str(row.get("resource_a")), str(row.get("resource_b"))) for row in graph.edges}
    for row in rows:
        manifest_id = str(row.get("manifest_id"))
        raw = row.get("raw_bytes")
        if raw is None and manifest_id in inputs.manifest_paths:
            try:
                raw = inputs.manifest_paths[manifest_id].read_bytes()
            except OSError as error:
                _release_failure(result, "release.manifest_file", f"{manifest_id}: {error}")
        payload = inputs.manifests.get(manifest_id)
        if payload is None and isinstance(raw, (bytes, bytearray)):
            try:
                payload = json.loads(bytes(raw).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                _release_failure(result, "release.json", f"{manifest_id}: {error}")
        if payload is None:
            _release_failure(result, "release.manifest_file", f"missing payload for {manifest_id}")
            continue
        if isinstance(raw, (bytes, bytearray)):
            view = checksum_views(bytes(raw), str(row.get("sha256")))
            if not view["canonical_lf_matches_index"]:
                _release_failure(result, "release.canonical_checksum",
                                 f"canonical LF checksum differs from index: {manifest_id}")
        try:
            manifest = EpisodeManifest.from_json(payload, validate=False)
            recomputed = _recompute_routability(manifest)
            recorded = manifest.routable
            if any(not math.isclose(float(getattr(recorded, field)), float(getattr(recomputed, field)), rel_tol=0, abs_tol=1e-12)
                   for field in ("x_min", "x_max", "share", "pair_count", "routable_pairs", "constant_pairs")):
                _release_failure(result, "release.routability", manifest_id)
            if isinstance(raw, (bytes, bytearray)):
                canonical_json = hashlib.sha256(
                    (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf-8")
                ).hexdigest()
                if canonical_json != str(row.get("sha256")):
                    _release_failure(result, "release.canonical_json_checksum", manifest_id)
        except Exception as error:
            _release_failure(result, "release.semantic", f"{manifest_id}: {type(error).__name__}: {error}")
            continue
        if manifest.episode_id != manifest_id:
            _release_failure(result, "release.identity", f"payload episode differs: {manifest_id}")
        if manifest.evidence_class != inputs.expected_evidence_class:
            _release_failure(result, "release.evidence_class", f"{manifest_id}: {manifest.evidence_class}")
        if inputs.graph_sha256 and inputs.graph_sha256 not in manifest.interaction_provenance:
            _release_failure(result, "release.G_binding", manifest_id)
        base_episode = manifest_id.split("__", 1)[0]
        episode = episode_map.get(base_episode)
        if episode is None or {entry.demand.task_id for entry in manifest.tasks} != set(map(str, episode["task_ids"])):
            _release_failure(result, "release.task_identity", manifest_id)
        if graph_pairs:
            for edge in payload.get("interaction", {}).get("edges", []):
                pair = (str(edge["left"]), str(edge["right"]))
                if pair not in graph_pairs and (pair[1], pair[0]) not in graph_pairs:
                    _release_failure(result, "release.G_endpoint", f"{manifest_id}: {pair}")
        previous = seen_global.setdefault(manifest_id, str(row.get("shard", "")))
        if previous != str(row.get("shard", "")):
            _release_failure(result, "release.cross_shard_duplicate", manifest_id)
    result.counts.update({"manifests": len(rows), "shards": len({x for x in shard_ids if x})})
    return result


def validate_pipeline(inputs: PipelineInputs) -> dict[str, Any]:
    domains = [validate_h_closure(inputs.workload), validate_g_closure(inputs.graph),
               validate_demand_closure(inputs.workload), validate_candidate_closure(inputs.workload)]
    if inputs.release is not None:
        domains.append(validate_manifest_release(inputs.release, graph=inputs.graph))
    failures = [failure for domain in domains for failure in domain.failures]
    labels = ArtifactLabels("pipeline_closure_audit", "audit_only",
                            "PASS" if not failures else "FAIL", "NOT_APPLICABLE", "NOT_RUN", None)
    validate_labels(labels)
    return {
        "schema": "pact.swesmith-pipeline-closure-validation/v1",
        "status": "PASS" if not failures else "FAIL",
        **labels.to_json(), "execution_status": "NOT_RUN",
        "domains": {domain.domain: domain.to_json() for domain in domains},
        "failure_count": len(failures),
    }


def _load_release(index: Path, release_root: Path, episodes: list[dict[str, Any]],
                  *, graph_sha256: str | None, parameters_sha256: str | None,
                  expected_evidence_class: str) -> ReleaseInputs:
    rows = read_rows(index)
    manifests: dict[str, Mapping[str, Any]] = {}
    manifest_paths: dict[str, Path] = {}
    for row in rows:
        path = (release_root.parent.parent.parent.parent / str(row["path"])).resolve()
        manifest_paths[str(row["manifest_id"])] = path
    return ReleaseInputs(rows, manifests, episodes, graph_sha256, parameters_sha256,
                         expected_evidence_class, manifest_paths)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-nodes", type=Path, required=True)
    parser.add_argument("--h-edges", type=Path, required=True)
    parser.add_argument("--demands", type=Path, required=True)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--graph-report", type=Path, required=True)
    parser.add_argument("--graph-edges", type=Path, required=True)
    parser.add_argument("--graph-resources", type=Path, required=True)
    parser.add_argument("--temporal-report", type=Path, required=True)
    parser.add_argument("--release-index", type=Path)
    parser.add_argument("--release-root", type=Path)
    parser.add_argument("--parameters", type=Path)
    parser.add_argument("--expected-evidence-class", default="candidate")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    episodes = read_rows(args.episodes)
    workload = WorkloadInputs(read_rows(args.h_nodes), read_rows(args.h_edges), episodes,
                              read_rows(args.demands), read_rows(args.candidates))
    graph_report = json.loads(args.graph_report.read_text(encoding="utf-8"))
    graph = GraphInputs(read_rows(args.graph_resources), read_rows(args.graph_edges), graph_report,
                        json.loads(args.temporal_report.read_text(encoding="utf-8")))
    release = None
    if args.release_index is not None or args.release_root is not None:
        if args.release_index is None or args.release_root is None:
            parser.error("--release-index and --release-root must be supplied together")
        release = _load_release(args.release_index, args.release_root, episodes,
                                graph_sha256=sha256(args.graph_report),
                                parameters_sha256=(sha256(args.parameters) if args.parameters else None),
                                expected_evidence_class=args.expected_evidence_class)
    report = validate_pipeline(PipelineInputs(workload, graph, release))
    write_json(args.report, report)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
