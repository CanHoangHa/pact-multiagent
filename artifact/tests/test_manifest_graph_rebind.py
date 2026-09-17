import hashlib
import json
from pathlib import Path

import pytest

from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.manifest import (
    MANIFEST_SCHEMA_VERSION,
    EpisodeManifest,
    TaskEntry,
)
from pact_artifact.coordination.workload.placement import (
    CandidateGeneration,
    Placement,
    ReplicaTopology,
)
from pact_artifact.coordination.workload.routable import (
    AbstractInteraction,
    routable_conflict,
)
from pact_artifact.data.benchmark.concurrent_swe.rebind_manifest_graph import (
    assert_candidate_target,
    canonical_lf_sha256,
    canonical_lf_sha256,
    rebind_candidate_release,
    rebind_manifest,
)


def test_rebind_index_checksum_contract_is_canonical_lf():
    raw = b'{"x": 1}\r\n'
    assert canonical_lf_sha256(raw) == hashlib.sha256(b'{"x": 1}\n').hexdigest()


def test_rebind_index_checksum_contract_is_canonical_lf():
    raw = b'{"x": 1}\r\n'
    assert canonical_lf_sha256(raw) == hashlib.sha256(b'{"x": 1}\n').hexdigest()
from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import (
    write_json,
    write_rows,
)


def _manifest() -> EpisodeManifest:
    topology = ReplicaTopology(workspace_replicas=2, validation_workers=2)
    generation = CandidateGeneration("uniform_workspace_worker_product", 1, topology)
    demands = (
        TaskDemand("task-a", "file", ("a.py",), ("test_a",)),
        TaskDemand("task-b", "file", ("b.py",), ("test_b",)),
    )
    entries = tuple(
        TaskEntry(demand, (Placement(0, 0), Placement(1, 1))) for demand in demands
    )
    interaction = AbstractInteraction({("a.py", "b.py"): 0.1})
    candidates = {entry.demand.task_id: entry.placements for entry in entries}
    demands_by_id = {demand.task_id: demand for demand in demands}
    return EpisodeManifest(
        schema_version=MANIFEST_SCHEMA_VERSION,
        episode_id="episode-001__primary",
        repository="org/repo",
        revision="a" * 40,
        tasks=entries,
        candidate_generation=generation,
        interaction=interaction,
        interaction_provenance="old-g-report",
        seed=17,
        activation_order=("task-b", "task-a"),
        routable=routable_conflict(demands_by_id, candidates, interaction),
        parameters_file_checksum="b" * 64,
        notes={"evidence_class": "candidate", "capacity_level": "primary"},
    )


def test_rebind_replaces_graph_view_but_preserves_workload_provenance():
    source = _manifest()
    rebound = rebind_manifest(
        source,
        {("a.py", "b.py"): 0.75},
        graph_provenance="official-raw-dag-g-sha256",
    )

    assert rebound.episode_id == source.episode_id
    assert rebound.repository == source.repository
    assert rebound.revision == source.revision
    assert rebound.tasks == source.tasks
    assert rebound.candidate_generation == source.candidate_generation
    assert rebound.seed == source.seed
    assert rebound.activation_order == source.activation_order
    assert rebound.parameters_file_checksum == source.parameters_file_checksum
    assert rebound.interaction.weight("a.py", "b.py") == 0.75
    assert rebound.interaction_provenance == "official-raw-dag-g-sha256"
    assert rebound.routable != source.routable
    rebound.validate()


def test_rebind_does_not_mutate_source_manifest():
    source = _manifest()
    before = source.serialize()

    rebind_manifest(source, {("a.py", "b.py"): 0.75}, graph_provenance="new-g")

    assert source.serialize() == before


def test_confirmatory_release_is_rejected_as_rebind_target(tmp_path):
    target = tmp_path / "episode_manifests_confirmatory_v3_20260916"

    with pytest.raises(ValueError, match="confirmatory-v3"):
        assert_candidate_target(target)


def test_candidate_release_path_is_allowed(tmp_path):
    target = tmp_path / "episode_manifests_candidate_v3_20260916"

    assert_candidate_target(target) is None


def test_candidate_release_rebind_updates_index_and_writes_checksum_audit(tmp_path):
    candidate = tmp_path / "episode_manifests_candidate_v3_20260916"
    manifest_path = candidate / "primary" / "episode-001__primary.json"
    manifest_path.parent.mkdir(parents=True)
    source_manifest = _manifest()
    manifest_path.write_text(source_manifest.serialize(), encoding="utf-8", newline="\n")
    index_path = candidate / "manifest_index.parquet"
    write_rows(
        index_path,
        [
            {
                "manifest_id": source_manifest.episode_id,
                "episode_id": "episode-001",
                "capacity_level": "primary",
                "path": str(manifest_path),
                "sha256": hashlib.sha256(
                    source_manifest.serialize().encode("utf-8")
                ).hexdigest(),
                "task_count": source_manifest.task_count,
                "routable_conflict_share": source_manifest.routable.share,
            }
        ],
    )

    graph = tmp_path / "graph"
    edge_path = graph / "production" / "cochange_edges_production_v2.parquet"
    edge_path.parent.mkdir(parents=True)
    write_rows(
        edge_path,
        [
            {
                "repository_id": "org/repo",
                "resource_a": "a.py",
                "resource_b": "b.py",
                "weight_candidate": 0.75,
            }
        ],
    )
    graph_report = graph / "cochange_graph_production_v3_dag_report.json"
    write_json(
        graph_report,
        {
            "status": "PASS",
            "evidence_class": "official",
            "outputs": {"edges": {"path": str(edge_path)}},
        },
    )
    audit_path = tmp_path / "rebind_audit.json"

    report = rebind_candidate_release(
        candidate, graph, candidate, audit_path=audit_path
    )

    rebound = EpisodeManifest.from_path(manifest_path)
    assert rebound.interaction.weight("a.py", "b.py") == 0.75
    assert rebound.interaction_provenance.startswith("official raw-DAG G;")
    assert report["status"] == "PASS"
    assert report["manifests"] == 1
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    assert audit["old_index_sha256"]
    assert audit["new_index_sha256"]
    assert audit["manifest_changes"][0]["old_sha256"] != audit["manifest_changes"][0]["new_sha256"]
