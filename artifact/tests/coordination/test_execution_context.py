from __future__ import annotations

import dataclasses
import hashlib
import json
import pickle
from pathlib import Path
from types import MappingProxyType
from types import SimpleNamespace

import pytest

from pact_artifact.coordination.adapter import adapt
from pact_artifact.coordination.execution_context import (
    ActiveReleaseBinding,
    ExecutionPlanSnapshot,
    VerifiedExecutionContext,
    canonical_worker_lock_identity,
    canonical_worker_runner_identity,
    create_verified_execution_context,
    ParameterAuthorization,
    revalidate_execution_plan,
    validate_runner_identity,
    validate_worker_lock_identity,
    verify_execution_cell,
    verify_execution_boundary,
)
from pact_artifact.coordination.extension import extension_episode
from pact_artifact.coordination.parameters import load_parameters
from pact_artifact.coordination.provenance import CellKey, canonical_json_sha256
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.release_contract import (
    CELL_PLAN_LOCK_V2_SCHEMA,
    build_cell_plan_lock_v2,
    build_release_descriptor,
    canonical_lock_checksum_payload,
    contract_json_bytes,
    derive_protocol_controls,
    validate_cell_plan_lock_v2,
)
from pact_artifact.coordination.release_index import (
    ActiveManifestIndex,
    ManifestIndexRecord,
)
from pact_artifact.coordination.runner import AllocationRunner, ExtensionExecutionIdentity
from pact_artifact.coordination.methods import IndependentChoice
from pact_artifact.coordination.runtime import RuntimeRunSpec
from pact_artifact.coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)


def _binding(tmp_path: Path) -> SimpleNamespace:
    manifest = tmp_path / "m1.json"
    manifest.write_bytes(b"manifest")
    checksum = hashlib.sha256(manifest.read_bytes()).hexdigest()
    index = ActiveManifestIndex(
        path=(tmp_path / "manifest_index.jsonl").as_posix(),
        sha256="a" * 64,
        records=(
            ManifestIndexRecord(
                manifest_id="m1",
                path="m1.json",
                sha256=checksum,
                partition="pilot",
                evidence_class="pilot",
            ),
        ),
    )
    key = CellKey("m1", "independent_choice", 1.0, 0, 0)
    lock_payload = {
        "schema": "pact.cell-plan-lock/v2",
        "lock_version": 2,
        "lock_checksum": "e" * 64,
        "release": {"id": "release-1", "namespace": "namespace-1"},
        "protocol": {"version": "runtime-confirmatory-v5", "sha256": "b" * 64},
        "manifest_index": {"path": "manifest_index.jsonl", "sha256": "a" * 64},
        "partition": "pilot",
        "evidence_class": "pilot",
        "cell_plan": {
            "cell_plan_id": "plan-1",
            "cell_plan_family": "primary_gamma",
            "cell_keys": [
                {
                    "manifest_id": key.manifest_id,
                    "method_id": key.method_id,
                    "gamma": key.gamma,
                    "seed_slot": key.seed_slot,
                    "repetition_index": key.repetition_index,
                }
            ],
            "cell_plan_checksum": "c" * 64,
            "provenance": {
                "bundle_checksum": "1" * 64,
                "manifest_list_checksum": "2" * 64,
                "bundle_generation_revision": "bundle-revision",
                "execution_revision": "execution-revision",
                "repo_tree_sha256": "3" * 64,
                "analysis_revision": "analysis-revision",
                "trace_schema_version": "2.0.0",
                "package_lock_checksum": "4" * 64,
                "package_set_checksum": "5" * 64,
                "python_implementation": "cpython",
                "python_version": "3.14.0",
                "solver_identity_checksum": "6" * 64,
            },
        },
        "runtime_image": {
            "status": "recorded_build_identity",
            "identity": "synthetic-image",
        },
    }
    release_payload = {
        "release_id": "release-1",
        "release_namespace": "namespace-1",
        "release_checksum": "d" * 64,
        "protocol": {"version": "runtime-confirmatory-v5", "sha256": "b" * 64},
        "manifest_index": {"path": "manifest_index.jsonl", "sha256": "a" * 64},
        "partition": "pilot",
        "evidence_class": "pilot",
        "cell_plan_id": "plan-1",
        "cell_plan_checksum": "c" * 64,
        "result_schema_version": "pact.result/v5",
    }
    return ActiveReleaseBinding._from_loaded(
        index=index,
        lock=SimpleNamespace(payload=lock_payload),
        release=SimpleNamespace(payload=release_payload),
        protocol=SimpleNamespace(
            protocol_version="runtime-confirmatory-v5", checksum="b" * 64
        ),
        protocol_path=tmp_path / "protocol.yaml",
        lock_path=tmp_path / "lock.json",
        repo_root=tmp_path,
        release_path=tmp_path / "release.json",
    )


