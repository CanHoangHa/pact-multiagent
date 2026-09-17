from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pact_artifact.coordination.workload import EpisodeManifest
from pact_artifact.data.confirmatory import (
    ConfirmatoryDataError,
    compile_confirmatory,
    compile_pilot,
)

REVISION = "a" * 40
CODE_REVISION = "b" * 40
REPOSITORY = "example/project"


def write_json(path: Path, value) -> Path:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    return path


def write_jsonl(path: Path, rows) -> Path:
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    return path


def write_parquet(path: Path, rows) -> Path:
    pyarrow = pytest.importorskip("pyarrow")
    parquet = pytest.importorskip("pyarrow.parquet")
    parquet.write_table(pyarrow.Table.from_pylist(rows), path)
    return path


def parameters(path: Path) -> Path:
    path.write_text(
        """version: 1
delay:
  family: affine
  classes:
    repository_resource: {alpha: 1.0, beta: 0.0}
    validation_worker: {alpha: 2.0, beta: 1.0}
gamma:
  primary: 1.0
  sweep: [0.25, 1.0, 4.0]
ontology:
  charged_classes: [repository_resource, validation_worker]
  excluded_classes: [symbol, test]
capacity:
  workspace_replicas_primary: 2
  workspace_replicas_sensitivity: [1, 4]
  validation_worker_multipliers: [0.5, 1.0, 2.0]
""",
        encoding="utf-8",
    )
    return path


def task_rows():
    return [
        {
            "instance_id": "t1",
            "repository_id": REPOSITORY,
            "base_commit_full": REVISION,
            "eligible": True,
            "target_files": ["a.py", "shared.py"],
            "fail_to_pass": ["tests/test_a.py::test_a"],
            "pass_to_pass": [],
        },
        {
            "instance_id": "t2",
            "repository_id": REPOSITORY,
            "base_commit_full": REVISION,
            "eligible": True,
            "target_files": ["b.py", "shared.py"],
            "fail_to_pass": ["tests/test_b.py::test_b"],
            "pass_to_pass": ["tests/test_shared.py::test_shared"],
        },
        {
            "instance_id": "t3",
            "repository_id": REPOSITORY,
            "base_commit_full": REVISION,
            "eligible": True,
            "target_files": ["c.py"],
            "fail_to_pass": ["tests/test_c.py::test_c"],
            "pass_to_pass": [],
        },
        {
            "instance_id": "t4",
            "repository_id": REPOSITORY,
            "base_commit_full": REVISION,
            "eligible": True,
            "target_files": ["d.py"],
            "fail_to_pass": ["tests/test_d.py::test_d"],
            "pass_to_pass": [],
        },
    ]


def episode_rows():
    return [
        {
            "episode_id": "example-n4-seed17",
            "repository_id": REPOSITORY,
            "base_commit_full": REVISION,
            "task_ids": ["t1", "t2", "t3", "t4"],
            "N": 4,
            "delta": 0.5,
            "rho": 1 / 6,
            "workspace_replicas": 2,
            "validation_worker_multiplier": 1.0,
            "validation_workers": 4,
            "seed": 17,
            "source_refs": ["selection/final-episodes.jsonl#example-n4-seed17"],
        }
    ]


def h_rows():
    return [
        {
            "repository_id": REPOSITORY,
            "task_i": "t1",
            "task_j": "t2",
            "shared_target_files": ["shared.py"],
        }
    ]


def make_inputs(root: Path) -> dict[str, Path]:
    tasks = write_jsonl(root / "tasks.jsonl", task_rows())
    episodes = write_jsonl(root / "episodes.jsonl", episode_rows())
    h_edges = write_jsonl(root / "h_edges.jsonl", h_rows())
    source = root / "cochange-evidence.jsonl"
    source.write_text('{"pair":"a.py|b.py","joint":2}\n', encoding="utf-8")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    interaction = write_json(
        root / "interaction.json",
        {
            "schema": "pact.confirmatory-interaction/v1",
            "status": "FROZEN",
            "weight_policy": {
                "name": "fixture-jaccard",
                "version": 1,
                "normalization": "joint_over_union",
                "truncation": "none",
                "collision_policy": "unit_same_file",
                "independent_of_h": True,
            },
            "source_artifacts": [
                {"path": source.name, "sha256": source_hash}
            ],
            "repositories": [
                {
                    "repository_id": REPOSITORY,
                    "revision": REVISION,
                    "default_collision": 1.0,
                    "collision": {},
                    "windows_disjoint": True,
                    "edges": [
                        {
                            "left": "a.py",
                            "right": "b.py",
                            "weight": 0.5,
                            "evidence_types": ["COCHANGE"],
                            "evidence_refs": ["cochange-evidence.jsonl:1"],
                            "evidence_timestamp": "2025-01-01T00:00:00Z",
                            "cutoff_timestamp": "2026-01-01T00:00:00Z",
                            "future_leakage": False,
                        }
                    ],
                }
            ],
        },
    )
    protocol = root / "PLAN.md"
    protocol.write_text("# Frozen fixture protocol\n", encoding="utf-8")
    return {
        "tasks_path": tasks,
        "episodes_path": episodes,
        "h_edges_path": h_edges,
        "interaction_path": interaction,
        "parameters_path": parameters(root / "parameters.yaml"),
        "protocol_path": protocol,
    }


