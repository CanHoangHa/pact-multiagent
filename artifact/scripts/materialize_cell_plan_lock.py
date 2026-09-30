"""Materialize a deterministic runtime-confirmatory-v5 cell-plan lock.

This is the source of truth for release lock construction.  It deliberately
does not accept caller-supplied counts or checksums: all content claims are
derived from the selected shard, the manifest bytes, the checked-in protocol,
and the execution environment. Release operators should run it inside the
immutable execution image at the image-freeze commit (Phase 4).

The emitted document uses ``pact.cell-plan-lock/v2`` and is consumed by both
``check_setup.py`` and ``run_slice.py``. JSON is sorted and newline-terminated
so two invocations over the same bytes produce byte-identical locks.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import inspect
from importlib import metadata as package_metadata
import json
import os
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_ROOT = REPO_ROOT / "artifact"
if str(ARTIFACT_ROOT) not in sys.path:
    sys.path.insert(0, str(ARTIFACT_ROOT))

from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CELL_PLAN_FAMILIES,
    SCALAR_PARAMETER_FAMILIES,
    SENSITIVITY_FAMILY,
    family_path_token,
    family_semantics,
)
from pact_artifact.coordination.parameters import load_parameters  # noqa: E402
from pact_artifact.coordination.methods.ilp import (  # noqa: E402
    approved_solver_identity,
    measured_solver_identity,
    solver_identity_checksum,
    validate_solver_protocol,
)
from pact_artifact.coordination.methods import RUNNABLE_METHODS  # noqa: E402
from pact_artifact.game import PactEngine, PactRunConfig  # noqa: E402
from pact_artifact.coordination.protocol import (  # noqa: E402
    approved_solver_profile,
    iter_protocol_cells,
    load_runtime_protocol,
    method_registry_checksum,
    require_approved_runtime_protocol,
)
from pact_artifact.coordination.provenance import (  # noqa: E402
    CellKey,
    CellPlanLock,
    canonical_json_sha256,
    canonical_json_bytes,
    reject_duplicate_cell_keys,
)
from pact_artifact.coordination.release_contract import (  # noqa: E402
    CELL_PLAN_LOCK_V2_SCHEMA,
    build_cell_plan_lock_v2,
    canonical_lock_checksum_payload,
    canonical_cell_key_payloads,
    contract_json_bytes,
    normalize_contract_path,
)
from pact_artifact.coordination.release_index import (  # noqa: E402
    load_active_manifest_index,
    validate_active_v5_source_metadata,
    validate_selected_manifest_records,
)
from pact_artifact.coordination.source_identity import (  # noqa: E402
    execution_revision,
    tracked_tree_sha256,
)
from pact_artifact.coordination.trace.schema import TRACE_SCHEMA_VERSION  # noqa: E402


SCHEMA = CELL_PLAN_LOCK_V2_SCHEMA
LOCK_VERSION = 2
FAMILIES = CELL_PLAN_FAMILIES
PACT_IMPLEMENTATION_METHODS = (
    "pact",
    "pact_no_prices",
    "pact_congestion_only",
    "pact_conflict_only",
    "pact_log_linear",
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    source = Path(path)
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def method_implementation_inventory(repo_root: str | Path) -> dict[str, Any]:
    """Hash executable PACT/ablation source bytes and bind each factory identity."""

    root = Path(repo_root).resolve()
    engine_sources = (PactEngine, PactRunConfig)
    records: list[dict[str, Any]] = []
    for method_id in PACT_IMPLEMENTATION_METHODS:
        factory = RUNNABLE_METHODS[method_id]
        source_paths: dict[str, Path] = {}
        for source_type in (factory, *engine_sources):
            raw_path = inspect.getsourcefile(source_type)
            if raw_path is None:
                raise ValueError(
                    f"cannot locate implementation source for {source_type!r}"
                )
            source = Path(raw_path).resolve()
            try:
                relative = source.relative_to(root).as_posix()
            except ValueError as error:
                raise ValueError(
                    f"implementation source escapes repository: {source}"
                ) from error
            source_paths[relative] = source
        sources = [
            {"path": relative, "sha256": sha256_file(source)}
            for relative, source in sorted(source_paths.items())
        ]
        descriptor = {
            "method_id": method_id,
            "factory": f"{factory.__module__}.{factory.__qualname__}",
            "sources": sources,
        }
        records.append(
            {
                **descriptor,
                "implementation_sha256": canonical_json_sha256(descriptor),
            }
        )
    return {
        "schema": "pact.method-implementation-inventory/v1",
        "methods": records,
        "inventory_sha256": canonical_json_sha256(records),
    }


def _posix_path(value: str | Path) -> str:
    return str(Path(value).expanduser().resolve(strict=False)).replace("\\", "/")


def _nonempty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _digest(value: Any, field: str) -> str:
    value = _nonempty(value, field).lower()
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _image_digest(value: Any) -> str:
    value = _nonempty(value, "image_digest")
    if not value.startswith("sha256:") or len(value) != len("sha256:") + 64:
        raise ValueError("image_digest must be an immutable sha256:<64-hex> digest")
    _digest(value[len("sha256:"):], "image_digest")
    return value


def _runtime_image_identity(
    image_digest: str | None,
    supplied: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Normalize image lifecycle identity without inventing a digest."""

    if supplied is not None:
        value = dict(supplied)
        status = _nonempty(value.get("status"), "runtime_image_identity.status")
        if status == "not_available":
            if "identity" in value:
                raise ValueError("not_available image identity must not carry identity")
            return {"status": status}
        if status == "recorded_build_identity":
            return {
                "status": status,
                "identity": _nonempty(
                    value.get("identity"), "runtime_image_identity.identity"
                ),
            }
        if status == "immutable_digest":
            return {
                "status": status,
                "identity": _image_digest(value.get("identity")),
            }
        raise ValueError("runtime_image_identity.status is unknown")
    if image_digest:
        return {"status": "immutable_digest", "identity": _image_digest(image_digest)}
    return {"status": "not_available"}