def _validated_test_context(monkeypatch, tmp_path):
    binding = _binding(tmp_path)
    key = CellKey("m1", "independent_choice", 1.0, 0, 0)
    monkeypatch.setattr(
        "pact_artifact.coordination.execution_context.EpisodeManifest.from_path",
        lambda path: SimpleNamespace(episode_id="m1", checksum=lambda: "f" * 64),
    )
    monkeypatch.setattr(
        "pact_artifact.coordination.execution_context.load_active_release",
        lambda release_path, repo_root: binding,
    )
    monkeypatch.setattr(
        "pact_artifact.coordination.execution_context.iter_protocol_cells",
        lambda protocol, episode_id: (
            SimpleNamespace(
                episode_id=episode_id,
                method_id="independent_choice",
                gamma=1.0,
                seed_slot=0,
                repetition_index=0,
            ),
        ),
    )
    context = create_verified_execution_context(
        binding,
        [tmp_path / "m1.json"],
        [key],
    )
    return context, key


def test_forged_context_via_object_new_is_rejected(monkeypatch, tmp_path):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    forged = object.__new__(VerifiedExecutionContext)
    for field in context.__dataclass_fields__:
        object.__setattr__(forged, field, getattr(context, field))
    object.__setattr__(forged, "release_id", "forged-release")
    with pytest.raises(ValueError, match="release|evidence|authoritative"):
        revalidate_execution_plan(forged)


def test_forged_context_surviving_pickle_is_rejected(monkeypatch, tmp_path):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    forged = object.__new__(VerifiedExecutionContext)
    for field in context.__dataclass_fields__:
        object.__setattr__(forged, field, getattr(context, field))
    object.__setattr__(forged, "lock_checksum", "0" * 64)
    restored = pickle.loads(pickle.dumps(forged))
    with pytest.raises(ValueError, match="lock|evidence|authoritative"):
        revalidate_execution_plan(restored)


@pytest.mark.parametrize(
    "field,value,match",
    [
        ("release_id", "other-release", "release"),
        ("release_namespace", "other-namespace", "release"),
        ("release_checksum", "0" * 64, "release"),
        ("lock_checksum", "0" * 64, "lock"),
        ("partition", "confirmatory", "partition"),
        ("evidence_class", "confirmatory", "evidence"),
        ("inference_class", "exploratory_sensitivity", "inference"),
        ("cell_plan_id", "other-plan", "cell"),
        ("cell_plan_checksum", "0" * 64, "cell"),
        ("authorized_manifest_ids", ("other-manifest",), "manifest"),
        (
            "authorized_cells",
            (CellKey("m1", "independent_choice", 0.25, 0, 0),),
            "cell",
        ),
    ],
)
def test_context_identity_mismatch_fails_revalidation(
    monkeypatch, tmp_path, field, value, match
):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    forged = dataclasses.replace(context, **{field: value})
    with pytest.raises(ValueError, match=f"{match}|self-consistent|authoritative"):
        revalidate_execution_plan(forged)


def test_valid_serialized_context_requires_authoritative_revalidation(monkeypatch, tmp_path):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    restored = pickle.loads(pickle.dumps(context))
    snapshot = revalidate_execution_plan(restored)
    assert snapshot.context.plan_checksum == context.plan_checksum
    assert verify_execution_boundary(
        restored,
        expected_cell=key,
        expected_manifest=snapshot.manifests[0],
    ).context.plan_checksum == context.plan_checksum


def test_verified_snapshot_rejects_outside_cells_without_revalidation(
    monkeypatch, tmp_path
):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    manifest = snapshot.manifest_by_id[key.manifest_id]

    verify_execution_cell(
        snapshot,
        expected_cell=key,
        expected_manifest=manifest,
    )
    with pytest.raises(ValueError, match="not authorized"):
        verify_execution_cell(
            snapshot,
            expected_cell=CellKey("m1", "ilp", 1.0, 0, 0),
            expected_manifest=manifest,
        )


def test_verified_snapshot_rejects_manifest_checksum_mutation(
    monkeypatch, tmp_path
):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    mutated = SimpleNamespace(episode_id=key.manifest_id, checksum=lambda: "0" * 64)

    with pytest.raises(ValueError, match="checksum"):
        verify_execution_cell(
            snapshot,
            expected_cell=key,
            expected_manifest=mutated,
        )


def test_verified_snapshot_rejects_filesystem_manifest_mutation_without_revalidation(
    monkeypatch, tmp_path
):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    manifest_path = Path(context.manifest_paths[0])
    manifest_path.write_bytes(b"mutated-after-preflight")
    mutated_file_checksum = hashlib.sha256(manifest_path.read_bytes()).hexdigest()

    with pytest.raises(ValueError, match="file checksum"):
        verify_execution_cell(
            snapshot,
            expected_cell=key,
            expected_manifest=snapshot.manifest_by_id[key.manifest_id],
            expected_manifest_file_checksum=mutated_file_checksum,
        )


