import copy

from pact_artifact.coordination.workload.manifest import build_manifest
from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.placement import CandidateGeneration, ReplicaTopology
from pact_artifact.coordination.workload.routable import AbstractInteraction
from pact_artifact.data.benchmark.concurrent_swe.audit_workload_inputs import (
    reconstruct_candidates,
    reconstruct_demands,
    reconstruct_h_edges,
)
from pact_artifact.data.benchmark.concurrent_swe.validate_pipeline_closure import (
    GraphInputs,
    ReleaseInputs,
    WorkloadInputs,
    validate_candidate_closure,
    validate_demand_closure,
    validate_g_closure,
    validate_h_closure,
    validate_manifest_release,
)


def _fixtures():
    nodes = [
        {"instance_id": "t1", "repository_id": "org/repo", "base_commit_full": "a" * 40,
         "target_files": ["a.py"]},
        {"instance_id": "t2", "repository_id": "org/repo", "base_commit_full": "a" * 40,
         "target_files": ["a.py", "b.py"]},
    ]
    episodes = [{"episode_id": "ep", "repository_id": "org/repo", "base_commit_full": "a" * 40,
                 "task_ids": ["t1", "t2"], "N": 4}]
    demands = list(reconstruct_demands(nodes, {"t1", "t2"}).values())
    candidates = reconstruct_candidates(episodes, {row["task_id"]: row for row in demands})
    h_edges = reconstruct_h_edges(nodes)
    workload = WorkloadInputs(nodes, h_edges, episodes, demands, candidates)
    resources = [
        {"repository_id": "org/repo", "resource": "a.py", "resource_id": "org/repo::a.py"},
        {"repository_id": "org/repo", "resource": "b.py", "resource_id": "org/repo::b.py"},
    ]
    graph_edges = [{"repository_id": "org/repo", "resource_a": "a.py", "resource_b": "b.py",
                    "cochange_jaccard": 0.5, "future_evidence_count": 0,
                    "timestamp_after_cutoff_count": 0, "evidence_type": "COCHANGE"}]
    graph = GraphInputs(resources, graph_edges, report={"status": "PASS", "edges": 1,
                                                         "resources": 2, "repositories": 1,
                                                         "future_ancestry_events": 0},
                        temporal={"future_ancestry_events": 0})
    manifest = build_manifest(
        episode_id="ep__primary", repository="org/repo", revision="a" * 40,
        demands=[TaskDemand.from_json(row) for row in demands],
        generation=CandidateGeneration("uniform_workspace_worker_product", 1,
                                        ReplicaTopology(2, 4)),
        interaction=AbstractInteraction({("a.py", "b.py"): 0.5}),
        interaction_provenance="graph_report=graph-sha", seed=17,
        notes={"evidence_class": "candidate", "freeze_status": "UNFROZEN"},
    )
    payload = manifest.to_json()
    release = ReleaseInputs(
        rows=[{"manifest_id": "ep__primary", "path": "ep.json", "sha256": "sha",
               "shard": "shard-00"}],
        manifests={"ep__primary": payload}, episodes=episodes,
        graph_sha256="graph-sha", expected_evidence_class="candidate",
    )
    return workload, graph, release


def test_h_closure_rejects_broken_edge():
    workload, _, _ = _fixtures()
    broken = copy.deepcopy(workload)
    broken.edges = []
    assert validate_h_closure(broken).status == "FAIL"


def test_g_closure_rejects_missing_endpoint_and_future_evidence():
    _, graph, _ = _fixtures()
    broken = copy.deepcopy(graph)
    broken.edges[0]["resource_b"] = "missing.py"
    broken.edges[0]["future_evidence_count"] = 1
    result = validate_g_closure(broken)
    assert result.status == "FAIL"
    assert {item["check"] for item in result.failures} >= {"G.endpoint", "G.future_ancestry"}


def test_demand_closure_rejects_task_mismatch():
    workload, _, _ = _fixtures()
    broken = copy.deepcopy(workload)
    broken.demands[0]["task_id"] = "other"
    assert validate_demand_closure(broken).status == "FAIL"


def test_candidate_closure_rejects_topology_mismatch():
    workload, _, _ = _fixtures()
    broken = copy.deepcopy(workload)
    broken.candidates[0]["workspace_replicas"] = 99
    result = validate_candidate_closure(broken)
    assert result.status == "FAIL"


def test_release_closure_rejects_routability_checksum_and_cross_shard_duplicates():
    _, graph, release = _fixtures()
    broken = copy.deepcopy(release)
    broken.rows[0]["sha256"] = "duplicate"
    broken.rows.append(copy.deepcopy(broken.rows[0]))
    broken.rows[1]["manifest_id"] = "ep__primary"
    broken.manifests["ep__primary"]["routable_conflict"]["routable_conflict_share"] = 99.0
    result = validate_manifest_release(broken, graph=graph)
    checks = {item["check"] for item in result.failures}
    assert result.status == "FAIL"
    assert {"release.duplicate_checksum", "release.cross_shard_duplicate", "release.routability"} <= checks