def _contract_reference_path(
    value: str | Path,
    *,
    root: Path,
    field: str,
) -> str:
    path = Path(value)
    if path.is_absolute():
        try:
            value = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError as error:
            raise ValueError(f"{field} must be inside {root}") from error
    return normalize_contract_path(value, field)


def installed_package_set_checksum() -> str:
    packages = sorted(
        {
            (
                str(distribution.metadata.get("Name", "")).lower(),
                str(distribution.version),
            )
            for distribution in package_metadata.distributions()
            if distribution.metadata.get("Name")
        }
    )
    return canonical_json_sha256(
        [{"name": name, "version": version} for name, version in packages]
    )


def _environment_identity(
    *,
    protocol: Any,
    parameters: Any,
    image_digest: str,
    repo_root: Path,
    package_lock: Path,
    solver_checksum: str,
) -> dict[str, str]:
    return {
        "execution_revision": execution_revision(repo_root),
        "repo_tree_checksum": tracked_tree_sha256(repo_root),
        "execution_image": image_digest,
        "package_lock_checksum": sha256_file(package_lock),
        "package_set_checksum": installed_package_set_checksum(),
        "python_implementation": str(sys.implementation.name),
        "python_version": sys.version.split()[0],
        "solver_identity_checksum": solver_checksum,
        # Keep these values in the environment section as an explicit audit
        # binding; protocol/parameters are also repeated in cell_plan below.
        "protocol_checksum": protocol.checksum,
        "parameters_file_checksum": parameters.file_checksum,
    }


def _manifest_id(raw: bytes, path: str) -> str:
    try:
        payload = gzip.decompress(raw) if path.endswith(".gz") else raw
        decoded = json.loads(payload.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"manifest {path!r} is not valid JSON/JSON.GZ") from error
    if not isinstance(decoded, dict):
        raise ValueError(f"manifest {path!r} must contain a JSON object")
    return _nonempty(decoded.get("episode_id"), f"manifest {path} episode_id")


def _read_shard_lines(shard_path: str | Path) -> list[str]:
    path = Path(shard_path)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read shard list {path}") from error
    values = [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]
    if not values:
        raise ValueError("shard list must contain at least one manifest path")
    return values