def test_verified_snapshot_authorization_state_is_immutable(monkeypatch, tmp_path):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)

    with pytest.raises(TypeError):
        snapshot.manifest_by_id[key.manifest_id] = object()
    with pytest.raises(TypeError):
        snapshot.manifest_checksums[key.manifest_id] = "0" * 64
    with pytest.raises(TypeError):
        snapshot.context.authorized_manifest_records[0]["sha256"] = "0" * 64
    with pytest.raises(TypeError):
        snapshot.binding.release.payload["release_id"] = "other-release"
    with pytest.raises(TypeError):
        snapshot.binding.lock.payload["cell_plan"]["cell_plan_id"] = "other-plan"


def test_verified_snapshot_detects_mutated_canonical_manifest(monkeypatch, tmp_path):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    canonical = snapshot.manifests[0]
    canonical.checksum = lambda: "0" * 64

    with pytest.raises(ValueError, match="checksum|manifest"):
        verify_execution_cell(snapshot, expected_cell=key, expected_manifest=canonical)


def test_verified_snapshot_binds_effective_parameters_and_freezes_nested_state(
    monkeypatch, tmp_path
):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    parameters = load_parameters()
    authorization = ParameterAuthorization(
        file_checksum=parameters.file_checksum,
        effective_checksum=parameters.checksum,
    )
    object.__setattr__(
        snapshot,
        "parameter_authorizations",
        MappingProxyType({key.gamma: authorization}),
    )
    manifest = snapshot.manifest_by_id[key.manifest_id]

    verify_execution_cell(
        snapshot, expected_cell=key, expected_manifest=manifest, parameters=parameters
    )
    altered_classes = dict(parameters.delay_classes)
    altered_classes["repository_resource"] = dataclasses.replace(
        altered_classes["repository_resource"],
        alpha=altered_classes["repository_resource"].alpha + 1.0,
    )
    altered_effective = dataclasses.replace(parameters, delay_classes=altered_classes)
    with pytest.raises(ValueError, match="effective parameter checksum"):
        verify_execution_cell(
            snapshot,
            expected_cell=key,
            expected_manifest=manifest,
            parameters=altered_effective,
        )
    altered_file = dataclasses.replace(parameters, file_checksum="0" * 64)
    with pytest.raises(ValueError, match="parameter file checksum"):
        verify_execution_cell(
            snapshot,
            expected_cell=key,
            expected_manifest=manifest,
            parameters=altered_file,
        )
    with pytest.raises(TypeError):
        parameters.delay_classes["repository_resource"] = object()


def test_runner_identity_mismatch_is_rejected_from_snapshot(monkeypatch, tmp_path):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    schema, environment = canonical_worker_runner_identity(snapshot)
    forged = dict(environment)
    forged["cell_plan_id"] = "other-plan"

    validate_runner_identity(snapshot, schema, environment)
    with pytest.raises(ValueError, match="runner identity mismatch"):
        validate_runner_identity(snapshot, schema, forged)


def test_valid_evidence_payload_round_trips_canonical_cells(monkeypatch, tmp_path):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    payload = context.to_payload()
    restored = VerifiedExecutionContext.from_payload(payload)

    assert restored.authorized_cells == context.authorized_cells
    assert restored.to_payload() == payload


def test_selection_identity_round_trips_in_execution_evidence(monkeypatch, tmp_path):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    exploratory = dataclasses.replace(
        context,
        inference_class="exploratory_sensitivity",
        selection_identity_sha256="8" * 64,
        selection_lock_checksum="9" * 64,
    )

    restored = VerifiedExecutionContext.from_payload(exploratory.to_payload())

    assert restored.inference_class == "exploratory_sensitivity"
    assert restored.selection_identity_sha256 == "8" * 64
    assert restored.selection_lock_checksum == "9" * 64


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda payload: payload["cell_plan"].update({"cells": []}), "cell identity"),
        (
            lambda payload: payload["cell_plan"].update(
                {"cells": [{"method_id": "independent_choice", "gamma": 1.0}]}
            ),
            "manifest_id",
        ),
        (
            lambda payload: payload["cell_plan"].update(
                {
                    "cells": payload["cell_plan"]["cells"]
                    + payload["cell_plan"]["cells"]
                }
            ),
            "duplicate",
        ),
    ],
)
def test_malformed_serialized_cell_identity_fails_closed(
    monkeypatch, tmp_path, mutate, match
):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    payload = context.to_payload()
    mutate(payload)

    with pytest.raises(ValueError, match=match):
        VerifiedExecutionContext.from_payload(payload)


