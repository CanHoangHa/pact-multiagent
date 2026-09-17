"""G cannot become official when its graph or Git evidence is inconsistent."""

import copy
import hashlib
import importlib
import importlib.util
import json
import subprocess

import pytest

pytest.importorskip("pyarrow")
pytestmark = pytest.mark.requires_data

MODULE = "pact_artifact.data.benchmark.concurrent_swe.freeze_interaction_graph"


def _audit_module():
    assert importlib.util.find_spec(MODULE) is not None, "Official G audit is missing"
    return importlib.import_module(MODULE)


@pytest.fixture
def graph_evidence():
    joint, solo, base = "a" * 40, "b" * 40, "c" * 40
    timestamp = "2026-01-04T00:00:00Z"
    cutoff = "2026-01-03T00:00:00Z"
    resources = [
        {"repository_id": "org/repo", "resource": name,
         "resource_id": f"org/repo::{name}"}
        for name in ("a.py", "b.py", "c.py")
    ]
    histories = {"org/repo": {
        "base_commit_full": base, "population_hash": "population",
        "cutoff_timestamp_utc": cutoff, "ancestors": {joint, solo, base},
        "commits": [
            {"commit": joint, "timestamp": timestamp, "parents": [],
             "files": ["a.py", "b.py"]},
            {"commit": solo, "timestamp": "2026-01-02T00:00:00Z",
             "parents": [joint], "files": ["a.py"]},
            {"commit": base, "timestamp": cutoff,
             "parents": [solo], "files": ["c.py"]},
        ],
    }}
    edge = {
        "repository_id": "org/repo", "base_commit_full": base,
        "resource_a": "a.py", "resource_b": "b.py",
        "population_hash": "population", "ordinary_joint_commit_count": 1,
        "merge_joint_commit_count": 0, "joint_commit_count": 1,
        "file_a_commit_count": 2, "file_b_commit_count": 1,
        "union_commit_count": 2, "cochange_jaccard": 0.5,
        "weight_candidate": 0.5, "weight_status": "FROZEN_COCHANGE_JACCARD_V1",
        "evidence_type": "COCHANGE", "evidence_commit_count": 1,
        "earliest_evidence_timestamp_utc": timestamp,
        "latest_evidence_timestamp_utc": timestamp, "latest_evidence_commit": joint,
        "cutoff_commit": base, "cutoff_timestamp_utc": cutoff,
        "future_evidence_count": 0, "timestamp_after_cutoff_count": 1,
        "evidence_commits": [joint],
    }
    return [edge], resources, {"org/repo": {"a.py", "b.py", "c.py"}}, histories


def test_g_audit_counts_solo_file_commits_and_retains_ancestral_timestamp_anomalies(graph_evidence):
    result = _audit_module().audit_graph_rows(*graph_evidence)

    assert result["edges"] == 1
    assert result["resources"] == 3  # Includes the isolated c.py resource.
    assert result["future_ancestry_events"] == 0
    assert result["timestamp_anomaly_events"] == 1


@pytest.mark.parametrize("field,value", [
    ("cochange_jaccard", 1.0),
    ("weight_candidate", 0.25),
    ("file_a_commit_count", 1),
    ("union_commit_count", 1),
    ("evidence_commits", ["f" * 40]),
    ("base_commit_full", "f" * 40),
    ("ordinary_joint_commit_count", 0),
    ("timestamp_after_cutoff_count", 0),
    ("evidence_type", "CALL"),
])
def test_g_audit_rejects_corrupted_weights_counts_and_provenance(graph_evidence, field, value):
    evidence = copy.deepcopy(graph_evidence)
    evidence[0][0][field] = value

    with pytest.raises(ValueError):
        _audit_module().audit_graph_rows(*evidence)


def test_g_audit_rejects_missing_edges(graph_evidence):
    _, resources, scope, histories = graph_evidence

    with pytest.raises(ValueError):
        _audit_module().audit_graph_rows([], resources, scope, histories)