def _relative_to_root(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise ValueError(f"manifest {path} is outside bundle root {root}") from error


def _zip_member_for(relative: str, names: Sequence[str]) -> str:
    normalized = relative.replace("\\", "/").lstrip("./")
    parts = normalized.split("/")
    for offset in range(len(parts)):
        suffix = "/".join(parts[offset:])
        candidates = [
            name
            for name in names
            if name.rstrip("/") == suffix or name.rstrip("/").endswith("/" + suffix)
        ]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise ValueError(
                f"manifest {relative!r} resolves ambiguously inside the archive"
            )
    raise ValueError(f"manifest {relative!r} is missing from the archive")


def collect_manifest_records(
    *,
    shard_path: str | Path,
    bundle_root: str | Path,
    archive_path: str | Path,
) -> list[dict[str, str]]:
    """Read selected manifest bytes without extracting or mutating the bundle."""

    root = Path(bundle_root).resolve()
    archive = Path(archive_path).resolve()
    values = _read_shard_lines(shard_path)
    records: list[dict[str, str]] = []
    with ZipFile(archive) as zip_file:
        names = tuple(zip_file.namelist())
        for value in values:
            candidate = Path(value)
            if candidate.is_absolute():
                resolved = candidate.resolve()
                relative = _relative_to_root(resolved, root)
            else:
                resolved = (Path(shard_path).resolve().parent / candidate).resolve()
                try:
                    relative = _relative_to_root(resolved, root)
                except ValueError:
                    # Some historical shard lists are relative to the bundle
                    # root rather than to the list's directory.
                    resolved = (root / candidate).resolve()
                    relative = _relative_to_root(resolved, root)
            member = _zip_member_for(relative, names)
            archived = zip_file.read(member)
            if resolved.is_file():
                raw = resolved.read_bytes()
                if raw != archived:
                    raise ValueError(
                        f"manifest {relative!r} differs between extracted bundle and archive"
                    )
            else:
                raw = archived
            manifest_id = _manifest_id(raw, relative)
            records.append(
                {
                    "path": relative,
                    "sha256": sha256_bytes(raw),
                    "manifest_id": manifest_id,
                }
            )
    paths = [record["path"] for record in records]
    ids = [record["manifest_id"] for record in records]
    if len(paths) != len(set(paths)):
        raise ValueError("duplicate manifest path in shard")
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate manifest episode_id in shard")
    return sorted(records, key=lambda item: item["path"])


def _normalize_shard(value: str | Path) -> str:
    name = Path(value).stem.lower()
    if name.startswith("shard-"):
        name = name[6:]
    if not name.isdigit():
        raise ValueError("shard must identify a numeric shard (for example shard-02)")
    return f"shard-{int(name):02d}"


def _require_binding_token(value: str, token: str, field: str) -> None:
    if token.lower() not in value.lower():
        raise ValueError(f"{field} must contain binding token {token!r}")


def _solver_identity(
    protocol: Any,
    measured: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], str]:
    backend = str(protocol.ilp["backend"])
    identity = dict(measured) if measured is not None else dict(measured_solver_identity(backend))
    validate_solver_protocol(protocol, identity)
    return identity, solver_identity_checksum(identity)