def compile_fixture(root: Path, **overrides):
    kwargs = {
        **make_inputs(root),
        "code_revision": CODE_REVISION,
        "output_root": root / "out",
        "shards": 2,
    }
    kwargs.update(overrides)
    return compile_confirmatory(**kwargs)


def test_compiler_emits_bound_confirmatory_manifest_and_lock(tmp_path):
    report = compile_fixture(tmp_path)

    assert report["status"] == "PASS"
    assert report["episodes"] == 1
    assert report["N_levels"] == [4]
    assert report["delta_min"] == 0.5
    manifest = EpisodeManifest.from_path(
        tmp_path / "out/manifests/example-n4-seed17.json"
    )
    assert manifest.evidence_class == "confirmatory"
    assert manifest.parameters_file_checksum == report["parameter_identity"][
        "file_checksum"
    ]
    assert manifest.notes["overlap"]["delta"] == 0.5
    assert manifest.notes["overlap"]["rho"] == pytest.approx(1 / 6)
    assert manifest.notes["interaction_evidence_types"] == ["COCHANGE"]
    assert manifest.candidate_generation.topology.workspace_replicas == 2
    assert manifest.candidate_generation.topology.validation_workers == 4

    lock = json.loads(
        (tmp_path / "out/freeze_lock.json").read_text(encoding="utf-8")
    )
    assert "manifests/example-n4-seed17.json" in lock["outputs"]
    assert len(lock["interaction_source_checksums"]) == 1
    shard_entries = [
        line
        for path in sorted((tmp_path / "out/shards").iterdir())
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert shard_entries == ["../manifests/example-n4-seed17.json"]


def test_output_manifests_are_deterministic(tmp_path):
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first = make_inputs(first_root)
    second = make_inputs(second_root)
    compile_confirmatory(
        **first,
        code_revision=CODE_REVISION,
        output_root=first_root / "out",
        shards=2,
    )
    compile_confirmatory(
        **second,
        code_revision=CODE_REVISION,
        output_root=second_root / "out",
        shards=2,
    )
    first_manifest = (first_root / "out/manifests/example-n4-seed17.json").read_text()
    second_manifest = (second_root / "out/manifests/example-n4-seed17.json").read_text()
    assert first_manifest == second_manifest


def test_compiler_rejects_h_that_disagrees_with_target_files(tmp_path):
    inputs = make_inputs(tmp_path)
    write_jsonl(inputs["h_edges_path"], [])
    output = tmp_path / "out"
    with pytest.raises(ConfirmatoryDataError, match="H is missing"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=output,
        )
    assert not output.exists()


def test_compiler_rejects_non_frozen_g(tmp_path):
    inputs = make_inputs(tmp_path)
    payload = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    payload["status"] = "CANDIDATE"
    write_json(inputs["interaction_path"], payload)
    with pytest.raises(ConfirmatoryDataError, match="status must be FROZEN"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "out",
        )


def test_pilot_compiler_accepts_candidate_g_without_freeze_artifacts(tmp_path):
    inputs = make_inputs(tmp_path)
    episodes = episode_rows()
    episodes[0]["partition"] = "pilot"
    write_jsonl(inputs["episodes_path"], episodes)
    interaction = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    interaction["status"] = "CANDIDATE"
    write_json(inputs["interaction_path"], interaction)

    report = compile_pilot(
        **inputs,
        code_revision=CODE_REVISION,
        output_root=tmp_path / "pilot-out",
        shards=2,
    )

    manifest = EpisodeManifest.from_path(
        tmp_path / "pilot-out/manifests/example-n4-seed17.json.gz"
    )
    assert report["schema"] == "pact.pilot-data-compile/v1"
    assert report["evidence_class"] == "pilot"
    assert report["required_partition"] == "pilot"
    assert manifest.evidence_class == "pilot"
    assert (tmp_path / "pilot-out/pilot_lock.json").is_file()
    assert (tmp_path / "pilot-out/pilot_compile_report.json").is_file()
    assert not (tmp_path / "pilot-out/freeze_lock.json").exists()
    assert not (tmp_path / "pilot-out/freeze_report.json").exists()
    lock = json.loads(
        (tmp_path / "pilot-out/pilot_lock.json").read_text(encoding="utf-8")
    )
    for relative, expected in lock["outputs"].items():
        payload = (tmp_path / "pilot-out" / relative).read_bytes()
        assert b"\r\n" not in payload or relative.endswith(".json.gz")
        assert hashlib.sha256(payload).hexdigest() == expected


def test_pilot_compiler_rejects_non_pilot_partition(tmp_path):
    inputs = make_inputs(tmp_path)
    episodes = episode_rows()
    episodes[0]["partition"] = "confirmatory_initial"
    write_jsonl(inputs["episodes_path"], episodes)
    interaction = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    interaction["status"] = "CANDIDATE"
    write_json(inputs["interaction_path"], interaction)

    with pytest.raises(ConfirmatoryDataError, match="partition must be 'pilot'"):
        compile_pilot(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "pilot-out",
        )


def test_compiler_rejects_future_leakage(tmp_path):
    inputs = make_inputs(tmp_path)
    payload = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    payload["repositories"][0]["edges"][0]["evidence_timestamp"] = (
        "2027-01-01T00:00:00Z"
    )
    write_json(inputs["interaction_path"], payload)
    with pytest.raises(ConfirmatoryDataError, match="future leakage"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "out",
        )


def test_compiler_rejects_unapproved_missing_independent_g_edge(tmp_path):
    inputs = make_inputs(tmp_path)
    payload = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    payload["repositories"][0]["edges"] = []
    write_json(inputs["interaction_path"], payload)
    with pytest.raises(
        ConfirmatoryDataError, match="no independently evidenced G edge"
    ):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "out",
        )