def test_g_audit_rejects_duplicate_edges(graph_evidence):
    edges, resources, scope, histories = graph_evidence

    with pytest.raises(ValueError):
        _audit_module().audit_graph_rows(edges + edges, resources, scope, histories)


def test_g_audit_rejects_resources_dropped_from_scope(graph_evidence):
    edges, resources, scope, histories = graph_evidence

    with pytest.raises(ValueError):
        _audit_module().audit_graph_rows(edges, resources[:2], scope, histories)


def test_g_audit_rejects_git_events_outside_independent_ancestor_set(graph_evidence):
    edges, resources, scope, histories = copy.deepcopy(graph_evidence)
    histories["org/repo"]["ancestors"].remove("a" * 40)

    with pytest.raises(ValueError):
        _audit_module().audit_graph_rows(edges, resources, scope, histories)


def test_failed_audit_never_publishes_official_lock(tmp_path):
    destination = tmp_path / "official_freeze_lock.json"

    with pytest.raises(ValueError):
        _audit_module().publish_freeze({"status": "FAIL"}, destination)
    assert not destination.exists()


@pytest.mark.requires_git
def test_git_reader_handles_empty_root_and_excludes_commits_after_pinned_base(tmp_path):
    repository = tmp_path / "repo"
    repository.mkdir()
    subprocess.run(["git", "init", "-q", str(repository)], check=True)
    commit_args = ["git", "-C", str(repository), "-c", "user.name=Test",
                   "-c", "user.email=test@example.invalid", "commit", "-q", "--allow-empty"]
    subprocess.run([*commit_args, "-m", "pinned root"], check=True)
    base = subprocess.run(["git", "-C", str(repository), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run([*commit_args, "-m", "future commit"], check=True)

    history = _audit_module().read_git_history(repository / ".git", base, "population", {"a.py"})

    assert history["ancestors"] == {base}
    assert [row["commit"] for row in history["commits"]] == [base]
    assert history["commits"][0]["parents"] == []
    assert history["commits"][0]["files"] == []


def test_incomplete_audit_gates_never_publish_official_lock(tmp_path):
    destination = tmp_path / "official_freeze_lock.json"

    with pytest.raises(ValueError):
        _audit_module().publish_freeze({"status": "PASS", "gates": {},
                                        "execution_status": "NOT_RUN"}, destination)
    assert not destination.exists()


def test_passing_g_freeze_certifies_by_reference_and_never_overwrites_input_or_lock(tmp_path):
    module = _audit_module()
    source = tmp_path / "graph.bin"
    source.write_bytes(b"immutable existing graph")
    graph_ref = {"path": str(source),
                 "sha256": hashlib.sha256(b"immutable existing graph").hexdigest()}
    report = {
        "status": "PASS", "execution_status": "NOT_RUN",
        "gates": {gate: "PASS" for gate in module.REQUIRED_GATES},
        "graph": {"edges": graph_ref}, "validation_artifact": {},
        "confirmatory_binding": {}, "counts": {}, "protected_artifacts": {},
        "construction_provenance": {},
    }
    destination = tmp_path / "official_freeze_lock.json"

    module.publish_freeze(report, destination)

    lock = json.loads(destination.read_text(encoding="utf-8"))
    assert lock["artifact_role"] == "interaction_graph_input"
    assert lock["evidence_class"] == "confirmatory"
    assert lock["execution_status"] == "NOT_RUN"
    assert lock["graph"]["edges"] == graph_ref
    assert source.read_bytes() == b"immutable existing graph"
    original_lock = destination.read_bytes()
    with pytest.raises(FileExistsError):
        module.publish_freeze(report, destination)
    assert destination.read_bytes() == original_lock


def test_g_freeze_cannot_enable_execution_even_when_audit_gates_pass(tmp_path):
    module = _audit_module()
    destination = tmp_path / "official_freeze_lock.json"

    with pytest.raises(ValueError):
        module.publish_freeze({"status": "PASS", "execution_status": "RUN",
                               "gates": {gate: "PASS" for gate in module.REQUIRED_GATES}}, destination)
    assert not destination.exists()
