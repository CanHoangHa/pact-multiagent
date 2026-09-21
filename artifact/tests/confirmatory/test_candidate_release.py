from __future__ import annotations

import json
import zipfile

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pact_artifact.data.confirmatory.candidate_release import (
    CandidateReleaseError,
    build_release_descriptor,
    ordered_membership_sha256,
    verify_candidate_bundle,
    verify_candidate_payload,
    write_release_descriptor,
    write_provenance_manifest,
)
from pact_artifact.data.confirmatory.candidate_verifier import (
    CandidateVerifierError,
    verify_candidate_g40,
    verify_candidate_semantics,
)
from pact_artifact.data.confirmatory.decision_identity import decision_semantic_sha256


def test_candidate_payload_root_excludes_its_own_provenance_and_detects_mutation(tmp_path):
    inputs = tmp_path / "inputs"
    graph = tmp_path / "graph"
    inputs.mkdir()
    graph.mkdir()
    (inputs / "split.json").write_text('{"rows":40}\n', encoding="utf-8")
    (graph / "interaction_weights_primary.json").write_text("{}\n", encoding="utf-8")
    provenance = tmp_path / "candidate_provenance.json"

    manifest = write_provenance_manifest(provenance, {"inputs": inputs, "graph": graph})
    assert verify_candidate_payload(
        {"inputs": inputs, "graph": graph},
        provenance,
        expected_payload_root=manifest["candidate_payload_root"],
    )["status"] == "PASS"

    (graph / "interaction_weights_primary.json").write_text('{"changed":true}\n', encoding="utf-8")
    with pytest.raises(CandidateReleaseError, match="differs"):
        verify_candidate_payload({"inputs": inputs, "graph": graph}, provenance)


def test_candidate_bundle_must_exactly_match_inventory(tmp_path):
    inputs, graph = tmp_path / "inputs", tmp_path / "graph"
    inputs.mkdir()
    graph.mkdir()
    (inputs / "a.json").write_text("{}\n", encoding="utf-8")
    provenance = graph / "candidate_provenance.json"
    write_provenance_manifest(provenance, {"inputs": inputs, "graph": graph})
    bundle = tmp_path / "candidate.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.write(inputs / "a.json", "inputs/a.json")
        archive.write(provenance, "graph/candidate_provenance.json")
    assert verify_candidate_bundle(
        bundle, {"inputs": inputs, "graph": graph}, provenance
    )["status"] == "PASS"

    with zipfile.ZipFile(bundle, "a") as archive:
        archive.writestr("unexpected.txt", "bad")
    with pytest.raises(CandidateReleaseError, match="inventory differs"):
        verify_candidate_bundle(bundle, {"inputs": inputs, "graph": graph}, provenance)


def test_release_descriptor_requires_external_hashes():
    descriptor = build_release_descriptor(
        candidate_payload_root="a" * 64,
        bundle_sha256="b" * 64,
        ordered_membership_sha256="c" * 64,
        decision_semantic_sha256="d" * 64,
        builder_revision="e" * 40,
        builder_tracked_tree_sha256="f" * 64,
        git_version="git version fixture",
        source_input_sha256={"tasks": "1" * 64},
        algorithm_versions={"raw_ancestry": "raw-ancestry-set/v1"},
    )
    assert descriptor["status"] == "CANDIDATE_NOT_FROZEN"
    assert descriptor["dirty_tree"] is False