def test_compiler_retains_predeclared_no_independent_edge_control(tmp_path):
    inputs = make_inputs(tmp_path)
    payload = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    payload["repositories"][0]["edges"] = []
    payload["weight_policy"]["zero_independent_edge_policy"] = (
        "retain_as_declared_control"
    )
    write_json(inputs["interaction_path"], payload)

    report = compile_confirmatory(
        **inputs,
        code_revision=CODE_REVISION,
        output_root=tmp_path / "out",
    )

    assert report["declared_no_independent_g_edge_controls"] == 1
    assert report["collision_only_no_independent_g_evidence"] == 1
    assert report["zero_interaction_controls"] == 0
    manifest = EpisodeManifest.from_path(
        tmp_path / "out/manifests/example-n4-seed17.json"
    )
    assert manifest.notes["interaction_control_class"] == (
        "collision_only_no_independent_g_evidence"
    )
    assert manifest.notes["direct_collision_resources"] == ["shared.py"]


def test_compiler_calls_control_zero_interaction_only_after_cost_check(tmp_path):
    inputs = make_inputs(tmp_path)
    payload = json.loads(inputs["interaction_path"].read_text(encoding="utf-8"))
    payload["repositories"][0]["edges"] = []
    payload["repositories"][0]["default_collision"] = 0.0
    payload["weight_policy"]["zero_independent_edge_policy"] = (
        "retain_as_declared_control"
    )
    write_json(inputs["interaction_path"], payload)

    report = compile_confirmatory(
        **inputs,
        code_revision=CODE_REVISION,
        output_root=tmp_path / "out",
    )

    assert report["collision_only_no_independent_g_evidence"] == 0
    assert report["zero_interaction_controls"] == 1
    manifest = EpisodeManifest.from_path(
        tmp_path / "out/manifests/example-n4-seed17.json"
    )
    assert manifest.notes["interaction_control_class"] == "zero_interaction_control"
    assert manifest.notes["direct_collision_resources"] == []


def test_compiler_rejects_task_without_explicit_eligibility(tmp_path):
    inputs = make_inputs(tmp_path)
    rows = task_rows()
    rows[0]["eligible"] = None
    write_jsonl(inputs["tasks_path"], rows)
    with pytest.raises(ConfirmatoryDataError, match="eligible=true"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "out",
        )


def test_compiler_never_overwrites_existing_evidence(tmp_path):
    inputs = make_inputs(tmp_path)
    output = tmp_path / "out"
    output.mkdir()
    (output / "existing.json").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ConfirmatoryDataError, match="never overwritten"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=output,
        )


def test_compiler_rejects_unsafe_episode_filename(tmp_path):
    inputs = make_inputs(tmp_path)
    rows = episode_rows()
    rows[0]["episode_id"] = "../escaped"
    write_jsonl(inputs["episodes_path"], rows)
    with pytest.raises(ConfirmatoryDataError, match="safe file identifier"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "out",
        )
    assert not (tmp_path / "escaped.json").exists()


def test_compiler_rejects_non_normalized_repository_resource(tmp_path):
    inputs = make_inputs(tmp_path)
    rows = task_rows()
    rows[0]["target_files"] = ["../outside.py"]
    write_jsonl(inputs["tasks_path"], rows)
    with pytest.raises(ConfirmatoryDataError, match="repository-relative POSIX path"):
        compile_confirmatory(
            **inputs,
            code_revision=CODE_REVISION,
            output_root=tmp_path / "out",
        )


def test_compiler_accepts_parquet_relational_inputs(tmp_path):
    inputs = make_inputs(tmp_path)
    inputs["tasks_path"] = write_parquet(tmp_path / "tasks.parquet", task_rows())
    inputs["episodes_path"] = write_parquet(
        tmp_path / "episodes.parquet", episode_rows()
    )
    inputs["h_edges_path"] = write_parquet(tmp_path / "h_edges.parquet", h_rows())

    report = compile_confirmatory(
        **inputs,
        code_revision=CODE_REVISION,
        output_root=tmp_path / "out",
    )

    assert report["status"] == "PASS"
    assert report["episodes"] == 1
