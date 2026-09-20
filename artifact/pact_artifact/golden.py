"""Build the tiny non-confirmatory active-v5 golden release.

The release is generated from repository inputs, never from a pilot dataset.  It
is intentionally one manifest and one registered cell so it can be rerun in a
clean image without becoming an experiment.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from .coordination.parameters import load_parameters
from .coordination.protocol import (
    iter_protocol_cells,
    load_runtime_protocol,
    method_registry_checksum,
)
from .coordination.provenance import CellKey, canonical_json_sha256
from .coordination.release_contract import (
    build_cell_plan_lock_v2,
    build_release_descriptor,
    contract_json_bytes,
)
from .coordination.workload import (
    AbstractInteraction,
    CandidateGeneration,
    EpisodeManifest,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from .runtime_environment import runtime_python_identity


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _source_checksum(paths: tuple[Path, ...]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _source_metadata(protocol) -> dict[str, Any]:
    return {
        "schema": "pact.active-v5-source/v1",
        "manifest_index_schema": "pact.active-v5-manifest-index/v1",
        "protocol_version": protocol.protocol_version,
        "protocol_checksum": protocol.checksum,
        "partition": "pilot",
        "evidence_class": "pilot",
        "lifecycle": "development_rehearsal",
        "eligibility": "active_v5",
        "freeze_status": "REHEARSAL",
    }


def create_golden_release(
    output_root: str | Path,
    *,
    repo_root: str | Path | None = None,
) -> dict[str, str]:
    """Write the golden release and return its frozen identities."""

    package_root = Path(__file__).resolve().parents[2]
    repository = Path(repo_root or package_root).resolve()
    root = Path(output_root).resolve()
    try:
        relative_root = root.relative_to(repository).as_posix()
    except ValueError as error:
        raise ValueError("golden release output must be inside the repository root") from error
    manifest_index_reference = f"{relative_root}/manifest_index.jsonl"
    lock_reference_path = f"{relative_root}/cell_plan_lock.json"
    protocol_path = repository / "artifact" / "configs" / "runtime_protocol_v5.yaml"
    parameters_path = repository / "artifact" / "configs" / "parameters.yaml"
    protocol = load_runtime_protocol(protocol_path)
    parameters = load_parameters(parameters_path)
    lock_file_checksum = _sha256_bytes((repository / "uv.lock").read_bytes())
    source_checksum = _source_checksum(
        (protocol_path, parameters_path, repository / "pyproject.toml", repository / "uv.lock")
    )
    package_set_checksum = canonical_json_sha256(
        {"project": "pact-multiagent", "lock_checksum": lock_file_checksum}
    )

    manifest: EpisodeManifest = build_manifest(
        episode_id="golden-active-v5-0001",
        repository="synthetic/golden",
        revision="0" * 40,
        demands=(
            TaskDemand("task-0", "file", ("pkg/a.py",), ("tests/test_a.py::case",)),
            TaskDemand("task-1", "file", ("pkg/b.py",), ("tests/test_b.py::case",)),
        ),
        generation=CandidateGeneration(
            generator="uniform_workspace_worker_product",
            generator_version=1,
            topology=ReplicaTopology(workspace_replicas=2, validation_workers=2),
        ),
        interaction=AbstractInteraction(edges={}, collision={}, default_collision=0.0),
        interaction_provenance="synthetic-golden-v1",
        seed=7,
        parameters_file_checksum=parameters.file_checksum,
        notes={"evidence_class": "pilot", "golden": True, "confirmatory": False},
    )
    manifest_path = root / "manifests" / "golden-active-v5-0001.json"
    manifest.to_path(manifest_path)
    manifest_bytes = manifest_path.read_bytes()
    manifest_raw_checksum = _sha256_bytes(manifest_bytes)

    index_path = root / "manifest_index.jsonl"
    index_record = {
        "manifest_id": manifest.episode_id,
        "path": "manifests/golden-active-v5-0001.json",
        "sha256": manifest_raw_checksum,
        "partition": "pilot",
        "evidence_class": "pilot",
    }
    index_bytes = (json.dumps(index_record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_bytes(index_bytes)
    index_checksum = _sha256_bytes(index_bytes)

    registered_cell = next(
        cell for cell in iter_protocol_cells(protocol, manifest.episode_id)
        if cell.method_id == "independent_choice" and cell.gamma == protocol.primary_gamma
    )
    registered = CellKey(
        manifest_id=registered_cell.episode_id,
        method_id=registered_cell.method_id,
        gamma=registered_cell.gamma,
        seed_slot=registered_cell.seed_slot,
        repetition_index=registered_cell.repetition_index,
    )
    cell_plan_provenance = {
        "bundle_checksum": canonical_json_sha256({"manifest": manifest.checksum()}),
        "manifest_list_checksum": canonical_json_sha256([manifest.episode_id]),
        "parameters_checksum": parameters.checksum,
        "parameters_file_checksum": parameters.file_checksum,
        "method_registry_checksum": method_registry_checksum(protocol),
        "execution_revision": "golden-active-v5",
        "repo_tree_sha256": source_checksum,
        "bundle_generation_revision": "golden-active-v5",
        "analysis_revision": "golden-readiness-v1",
        "trace_schema_version": "2.0.0",
        "package_lock_checksum": lock_file_checksum,
        "package_set_checksum": package_set_checksum,
        "python_implementation": runtime_python_identity()["implementation"],
        "python_version": runtime_python_identity()["version"],
        "solver_identity_checksum": protocol.checksum,
    }
    lock = build_cell_plan_lock_v2(
        release_id="golden-active-v5",
        release_namespace="golden-active-v5",
        protocol_identity={
            "path": "artifact/configs/runtime_protocol_v5.yaml",
            "version": protocol.protocol_version,
            "sha256": protocol.checksum,
        },
        manifest_index_identity={"path": manifest_index_reference, "sha256": index_checksum},
        partition="pilot",
        evidence_class="pilot",
        cell_plan_id="golden-primary-v5",
        cell_plan_family="primary_gamma",
        cell_keys=(registered,),
        cell_plan_provenance=cell_plan_provenance,
        source_metadata=_source_metadata(protocol),
        runtime_image_identity={"status": "recorded_build_identity", "identity": "golden-build"},
    )
    # The active runner retains this compact operational projection for its
    # journal/resume boundary. It is not a second scientific plan.
    lock["cell_plan"].update(
        {
            "gamma_values": [registered.gamma],
            "method_ids": [registered.method_id],
            "manifest_ids": [registered.manifest_id],
            "parameters_effective_checksum": parameters.checksum,
        }
    )
    lock.update(
        {
            "gamma_values": [registered.gamma],
            "method_ids": [registered.method_id],
            "manifest_ids": [registered.manifest_id],
            "cell_count": 1,
            "cell_keys": [
                {
                    "manifest_id": registered.manifest_id,
                    "method_id": registered.method_id,
                    "gamma": registered.gamma,
                    "seed_slot": registered.seed_slot,
                    "repetition_index": registered.repetition_index,
                }
            ],
            "execution_revision": "golden-active-v5",
            "repo_tree_checksum": source_checksum,
            "package_lock_checksum": lock_file_checksum,
            "package_set_checksum": package_set_checksum,
            "python_implementation": runtime_python_identity()["implementation"],
            "python_version": runtime_python_identity()["version"],
            "solver_identity_checksum": protocol.checksum,
            "trace_schema_version": "2.0.0",
            "method_registry_checksum": method_registry_checksum(protocol),
            "analysis_revision": "golden-readiness-v1",
            "bundle_generation_revision": "golden-active-v5",
            "manifest_list_checksum": cell_plan_provenance["manifest_list_checksum"],
            "bundle_checksum": cell_plan_provenance["bundle_checksum"],
            "parameters_checksum": parameters.checksum,
            "parameters_file_checksum": parameters.file_checksum,
            "release_id": "golden-active-v5",
            "release_namespace": "golden-active-v5",
            "manifest_index_path": manifest_index_reference,
            "manifest_index_sha256": index_checksum,
            "partition": "pilot",
            "evidence_class": "pilot",
            "protocol_version": protocol.protocol_version,
            "protocol_checksum": protocol.checksum,
            "release_checksum": "",
            "cell_plan_id": "golden-primary-v5",
            "cell_plan_family": "primary_gamma",
            "cell_plan_checksum": lock["cell_plan"]["cell_plan_checksum"],
        }
    )
    lock["lock_checksum"] = canonical_json_sha256(
        {key: value for key, value in lock.items() if key != "lock_checksum"}
    )
    lock_path = root / "cell_plan_lock.json"
    lock_path.write_bytes(contract_json_bytes(lock))
    release = build_release_descriptor(
        release_id="golden-active-v5",
        release_namespace="golden-active-v5",
        lifecycle="development_rehearsal",
        protocol_identity={
            "path": "artifact/configs/runtime_protocol_v5.yaml",
            "version": protocol.protocol_version,
            "sha256": protocol.checksum,
        },
        manifest_index_identity={"path": manifest_index_reference, "sha256": index_checksum},
        partition="pilot",
        evidence_class="pilot",
        cell_plan_lock_reference={
            "path": lock_reference_path,
            "schema": lock["schema"],
            "sha256": lock["lock_checksum"],
        },
        cell_plan_id=lock["cell_plan"]["cell_plan_id"],
        cell_plan_family=lock["cell_plan"]["cell_plan_family"],
        cell_plan_checksum=lock["cell_plan"]["cell_plan_checksum"],
        result_schema_version="pact.result/v5",
        protocol_source=protocol_path,
        source_metadata=_source_metadata(protocol),
        deterministic_controls=None,
        runtime_image_identity={"status": "recorded_build_identity", "identity": "golden-build"},
    )
    lock["lock_checksum"] = canonical_json_sha256(
        {key: value for key, value in lock.items() if key != "lock_checksum"}
    )
    release_path = root / "release.json"
    release_path.write_bytes(contract_json_bytes(release))
    return {
        "release_path": release_path.as_posix(),
        "release_id": release["release_id"],
        "release_checksum": release["release_checksum"],
        "resource_contract": (repository / "artifact" / "configs" / "resource_contract_portable.json").as_posix(),
        "cell_plan_checksum": lock["cell_plan"]["cell_plan_checksum"],
    }


__all__ = ["create_golden_release"]