def test_authoritative_manifest_mutation_after_preflight_fails_at_execution_boundary(
    monkeypatch, tmp_path
):
    context, key = _validated_test_context(monkeypatch, tmp_path)
    revalidate_execution_plan(context)
    Path(context.manifest_paths[0]).write_bytes(b"mutated-manifest")

    with pytest.raises(ValueError, match="checksum|authoritative|manifest"):
        verify_execution_boundary(
            context,
            expected_cell=key,
            expected_manifest=SimpleNamespace(
                episode_id="m1", checksum=lambda: "f" * 64
            ),
        )


def test_worker_lock_identity_is_canonical_and_all_mismatches_fail(
    monkeypatch, tmp_path
):
    context, _key = _validated_test_context(monkeypatch, tmp_path)
    snapshot = revalidate_execution_plan(context)
    supplied = canonical_worker_lock_identity(snapshot)
    assert canonical_worker_runner_identity(snapshot)[0] == "2.0.0"

    mutations = {
        "lock_checksum": "0" * 64,
        "lock_version": 1,
        "release_id": "other-release",
        "release_namespace": "other-namespace",
        "protocol_checksum": "0" * 64,
        "manifest_index_sha256": "0" * 64,
        "partition": "confirmatory",
        "evidence_class": "confirmatory",
        "cell_plan_checksum": "0" * 64,
        "cell_plan_id": "other-plan",
    }
    for field, value in mutations.items():
        forged = dict(supplied)
        forged[field] = value
        with pytest.raises(ValueError, match="worker lock identity|schema"):
            validate_worker_lock_identity(snapshot, forged)

    contradictory_schema = dict(supplied)
    contradictory_schema["schema_version"] = "pact.cell-plan-lock/v1"
    with pytest.raises(ValueError, match="schema"):
        validate_worker_lock_identity(snapshot, contradictory_schema)


def test_direct_active_release_binding_fabrication_is_rejected():
    with pytest.raises(TypeError, match="release path"):
        ActiveReleaseBinding(
            release=object(),
            lock=object(),
            protocol=object(),
            protocol_path=Path("protocol.yaml"),
            lock_path=Path("lock.json"),
            index=object(),
            repo_root=Path("."),
        )


def test_context_is_created_only_from_validated_binding(monkeypatch, tmp_path):
    binding = _binding(tmp_path)
    monkeypatch.setattr(
        "pact_artifact.coordination.execution_context.EpisodeManifest.from_path",
        lambda path: SimpleNamespace(episode_id="m1"),
    )
    context = create_verified_execution_context(
        binding,
        [tmp_path / "m1.json"],
        [CellKey("m1", "independent_choice", 1.0, 0, 0)],
    )
    assert context.release_id == "release-1"
    assert context.authorized_manifest_ids == ("m1",)


def test_context_rejects_unauthorized_manifest(monkeypatch, tmp_path):
    binding = _binding(tmp_path)
    manifest = tmp_path / "m2.json"
    manifest.write_bytes(b"manifest-2")
    monkeypatch.setattr(
        "pact_artifact.coordination.execution_context.EpisodeManifest.from_path",
        lambda path: SimpleNamespace(episode_id="m2"),
    )
    with pytest.raises(ValueError, match="not found|authorized|authoritative"):
        create_verified_execution_context(
            binding,
            [manifest],
            [CellKey("m1", "independent_choice", 1.0, 0, 0)],
        )


def test_context_rejects_requested_cell_plan_mismatch(monkeypatch, tmp_path):
    binding = _binding(tmp_path)
    monkeypatch.setattr(
        "pact_artifact.coordination.execution_context.EpisodeManifest.from_path",
        lambda path: SimpleNamespace(episode_id="m1"),
    )
    with pytest.raises(ValueError, match="cells"):
        create_verified_execution_context(
            binding,
            [tmp_path / "m1.json"],
            [CellKey("m1", "independent_choice", 0.25, 0, 0)],
        )