def test_candidate_verifier_rejects_coordinated_internal_payload_change(tmp_path):
    inputs, graph = tmp_path / "inputs", tmp_path / "graph"
    inputs.mkdir()
    graph.mkdir()
    initial = [f"owner/initial-{index:02d}" for index in range(20)]
    expansion = [f"owner/expansion-{index:02d}" for index in range(20)]
    candidates = [
        {
            "candidate_rank": rank,
            "repository_id": repository,
            "base_commit_full": f"{rank:040x}",
            "source_partition": "confirmatory_initial" if rank <= 20 else "confirmatory_expansion",
            "reserve_rank": None if rank <= 20 else rank - 20,
        }
        for rank, repository in enumerate(initial + expansion, start=1)
    ]
    ineligible = [f"owner/ineligible-{index}" for index in range(4)]
    decision = {
        "status": "FROZEN",
        "repository_protocol": {
            "initial_confirmatory_repositories": 20,
            "maximum_confirmatory_repositories": 40,
            "ineligible_repository_records": [
                {
                    "repository_id": repository,
                    "eligible_h_tasks": index + 1,
                    "exclusion_reason": "ELIGIBLE_H_TASKS_LT_MAX_PRIMARY_N",
                }
                for index, repository in enumerate(ineligible)
            ],
        },
    }
    decision_path = tmp_path / "decision.json"
    decision_path.write_text(json.dumps(decision), encoding="utf-8")
    (inputs / "confirmatory_40_manifest.json").write_text(
        json.dumps(
            {
                "schema": "pact.confirmatory-g40-manifest/v1",
                "status": "CANDIDATE_NOT_FROZEN",
                "decision_semantic_sha256": decision_semantic_sha256(decision),
                "repositories": candidates,
            }
        ),
        encoding="utf-8",
    )
    split = []
    for row in candidates:
        split.append(
            {
                "repository_id": row["repository_id"],
                "base_commit_full": row["base_commit_full"],
                "partition": row["source_partition"],
                "eligibility_status": "ELIGIBLE_FROZEN_PRE_PILOT",
                "exclusion_reason": None,
                "eligible_h_tasks": 32,
                "candidate_rank": row["candidate_rank"],
                "reserve_rank": row["reserve_rank"],
            }
        )
    split.extend(
        {
            "repository_id": f"owner/pilot-{index}",
            "base_commit_full": f"{100 + index:040x}",
            "partition": "pilot",
            "eligibility_status": "ELIGIBLE_FROZEN_PRE_PILOT",
            "exclusion_reason": None,
            "eligible_h_tasks": 32,
            "candidate_rank": None,
            "reserve_rank": None,
        }
        for index in range(5)
    )
    split.extend(
        {
            "repository_id": f"owner/reserve-{index}",
            "base_commit_full": f"{200 + index:040x}",
            "partition": "reserve",
            "eligibility_status": "ELIGIBLE_FROZEN_PRE_PILOT",
            "exclusion_reason": None,
            "eligible_h_tasks": 32,
            "candidate_rank": None,
            "reserve_rank": index + 21,
        }
        for index in range(15)
    )
    split.extend(
        {
            "repository_id": repository,
            "base_commit_full": f"{300 + index:040x}",
            "partition": "ineligible",
            "eligibility_status": "INELIGIBLE_COMMON_SUPPORT",
            "exclusion_reason": "ELIGIBLE_H_TASKS_LT_MAX_PRIMARY_N",
            "eligible_h_tasks": index + 1,
            "candidate_rank": None,
            "reserve_rank": None,
        }
        for index, repository in enumerate(ineligible)
    )
    pq.write_table(pa.Table.from_pylist(split), inputs / "repository_split.parquet")
    pq.write_table(
        pa.Table.from_pylist(
            [{"repository_id": row["repository_id"], "resource": "a.py"} for row in candidates]
        ),
        inputs / "resource_projection.parquet",
    )
    (graph / "confirmatory_40_manifest.json").write_bytes(
        (inputs / "confirmatory_40_manifest.json").read_bytes()
    )
    for filename, variant in {
        "interaction_weights_primary.json": "primary",
        "interaction_weights_sensitivity_730d.json": "sensitivity_730d",
        "interaction_weights_sensitivity_include_large.json": "sensitivity_include_large",
    }.items():
        (graph / filename).write_text(
            json.dumps(
                {
                    "status": "CANDIDATE",
                    "variant": variant,
                    "source_artifacts": [],
                    "repositories": [
                        {
                            "repository_id": row["repository_id"],
                            "revision": row["base_commit_full"],
                            "candidate_rank": row["candidate_rank"],
                            "raw_ancestry": {
                                "schema": "pact.raw-ancestry-set/v1",
                                "algorithm_version": "raw-ancestry-set/v1",
                                "object_format": "sha1",
                                "base_commit_full": row["base_commit_full"],
                                "base_commit_included": False,
                            },
                            "edges": [],
                        }
                        for row in candidates
                    ],
                }
            ),
            encoding="utf-8",
        )
    provenance_path = tmp_path / "candidate_provenance.json"
    provenance = write_provenance_manifest(provenance_path, {"inputs": inputs, "graph": graph})
    descriptor_path = tmp_path / "CANDIDATE_40_RELEASE.json"
    write_release_descriptor(
        descriptor_path,
        build_release_descriptor(
            candidate_payload_root=provenance["candidate_payload_root"],
            bundle_sha256="a" * 64,
            ordered_membership_sha256=ordered_membership_sha256(candidates),
            decision_semantic_sha256=decision_semantic_sha256(decision),
            builder_revision="b" * 40,
            builder_tracked_tree_sha256="c" * 64,
            git_version="git version fixture",
            source_input_sha256={"tasks": "d" * 64},
            algorithm_versions={"raw_ancestry": "raw-ancestry-set/v1"},
        ),
    )
    assert verify_candidate_g40(
        decision_record=decision_path,
        inputs_root=inputs,
        graph_root=graph,
        provenance_path=provenance_path,
        release_descriptor=descriptor_path,
    )["status"] == "PASS"

    split_path = inputs / "repository_split.parquet"
    original_split = split_path.read_bytes()
    mutated_split = pq.read_table(split_path).to_pylist()
    next(row for row in mutated_split if row["partition"] == "ineligible")[
        "exclusion_reason"
    ] = "CHANGED"
    pq.write_table(pa.Table.from_pylist(mutated_split), split_path)
    provenance_path.unlink()
    write_provenance_manifest(provenance_path, {"inputs": inputs, "graph": graph})
    with pytest.raises(CandidateVerifierError, match="ineligible rows"):
        verify_candidate_semantics(
            decision_record=decision_path,
            inputs_root=inputs,
            graph_root=graph,
            provenance_path=provenance_path,
        )
    split_path.write_bytes(original_split)
    provenance_path.unlink()
    write_provenance_manifest(provenance_path, {"inputs": inputs, "graph": graph})

    # Updating the internal provenance after mutation does not bless the payload:
    # the external descriptor remains the pre-outcome root of trust.
    (graph / "interaction_weights_primary.json").write_text("{}", encoding="utf-8")
    provenance_path.unlink()
    write_provenance_manifest(provenance_path, {"inputs": inputs, "graph": graph})
    with pytest.raises(CandidateVerifierError, match="wrong graph variant|does not bind"):
        verify_candidate_g40(
            decision_record=decision_path,
            inputs_root=inputs,
            graph_root=graph,
            provenance_path=provenance_path,
            release_descriptor=descriptor_path,
        )