def build_lock(
    *,
    shard_path: str | Path,
    bundle_root: str | Path,
    archive_path: str | Path,
    protocol_path: str | Path,
    parameters_path: str | Path,
    cell_plan_family: str,
    cell_plan_id: str,
    release_id: str,
    release_namespace: str,
    manifest_index_path: str | Path,
    partition: str,
    run_id: str,
    machine: str,
    shard: str | None = None,
    output_path: str | Path,
    journal_path: str | Path,
    image_digest: str,
    bundle_generation_revision: str,
    analysis_revision: str,
    package_lock_path: str | Path | None = None,
    solver_identity: Mapping[str, Any] | None = None,
    repo_root: str | Path = REPO_ROOT,
    evidence_class: str = "confirmatory",
    source_metadata: Mapping[str, Any] | None = None,
    trace_schema_version: str = TRACE_SCHEMA_VERSION,
    manifest_index_reference: str | None = None,
    runtime_image_identity: Mapping[str, Any] | None = None,
    selection_identity: Mapping[str, Any] | None = None,
    additional_provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one lock payload, deriving every content checksum from inputs."""

    if cell_plan_family not in FAMILIES:
        raise ValueError(f"cell_plan_family must be one of {FAMILIES}")
    cell_plan_id = _nonempty(cell_plan_id, "cell_plan_id")
    release_id = _nonempty(release_id, "release_id")
    release_namespace = _nonempty(release_namespace, "release_namespace")
    partition = _nonempty(partition, "partition")
    manifest_index_path = Path(manifest_index_path).resolve()
    if not manifest_index_path.is_file():
        raise ValueError(f"manifest index does not exist: {manifest_index_path}")
    run_id = _nonempty(run_id, "run_id")
    machine = _nonempty(machine, "machine").lower()
    normalized_shard = _normalize_shard(shard or shard_path)
    _require_binding_token(run_id, machine, "run_id")
    _require_binding_token(run_id, normalized_shard, "run_id")
    if evidence_class not in {"pilot", "confirmatory"}:
        raise ValueError("evidence_class must be pilot or confirmatory")
    if trace_schema_version != TRACE_SCHEMA_VERSION:
        raise ValueError(f"v5 locks require trace schema {TRACE_SCHEMA_VERSION}")
    output = _posix_path(output_path)
    journal = _posix_path(journal_path)
    if output == journal:
        raise ValueError("output and journal paths must be distinct")
    family_token = family_path_token(cell_plan_family)
    _require_binding_token(output, family_token, "output_path")
    _require_binding_token(journal, family_token, "journal_path")
    _require_binding_token(output, run_id, "output_path")
    _require_binding_token(journal, run_id, "journal_path")
    runtime_image = _runtime_image_identity(image_digest, runtime_image_identity)
    image_digest = runtime_image.get("identity", "NOT_YET_AVAILABLE")
    bundle_generation_revision = _nonempty(
        bundle_generation_revision, "bundle_generation_revision"
    )
    analysis_revision = _nonempty(analysis_revision, "analysis_revision")

    repo = Path(repo_root).resolve()
    protocol_reference = _contract_reference_path(
        protocol_path, root=repo, field="protocol.path"
    )
    index_reference = normalize_contract_path(
        manifest_index_reference
        if manifest_index_reference is not None
        else _relative_to_root(manifest_index_path, Path(bundle_root)),
        "manifest_index.path",
    )
    active_index = load_active_manifest_index(manifest_index_path)
    manifest_index_sha256 = active_index.sha256
    protocol = load_runtime_protocol(protocol_path)
    require_approved_runtime_protocol(protocol)
    if protocol.protocol_version != "runtime-confirmatory-v5":
        raise ValueError("cell-plan materializer only supports runtime-confirmatory-v5")
    parameters = load_parameters(parameters_path)
    if parameters.file_checksum != load_parameters(parameters_path).file_checksum:
        raise AssertionError("parameters file checksum changed during materialization")
    if package_lock_path is None:
        package_lock_path = repo / "uv.lock"
    package_lock = Path(package_lock_path).resolve()
    if not package_lock.is_file():
        raise ValueError(f"package lock does not exist: {package_lock}")
    records = collect_manifest_records(
        shard_path=shard_path,
        bundle_root=bundle_root,
        archive_path=archive_path,
    )
    index_binding = validate_selected_manifest_records(
        active_index,
        records,
        partition=partition,
        evidence_class=evidence_class,
    )
    partition = index_binding.partition
    evidence_class = index_binding.evidence_class
    source_metadata = validate_active_v5_source_metadata(
        source_metadata or {},
        protocol_version=protocol.protocol_version,
        protocol_checksum=protocol.checksum,
        partition=partition,
        evidence_class=evidence_class,
    )
    manifest_paths = [record["path"] for record in records]
    manifest_checksums = {record["path"]: record["sha256"] for record in records}
    path_records = [
        {"path": record["path"], "sha256": record["sha256"]} for record in records
    ]
    manifest_list_checksum = canonical_json_sha256(manifest_paths)
    bundle_checksum = canonical_json_sha256(path_records)

    semantics = family_semantics(protocol, cell_plan_family)
    gamma_values = semantics.gamma_values
    keys = tuple(
        CellKey(
            manifest_id=cell.episode_id,
            method_id=cell.method_id,
            gamma=cell.gamma,
            seed_slot=cell.seed_slot,
            repetition_index=cell.repetition_index,
        )
        for record in records
        for cell in iter_protocol_cells(protocol, record["manifest_id"])
        if semantics.includes(cell)
    )
    reject_duplicate_cell_keys(keys)
    canonical_keys = canonical_cell_key_payloads(keys)
    plan_checksum = CellPlanLock.checksum_for(keys)
    registry_checksum = method_registry_checksum(protocol)
    effective_parameters = {
        f"{float(gamma):g}": load_parameters(parameters_path, gamma=float(gamma)).checksum
        for gamma in gamma_values
    }
    parameters_checksum = (
        effective_parameters[f"{float(protocol.primary_gamma):g}"]
        if cell_plan_family in SCALAR_PARAMETER_FAMILIES
        else canonical_json_sha256(effective_parameters)
    )
    measured_solver, solver_checksum = _solver_identity(protocol, solver_identity)
    profile = dict(approved_solver_profile(protocol))
    environment = _environment_identity(
        protocol=protocol,
        parameters=parameters,
        image_digest=image_digest,
        repo_root=repo,
        package_lock=package_lock,
        solver_checksum=solver_checksum,
    )
    # The execution revision/tree are intentionally measured above, not accepted
    # as expected CLI values.  They are repeated in execution for audit readers.
    execution = {
        "run_id": run_id,
        "machine": machine,
        "shard": normalized_shard,
        "output": output,
        "journal": journal,
        "trace_schema_version": trace_schema_version,
        "source_metadata": source_metadata,
        "bundle_generation_revision": bundle_generation_revision,
        "analysis_revision": analysis_revision,
        "protocol_version": protocol.protocol_version,
        "image_digest": image_digest,
        "solver_backend": str(protocol.ilp["backend"]),
        "solver_identity": measured_solver,
        "solver_controls": profile,
        "solver_controls_checksum": canonical_json_sha256(profile),
    }
    execution.update(environment)
    execution["parameters_checksum"] = parameters_checksum
    execution["parameters_effective_checksum"] = parameters_checksum

    bundle = {
        "root": _posix_path(bundle_root),
        "archive_path": _posix_path(archive_path),
        "archive_sha256": sha256_file(archive_path),
        "manifest_paths": manifest_paths,
        "manifest_checksums": manifest_checksums,
        "manifest_count": len(records),
        "manifest_list_checksum": manifest_list_checksum,
        "bundle_checksum": bundle_checksum,
        "bundle_content_checksum": bundle_checksum,
        "manifest_index_path": index_reference,
        "manifest_index_sha256": manifest_index_sha256,
    }
    plan = {
        "cell_plan_id": cell_plan_id,
        "cell_plan_family": cell_plan_family,
        "gamma_values": list(gamma_values),
        "method_ids": sorted({key.method_id for key in keys}),
        "seed_slots": list(semantics.seed_slots),
        "repetitions": list(semantics.repetitions),
        "manifest_ids": sorted({key.manifest_id for key in keys}),
        "cell_count": len(keys),
        "cell_keys": canonical_keys,
        "cell_plan_checksum": plan_checksum,
        "protocol_checksum": protocol.checksum,
        "parameters_file_checksum": parameters.file_checksum,
        "parameters_checksum": parameters_checksum,
        "parameters_effective_checksum": parameters_checksum,
        "method_registry_checksum": registry_checksum,
    }
    if cell_plan_family == SENSITIVITY_FAMILY:
        plan["parameters_checksums"] = effective_parameters

    contract_protocol = {
        "path": protocol_reference,
        "version": protocol.protocol_version,
        "sha256": protocol.checksum,
    }
    contract_index = {
        "path": index_reference,
        "sha256": manifest_index_sha256,
    }
    contract_provenance = {
        "bundle_checksum": bundle_checksum,
        "manifest_list_checksum": manifest_list_checksum,
        "parameters_checksum": parameters_checksum,
        "parameters_file_checksum": parameters.file_checksum,
        "method_registry_checksum": registry_checksum,
        "execution_revision": environment["execution_revision"],
        "repo_tree_sha256": environment["repo_tree_checksum"],
        "bundle_generation_revision": bundle_generation_revision,
        "analysis_revision": analysis_revision,
        "trace_schema_version": trace_schema_version,
        "package_lock_checksum": environment["package_lock_checksum"],
        "package_set_checksum": environment["package_set_checksum"],
        "python_implementation": environment["python_implementation"],
        "python_version": environment["python_version"],
        "solver_identity_checksum": environment["solver_identity_checksum"],
        "source_metadata": source_metadata,
    }
    implementation_inventory = method_implementation_inventory(repo_root)
    contract_provenance["method_implementation_inventory"] = (
        implementation_inventory["methods"]
    )
    contract_provenance["method_implementation_inventory_checksum"] = (
        implementation_inventory["inventory_sha256"]
    )
    if selection_identity is not None:
        contract_provenance["selection_identity"] = dict(selection_identity)
    if additional_provenance is not None:
        overlap = set(contract_provenance).intersection(additional_provenance)
        if overlap:
            raise ValueError(
                "additional provenance cannot replace measured fields: "
                f"{sorted(overlap)}"
            )
        # Canonical encoding rejects NaN, non-string mapping keys, and other
        # non-contract values before any release bytes are written.
        canonical_json_bytes(dict(additional_provenance))
        contract_provenance.update(dict(additional_provenance))
    payload = build_cell_plan_lock_v2(
        release_id=release_id,
        release_namespace=release_namespace,
        protocol_identity=contract_protocol,
        manifest_index_identity=contract_index,
        partition=partition,
        evidence_class=evidence_class,
        cell_plan_id=cell_plan_id,
        cell_plan_family=cell_plan_family,
        cell_keys=keys,
        cell_plan_provenance=contract_provenance,
        source_metadata=source_metadata,
        runtime_image_identity=runtime_image,
    )
    # Preserve the existing audit projection as extra, non-authoritative
    # fields.  The v2 checksum covers the complete emitted document.
    payload["cell_plan"].update(plan)

    # Include a flat audit projection in addition to nested sections.  This is
    # redundant by design: run_slice's v1 reader consumes the projection while
    # check_setup recomputes claims from the nested sections.
    flat: dict[str, Any] = {}
    flat.update(plan)
    flat.update(bundle)
    flat.update(execution)
    flat.pop("image_digest", None)  # execution_image is the canonical runtime key
    flat["image_digest"] = image_digest
    payload["bundle"] = bundle
    payload["execution"] = execution
    payload["environment"] = {
        **environment,
        "bundle_generation_revision": bundle_generation_revision,
        "analysis_revision": analysis_revision,
    }
    payload.update(flat)
    payload["lock_checksum"] = canonical_json_sha256(
        canonical_lock_checksum_payload(payload)
    )
    return payload


def lock_json_bytes(payload: Mapping[str, Any]) -> bytes:
    """Serialize a lock with stable bytes; reject non-canonical JSON values."""

    return contract_json_bytes(payload)


def write_lock(path: str | Path, payload: Mapping[str, Any]) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(lock_json_bytes(payload))
    return destination


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", required=True, help="manifest list for one shard")
    parser.add_argument("--bundle-root", required=True)
    parser.add_argument("--bundle-zip", required=True, dest="archive_path")
    parser.add_argument("--protocol", default="artifact/configs/runtime_protocol_v5.yaml")
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--cell-plan-family", required=True, choices=FAMILIES)
    parser.add_argument("--cell-plan-id", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--release-namespace", required=True)
    parser.add_argument("--manifest-index", required=True)
    parser.add_argument("--manifest-index-reference")
    parser.add_argument("--partition", required=True, choices=("pilot", "confirmatory"))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--machine", required=True)
    parser.add_argument("--shard-id")
    parser.add_argument("--output", required=True)
    parser.add_argument("--journal", required=True)
    parser.add_argument("--image-digest", default=os.environ.get("PACT_EXECUTION_IMAGE", ""))
    parser.add_argument("--bundle-generation-revision", required=True)
    parser.add_argument("--analysis-revision", required=True)
    parser.add_argument("--package-lock", default="uv.lock")
    parser.add_argument("--solver-identity-json", help="measured identity JSON, for image preflight/testing")
    parser.add_argument("--evidence-class", default="confirmatory", choices=("pilot", "confirmatory"))
    parser.add_argument(
        "--source-metadata",
        required=True,
        help="authoritative active-v5 source eligibility metadata JSON",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    identity = None
    if args.solver_identity_json:
        try:
            value = json.loads(Path(args.solver_identity_json).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise SystemExit(f"cannot read solver identity JSON: {error}") from error
        if not isinstance(value, dict):
            raise SystemExit("solver identity JSON must be an object")
        identity = value
    try:
        source_metadata = json.loads(
            Path(args.source_metadata).read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as error:
        raise SystemExit(f"cannot read source metadata JSON: {error}") from error
    if not isinstance(source_metadata, dict):
        raise SystemExit("source metadata JSON must be an object")
    payload = build_lock(
        shard_path=args.shard,
        bundle_root=args.bundle_root,
        archive_path=args.archive_path,
        protocol_path=args.protocol,
        parameters_path=args.parameters,
        cell_plan_family=args.cell_plan_family,
        cell_plan_id=args.cell_plan_id,
        release_id=args.release_id,
        release_namespace=args.release_namespace,
        manifest_index_path=args.manifest_index,
        manifest_index_reference=args.manifest_index_reference,
        partition=args.partition,
        run_id=args.run_id,
        machine=args.machine,
        shard=args.shard_id,
        output_path=args.output,
        journal_path=args.journal,
        image_digest=args.image_digest,
        bundle_generation_revision=args.bundle_generation_revision,
        analysis_revision=args.analysis_revision,
        package_lock_path=args.package_lock,
        solver_identity=identity,
        evidence_class=args.evidence_class,
        source_metadata=source_metadata,
    )
    write_lock(args.output, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