def test_active_release_load_to_verified_context_integration(
    monkeypatch, tmp_path: Path
):
    """The active v5 boundary resolves a real synthetic release and lock."""

    protocol_source = Path("artifact/configs/runtime_protocol_v5.yaml").resolve()
    protocol_path = tmp_path / "runtime_protocol_v5.yaml"
    protocol_path.write_bytes(protocol_source.read_bytes())
    protocol = load_runtime_protocol(protocol_path)

    manifest = build_manifest(
        episode_id="m1",
        repository="example/repo",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-1",
                granularity="file",
                repo_resources=("pkg/mod.py",),
                required_tests=("tests/test_mod.py::case",),
            ),
        ),
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=1, validation_workers=1),
        ),
            interaction=AbstractInteraction(edges={}, collision={}, default_collision=1.0),
            interaction_provenance="synthetic-test",
            seed=17,
            parameters_file_checksum=load_parameters().file_checksum,
            notes={"evidence_class": "pilot"},
    )
    manifest_path = tmp_path / "manifests" / "m1.json"
    manifest.to_path(manifest_path)
    index_path = tmp_path / "manifest_index.jsonl"
    index_path.write_text(
        json.dumps(
            {
                "manifest_id": "m1",
                "path": "manifests/m1.json",
                "sha256": manifest.checksum(),
                "partition": "pilot",
                "evidence_class": "pilot",
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    index_checksum = hashlib.sha256(index_path.read_bytes()).hexdigest()
    source_metadata = {
        "schema": "pact.active-v5-source/v1",
        "manifest_index_schema": "pact.active-v5-manifest-index/v1",
        "protocol_version": protocol.protocol_version,
        "protocol_checksum": protocol.checksum,
        "partition": "pilot",
        "evidence_class": "pilot",
        "lifecycle": "development_rehearsal",
        "eligibility": "active_v5",
    }
    key = CellKey("m1", "independent_choice", protocol.primary_gamma, 0, 0)
    lock = build_cell_plan_lock_v2(
        release_id="v5-synthetic-integration",
        release_namespace="pact-v5/synthetic-integration",
        protocol_identity={
            "path": "runtime_protocol_v5.yaml",
            "version": protocol.protocol_version,
            "sha256": protocol.checksum,
        },
        manifest_index_identity={
            "path": "manifest_index.jsonl",
            "sha256": index_checksum,
        },
        partition="pilot",
        evidence_class="pilot",
        cell_plan_id="primary-synthetic-integration",
        cell_plan_family="primary_gamma",
        cell_keys=(key,),
        cell_plan_provenance={
            "bundle_checksum": "1" * 64,
            "manifest_list_checksum": "2" * 64,
                "parameters_checksum": load_parameters().checksum,
                "parameters_file_checksum": load_parameters().file_checksum,
            "method_registry_checksum": "5" * 64,
            "execution_revision": "synthetic-revision",
            "repo_tree_sha256": "6" * 64,
            "bundle_generation_revision": "synthetic-bundle",
                "analysis_revision": "synthetic-analysis",
                "trace_schema_version": "2.0.0",
                "package_lock_checksum": "7" * 64,
                "package_set_checksum": "8" * 64,
                "python_implementation": "cpython",
                "python_version": "3.14.0",
                "solver_identity_checksum": "9" * 64,
            },
            source_metadata=source_metadata,
            runtime_image_identity={
                "status": "recorded_build_identity",
                "identity": "synthetic-image",
            },
    )
    lock_path = tmp_path / "cell_plan_lock.json"
    lock_path.write_bytes(contract_json_bytes(lock))
    release = build_release_descriptor(
        release_id="v5-synthetic-integration",
        release_namespace="pact-v5/synthetic-integration",
        lifecycle="development_rehearsal",
        protocol_identity={
            "path": "runtime_protocol_v5.yaml",
            "version": protocol.protocol_version,
            "sha256": protocol.checksum,
        },
        manifest_index_identity={
            "path": "manifest_index.jsonl",
            "sha256": index_checksum,
        },
        partition="pilot",
        evidence_class="pilot",
        cell_plan_lock_reference={
            "path": "cell_plan_lock.json",
            "schema": CELL_PLAN_LOCK_V2_SCHEMA,
            "sha256": lock["lock_checksum"],
        },
        cell_plan_id="primary-synthetic-integration",
        cell_plan_family="primary_gamma",
        cell_plan_checksum=lock["cell_plan"]["cell_plan_checksum"],
        result_schema_version="pact.result/v5",
        protocol_source=protocol_path,
        source_metadata=source_metadata,
        deterministic_controls=derive_protocol_controls(protocol),
        runtime_image_identity={
            "status": "recorded_build_identity",
            "identity": "synthetic-image",
        },
    )
    release_path = tmp_path / "release.json"
    release_path.write_bytes(contract_json_bytes(release))

    binding = ActiveReleaseBinding.load(release_path, repo_root=tmp_path)
    context = create_verified_execution_context(
        binding, [manifest_path], [key]
    )
    assert context.release_id == "v5-synthetic-integration"
    assert context.lock_checksum == lock["lock_checksum"]
    assert context.authorized_manifest_ids == ("m1",)
    worker_context = pickle.loads(pickle.dumps(context))
    snapshot = revalidate_execution_plan(worker_context)
    assert snapshot.context.plan_checksum == context.plan_checksum
    with pytest.raises(ValueError, match="protocol (checksum )?mismatch"):
        verify_execution_boundary(
            worker_context,
            expected_cell=CellKey(
                "m1", "independent_choice", protocol.primary_gamma, 0, 0
            ),
            expected_manifest=snapshot.manifests[0],
            runtime_spec=SimpleNamespace(
                protocol_version=protocol.protocol_version,
                protocol_checksum="0" * 64,
                method_id="independent_choice",
                gamma=protocol.primary_gamma,
                seed_slot=0,
                repetition_index=0,
            ),
        )

    spec = RuntimeRunSpec.from_protocol(
        protocol,
        episode_id=manifest.episode_id,
        task_ids=tuple(manifest.demands()),
        method_id="independent_choice",
        gamma=protocol.primary_gamma,
        seed_slot=0,
        repetition_index=0,
    )
    episode = adapt(manifest, load_parameters(), runtime_spec=spec)
    forged = dataclasses.replace(context, release_id="forged-release")

    class Method:
        name = "independent_choice"

        def __init__(self):
            self.called = False

        def run(self, instance, budget):
            self.called = True
            raise AssertionError("scientific execution must not begin")

    method = Method()
    runner = AllocationRunner(
        episode,
        run_id="forged-context",
        runtime_spec=spec,
        execution_context=forged,
    )
    with pytest.raises(ValueError, match="self-consistent|authoritative|release"):
        runner.run(method, tmp_path / "forged-events.jsonl")
    assert method.called is False

    schema, environment = canonical_worker_runner_identity(snapshot)
    monkeypatch.setattr(
        "pact_artifact.coordination.runner.verify_execution_boundary",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("verified runner fell back to full revalidation")
        ),
    )
    monkeypatch.setattr(
        "pact_artifact.coordination.runner.assert_runtime_python_identity",
        lambda identity: None,
    )
    verified_runner = AllocationRunner(
        episode,
        run_id="verified-snapshot",
        runtime_spec=spec,
        trace_schema_version=schema,
        environment_identity=environment,
        execution_snapshot=snapshot,
    )
    outcome = verified_runner.run(
        IndependentChoice(), tmp_path / "verified-events.jsonl"
    )
    assert outcome.trace_path.exists()
    from pact_artifact.coordination.trace import read_trace

    first_event = next(iter(read_trace(outcome.trace_path)))
    worker_identity = canonical_worker_lock_identity(snapshot)
    assert first_event.release_id == worker_identity["release_id"]
    assert first_event.release_checksum == worker_identity["release_checksum"]
    assert first_event.lock_checksum == worker_identity["lock_checksum"]
    assert first_event.lock_version == worker_identity["lock_version"]

    extension = ExtensionExecutionIdentity(
        revision="a" * 40,
        tree_sha256="b" * 64,
        image_id="sha256:" + "c" * 64,
        package_lock_sha256="d" * 64,
        package_set_sha256="e" * 64,
    )
    monkeypatch.setenv("PACT_BUILD_REVISION", extension.revision)
    monkeypatch.setenv("PACT_BUILD_TREE_SHA256", extension.tree_sha256)
    monkeypatch.setenv("PACT_EXECUTION_IMAGE", extension.image_id)
    extension_runner = AllocationRunner(
        episode,
        run_id="extension-snapshot",
        runtime_spec=spec,
        allow_confirmatory=True,
        trace_schema_version=schema,
        environment_identity=environment,
        execution_snapshot=snapshot,
        extension_identity=extension,
    )
    extension_trace = extension_runner.run(
        IndependentChoice(), tmp_path / "extension-events.jsonl"
    ).trace_path
    extension_event = next(iter(read_trace(extension_trace)))
    assert extension_event.execution_revision == extension.revision
    assert extension_event.repo_tree_checksum == extension.tree_sha256
    assert extension_event.execution_image == extension.image_id
    assert extension_event.package_lock_checksum == extension.package_lock_sha256
    assert extension_event.package_set_checksum == extension.package_set_sha256
    assert extension_event.release_checksum == first_event.release_checksum
    assert extension_event.lock_checksum == first_event.lock_checksum

    original_parameters = load_parameters()
    bad_delay_classes = dict(original_parameters.delay_classes)
    changed_class = next(iter(sorted(bad_delay_classes)))
    bad_delay_classes[changed_class] = dataclasses.replace(
        bad_delay_classes[changed_class],
        alpha=bad_delay_classes[changed_class].alpha + 1.0,
    )
    bad_parameters = dataclasses.replace(
        original_parameters, delay_classes=bad_delay_classes
    )
    bad_extension_episode = extension_episode(
        manifest,
        bad_parameters,
        protocol,
        method_id="alns",
        seed_slot=0,
        repetition_index=0,
        solver_config={"method_config_hash": "f" * 64},
    )

    class ExtensionMethod:
        name = "alns"

        def __init__(self):
            self.called = False

        def run(self, instance, budget):
            self.called = True
            raise AssertionError("extension execution must not begin")

    bad_method = ExtensionMethod()
    bad_parameter_runner = AllocationRunner(
        bad_extension_episode,
        run_id="extension-bad-parameters",
        runtime_spec=bad_extension_episode.runtime_spec,
        allow_confirmatory=True,
        trace_schema_version=schema,
        environment_identity=environment,
        execution_snapshot=snapshot,
        extension_identity=extension,
    )
    with pytest.raises(ValueError, match="extension effective parameter checksum mismatch"):
        bad_parameter_runner.run(
            bad_method, tmp_path / "extension-bad-parameters.jsonl"
        )
    assert bad_method.called is False

    monkeypatch.setenv("PACT_EXECUTION_IMAGE", "sha256:" + "f" * 64)
    with pytest.raises(ValueError, match="image_id does not match"):
        AllocationRunner(
            episode,
            run_id="bad-extension-image",
            runtime_spec=spec,
            allow_confirmatory=True,
            trace_schema_version=schema,
            environment_identity=environment,
            execution_snapshot=snapshot,
            extension_identity=extension,
        )


def test_real_sensitivity_snapshot_binds_each_gamma_parameters_checksum(tmp_path: Path):
    protocol_path = tmp_path / "runtime_protocol_v5.yaml"
    protocol_source = Path("artifact/configs/runtime_protocol_v5.yaml").resolve()
    protocol_path.write_bytes(protocol_source.read_bytes())
    protocol = load_runtime_protocol(protocol_path)
    parameters_path = Path("artifact/configs/parameters.yaml").resolve()
    parameters_by_gamma = {
        gamma: load_parameters(parameters_path, gamma=gamma)
        for gamma in protocol.gamma_sweep
    }

    manifest = build_manifest(
        episode_id="sensitivity-m1",
        repository="example/repo",
        revision="0" * 40,
        demands=(
            TaskDemand(
                task_id="task-1",
                granularity="file",
                repo_resources=("pkg/mod.py",),
                required_tests=("tests/test_mod.py::case",),
            ),
        ),
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=1, validation_workers=1),
        ),
        interaction=AbstractInteraction(edges={}, collision={}, default_collision=1.0),
        interaction_provenance="synthetic-test",
        seed=17,
        parameters_file_checksum=parameters_by_gamma[protocol.primary_gamma].file_checksum,
        notes={"evidence_class": "pilot", "nested": {"kept": True}},
    )
    manifest_path = tmp_path / "manifests" / "sensitivity-m1.json"
    manifest.to_path(manifest_path)
    index_path = tmp_path / "manifest_index.jsonl"
    index_path.write_text(
        json.dumps(
            {
                "manifest_id": manifest.episode_id,
                "path": "manifests/sensitivity-m1.json",
                "sha256": manifest.checksum(),
                "partition": "pilot",
                "evidence_class": "pilot",
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    index_checksum = hashlib.sha256(index_path.read_bytes()).hexdigest()
    source_metadata = {
        "schema": "pact.active-v5-source/v1",
        "manifest_index_schema": "pact.active-v5-manifest-index/v1",
        "protocol_version": protocol.protocol_version,
        "protocol_checksum": protocol.checksum,
        "partition": "pilot",
        "evidence_class": "pilot",
        "lifecycle": "development_rehearsal",
        "eligibility": "active_v5",
    }
    keys = tuple(
        CellKey(manifest.episode_id, "independent_choice", gamma, 0, 0)
        for gamma in protocol.gamma_sweep
    )
    lock = build_cell_plan_lock_v2(
        release_id="v5-sensitivity-integration",
        release_namespace="pact-v5/sensitivity-integration",
        protocol_identity={
            "path": protocol_path.name,
            "version": protocol.protocol_version,
            "sha256": protocol.checksum,
        },
        manifest_index_identity={"path": index_path.name, "sha256": index_checksum},
        partition="pilot",
        evidence_class="pilot",
        cell_plan_id="sensitivity-plan",
        cell_plan_family="preregistered_sensitivity",
        cell_keys=keys,
        cell_plan_provenance={
            "bundle_checksum": "1" * 64,
            "manifest_list_checksum": "2" * 64,
            "parameters_checksum": parameters_by_gamma[protocol.primary_gamma].checksum,
            "parameters_file_checksum": parameters_by_gamma[protocol.primary_gamma].file_checksum,
            "method_registry_checksum": "5" * 64,
            "execution_revision": "synthetic-revision",
            "repo_tree_sha256": "6" * 64,
            "bundle_generation_revision": "synthetic-bundle",
            "analysis_revision": "synthetic-analysis",
            "trace_schema_version": "2.0.0",
            "package_lock_checksum": "7" * 64,
            "package_set_checksum": "8" * 64,
            "python_implementation": "cpython",
            "python_version": "3.14.0",
            "solver_identity_checksum": "9" * 64,
        },
        source_metadata=source_metadata,
        runtime_image_identity={
            "status": "recorded_build_identity",
            "identity": "synthetic-image",
        },
    )
    lock["cell_plan"]["parameters_checksums"] = {
        f"{gamma:g}": parameters_by_gamma[gamma].checksum
        for gamma in protocol.gamma_sweep
    }
    lock["lock_checksum"] = canonical_json_sha256(
        canonical_lock_checksum_payload(lock)
    )
    lock = validate_cell_plan_lock_v2(lock)
    lock_path = tmp_path / "cell_plan_lock.json"
    lock_path.write_bytes(contract_json_bytes(lock))
    release = build_release_descriptor(
        release_id="v5-sensitivity-integration",
        release_namespace="pact-v5/sensitivity-integration",
        lifecycle="development_rehearsal",
        protocol_identity={
            "path": protocol_path.name,
            "version": protocol.protocol_version,
            "sha256": protocol.checksum,
        },
        manifest_index_identity={"path": index_path.name, "sha256": index_checksum},
        partition="pilot",
        evidence_class="pilot",
        cell_plan_lock_reference={
            "path": lock_path.name,
            "schema": CELL_PLAN_LOCK_V2_SCHEMA,
            "sha256": lock["lock_checksum"],
        },
        cell_plan_id="sensitivity-plan",
        cell_plan_family="preregistered_sensitivity",
        cell_plan_checksum=lock["cell_plan"]["cell_plan_checksum"],
        result_schema_version="pact.result/v5",
        protocol_source=protocol_path,
        source_metadata=source_metadata,
        deterministic_controls=derive_protocol_controls(protocol),
        runtime_image_identity={
            "status": "recorded_build_identity",
            "identity": "synthetic-image",
        },
    )
    release_path = tmp_path / "release.json"
    release_path.write_bytes(contract_json_bytes(release))

    binding = ActiveReleaseBinding.load(release_path, repo_root=tmp_path)
    context = create_verified_execution_context(
        binding,
        [manifest_path],
        keys,
        parameters_path=parameters_path,
    )
    snapshot = revalidate_execution_plan(context)

    binding.release.payload["release_id"] = "substituted-release"
    binding.lock.payload["cell_plan"]["cell_plan_id"] = "substituted-plan"
    assert snapshot.binding.release.payload["release_id"] != "substituted-release"
    assert snapshot.binding.lock.payload["cell_plan"]["cell_plan_id"] != "substituted-plan"

    for key in keys:
        expected = parameters_by_gamma[key.gamma]
        assert snapshot.parameter_authorizations[key.gamma].effective_checksum == expected.checksum
        verify_execution_cell(
            snapshot,
            expected_cell=key,
            expected_manifest=manifest,
            parameters=expected,
        )
        altered_classes = dict(expected.delay_classes)
        class_name = next(iter(altered_classes))
        altered_classes[class_name] = dataclasses.replace(
            altered_classes[class_name],
            alpha=altered_classes[class_name].alpha + 1.0,
        )
        altered = dataclasses.replace(expected, delay_classes=altered_classes)
        with pytest.raises(ValueError, match="effective parameter checksum"):
            verify_execution_cell(
                snapshot,
                expected_cell=key,
                expected_manifest=manifest,
                parameters=altered,
            )
        altered_file = dataclasses.replace(expected, file_checksum="0" * 64)
        with pytest.raises(ValueError, match="parameter file checksum"):
            verify_execution_cell(
                snapshot,
                expected_cell=key,
                expected_manifest=manifest,
                parameters=altered_file,
            )

    manifest.notes["nested"]["kept"] = False
    with pytest.raises(ValueError, match="manifest checksum"):
        verify_execution_cell(
            snapshot,
            expected_cell=keys[0],
            expected_manifest=manifest,
            parameters=parameters_by_gamma[keys[0].gamma],
        )

    missing_lock = dict(lock)
    missing_plan = dict(lock["cell_plan"])
    missing_checksums = dict(missing_plan["parameters_checksums"])
    del missing_checksums["4"]
    missing_plan["parameters_checksums"] = missing_checksums
    missing_lock["cell_plan"] = missing_plan
    missing_binding = SimpleNamespace(
        lock=SimpleNamespace(payload=missing_lock),
        release=binding.release,
        protocol=binding.protocol,
    )
    with pytest.raises(ValueError, match="cover exactly"):
        ExecutionPlanSnapshot(
            binding=missing_binding,
            context=context,
            manifests=(manifest,),
            cells=keys,
        )
