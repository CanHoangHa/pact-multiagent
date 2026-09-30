"""Validated active-v5 release bindings carried into execution.

This module is the narrow trust boundary between filesystem preflight and the
runner.  It does not execute methods, enumerate cells independently, or alter
solver controls.  A context can only be made from a validated release, lock,
protocol, index, manifest set, and complete requested cell set.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from .protocol import RuntimeProtocol, iter_protocol_cells, load_runtime_protocol
from .parameters import Parameters
from .provenance import CellKey
from .provenance import canonical_json_sha256
from .cell_plan_families import (
    CONFIRMATORY_INFERENCE_CLASS,
    family_inference_class,
)
from .release_contract import (
    ACTIVE_RELEASE_SCHEMA,
    CELL_PLAN_LOCK_V2_SCHEMA,
    CellPlanLockV2,
    ReleaseDescriptor,
    canonical_cell_key_payloads,
    normalize_contract_path,
    parse_cell_keys,
    _sha256,
    _text,
    validate_release_lock_pair,
)
from .release_index import (
    ActiveManifestIndex,
    ManifestIndexBinding,
    load_active_manifest_index,
    validate_selected_manifest_records,
)
from .workload import EpisodeManifest


_CONTEXT_TOKEN = object()


class _FrozenMapping(Mapping):
    """Small pickleable read-only mapping for verified authorization data."""

    __slots__ = ("_values",)

    def __init__(self, values: Mapping[Any, Any] | None = None) -> None:
        object.__setattr__(self, "_values", MappingProxyType(dict(values or {})))

    def __getitem__(self, key: Any) -> Any:
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def __reduce__(self):
        return (type(self), (dict(self._values),))


def _deep_freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _FrozenMapping({key: _deep_freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_deep_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_deep_freeze(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class _SnapshotPayload:
    payload: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class _SnapshotProtocol:
    protocol_version: str
    checksum: str


@dataclass(frozen=True, slots=True)
class _SnapshotBinding:
    release: _SnapshotPayload
    lock: _SnapshotPayload
    protocol: _SnapshotProtocol


@dataclass(frozen=True, slots=True)
class ManifestAuthorization:
    """Immutable per-manifest evidence retained by a verified snapshot."""

    manifest_id: str
    path: str
    file_checksum: str
    content_checksum: str
    manifest: EpisodeManifest
    serialized: bytes | None = None


@dataclass(frozen=True, slots=True)
class ParameterAuthorization:
    """Immutable parameter identity consumed by one protocol gamma."""

    file_checksum: str
    effective_checksum: str


def _read_json(path: Path, field: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {field} at {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a JSON object")
    return value


def _resolve_reference(root: Path, value: str, field: str) -> Path:
    relative = normalize_contract_path(value, field)
    path = (root / relative).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as error:
        raise ValueError(f"{field} escapes the repository root") from error
    return path


@dataclass(frozen=True, slots=True, init=False)
class ActiveReleaseBinding:
    """Filesystem-validated release/lock/protocol/index bundle."""

    release: ReleaseDescriptor
    lock: CellPlanLockV2
    protocol: RuntimeProtocol
    protocol_path: Path
    lock_path: Path
    index: ActiveManifestIndex
    repo_root: Path
    release_path: Path

    def __init__(self, *, _token: object | None = None, **values: Any) -> None:
        if _token is not _CONTEXT_TOKEN:
            raise TypeError("ActiveReleaseBinding can only be loaded from a release path")
        for field in (
            "release",
            "lock",
            "protocol",
            "protocol_path",
            "lock_path",
            "index",
            "repo_root",
            "release_path",
        ):
            object.__setattr__(self, field, values[field])

    @classmethod
    def _from_loaded(cls, **values: Any) -> "ActiveReleaseBinding":
        return cls(_token=_CONTEXT_TOKEN, **values)

    @classmethod
    def load(
        cls,
        release_path: str | Path,
        *,
        repo_root: str | Path,
    ) -> "ActiveReleaseBinding":
        root = Path(repo_root).resolve()
        payload = _read_json(Path(release_path).resolve(), "active release")
        if payload.get("schema") != ACTIVE_RELEASE_SCHEMA:
            raise ValueError(
                f"active execution requires release schema {ACTIVE_RELEASE_SCHEMA}"
            )
        protocol_identity = payload.get("protocol")
        if not isinstance(protocol_identity, Mapping):
            raise ValueError("active release protocol identity is required")
        protocol_path = _resolve_reference(
            root, protocol_identity.get("path"), "release.protocol.path"
        )
        protocol = load_runtime_protocol(protocol_path)
        release = ReleaseDescriptor.from_payload(
            payload, protocol_source=protocol_path
        )
        lock_path = _resolve_reference(
            root,
            release.payload["cell_plan_lock"]["path"],
            "release.cell_plan_lock.path",
        )
        lock_payload = _read_json(lock_path, "cell-plan lock")
        validate_release_lock_pair(
            release.payload,
            lock_payload,
            protocol_source=protocol_path,
        )
        lock = CellPlanLockV2.from_payload(lock_payload)
        index_path = _resolve_reference(
            root,
            release.payload["manifest_index"]["path"],
            "release.manifest_index.path",
        )
        index = load_active_manifest_index(index_path)
        expected_index = release.payload["manifest_index"]["sha256"]
        if index.sha256 != expected_index:
            raise ValueError("active release manifest-index checksum mismatch")
        if lock.payload["manifest_index"] != release.payload["manifest_index"]:
            raise ValueError("active release and lock manifest-index identities differ")
        return cls._from_loaded(
            release=release,
            lock=lock,
            protocol=protocol,
            protocol_path=protocol_path,
            lock_path=lock_path,
            index=index,
            repo_root=root,
            release_path=Path(release_path).resolve(),
        )


def load_active_release(
    release_path: str | Path,
    *,
    repo_root: str | Path,
) -> ActiveReleaseBinding:
    """Load the explicit active-v5 release and all identities it binds."""

    return ActiveReleaseBinding.load(release_path, repo_root=repo_root)


@dataclass(frozen=True, slots=True)
class _SelectedManifest:
    path: Path
    manifest: EpisodeManifest
    record: dict[str, str]


def _selected_manifest(
    path: Path,
    *,
    index: ActiveManifestIndex,
    repo_root: Path,
) -> _SelectedManifest:
    resolved = path.resolve()
    if not resolved.is_file():
        raise ValueError(f"selected manifest does not exist: {resolved}")
    manifest = EpisodeManifest.from_path(resolved)
    digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
    candidates: list[str] = []
    for base in (Path(index.path).parent, repo_root):
        try:
            candidates.append(
                normalize_contract_path(
                    resolved.relative_to(base.resolve()).as_posix(),
                    "selected manifest path",
                )
            )
        except ValueError:
            continue
    authoritative = next(
        (record for record in index.records if record.path in candidates),
        None,
    )
    if authoritative is None:
        raise ValueError(
            f"selected manifest {manifest.episode_id!r} is not present at an "
            "authoritative index path"
        )
    if authoritative.manifest_id != manifest.episode_id:
        raise ValueError("selected manifest identity does not match authoritative index")
    return _SelectedManifest(
        path=resolved,
        manifest=manifest,
        record={
            "manifest_id": manifest.episode_id,
            "path": authoritative.path,
            "sha256": digest,
        },
    )


def _lock_cell_keys(lock: CellPlanLockV2) -> tuple[CellKey, ...]:
    values = lock.payload["cell_plan"]["cell_keys"]
    return tuple(
        CellKey(
            manifest_id=item["manifest_id"],
            method_id=item["method_id"],
            gamma=item["gamma"],
            seed_slot=item["seed_slot"],
            repetition_index=item["repetition_index"],
        )
        for item in values
    )


def _same_cell_set(left: Sequence[CellKey], right: Sequence[CellKey]) -> bool:
    return canonical_cell_key_payloads(tuple(left)) == canonical_cell_key_payloads(
        tuple(right)
    )


@dataclass(frozen=True, slots=True)
class VerifiedExecutionContext:
    """Immutable evidence describing an active-v5 validated execution plan.

    This object is data, not authority.  Every execution boundary must call
    :func:`verify_execution_boundary` when creating the startup snapshot, or
    :func:`verify_execution_cell` when consuming a cell from that snapshot.
    """

    release_checksum: str
    lock_checksum: str
    protocol_version: str
    protocol_checksum: str
    release_id: str
    release_namespace: str
    partition: str
    evidence_class: str
    inference_class: str
    cell_plan_id: str
    cell_plan_checksum: str
    authorized_manifest_ids: tuple[str, ...]
    authorized_cells: tuple[CellKey, ...]
    result_schema_version: str
    release_path: Path
    repo_root: Path
    manifest_paths: tuple[Path, ...]
    authorized_manifest_records: tuple[dict[str, str], ...]
    parameters_path: Path | None = None
    plan_checksum: str = ""
    selection_identity_sha256: str = ""
    selection_lock_checksum: str = ""

    def __post_init__(self) -> None:
        # A frozen tuple of mutable dicts is still mutable through the dicts.
        # Freeze the records because they are part of the evidence checksum and
        # are carried into standalone/worker revalidation paths.
        frozen_records = tuple(
            _FrozenMapping(record) for record in self.authorized_manifest_records
        )
        object.__setattr__(self, "authorized_manifest_records", frozen_records)

    def evidence_payload(self) -> dict[str, Any]:
        """Return the primitive evidence payload carried across boundaries."""

        payload: dict[str, Any] = {
            "schema": "pact.execution-evidence/v1",
            "sources": {
                "release_path": self.release_path.as_posix(),
                "repo_root": self.repo_root.as_posix(),
                "manifest_paths": [path.as_posix() for path in self.manifest_paths],
                "parameters_path": (
                    None
                    if self.parameters_path is None
                    else self.parameters_path.as_posix()
                ),
            },
            "release": {
                "id": self.release_id,
                "namespace": self.release_namespace,
                "sha256": self.release_checksum,
            },
            "lock": {"sha256": self.lock_checksum},
            "protocol": {
                "version": self.protocol_version,
                "sha256": self.protocol_checksum,
            },
            "partition": self.partition,
            "evidence_class": self.evidence_class,
            "inference_class": self.inference_class,
            "cell_plan": {
                "id": self.cell_plan_id,
                "sha256": self.cell_plan_checksum,
                "cells": canonical_cell_key_payloads(self.authorized_cells),
            },
            "manifests": [dict(record) for record in self.authorized_manifest_records],
            "result_schema_version": self.result_schema_version,
        }
        if self.selection_identity_sha256:
            payload["selection"] = {
                "identity_sha256": self.selection_identity_sha256,
                "lock_sha256": self.selection_lock_checksum,
            }
        payload["plan_checksum"] = canonical_json_sha256(payload)
        return payload

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "VerifiedExecutionContext":
        """Restore evidence data; this method performs no authorization."""

        if not isinstance(payload, Mapping) or payload.get("schema") != "pact.execution-evidence/v1":
            raise ValueError("execution evidence schema is unsupported")
        sources = payload.get("sources")
        release = payload.get("release")
        lock = payload.get("lock")
        protocol = payload.get("protocol")
        plan = payload.get("cell_plan")
        manifests = payload.get("manifests")
        if not all(isinstance(value, Mapping) for value in (sources, release, lock, protocol, plan)):
            raise ValueError("execution evidence sections are invalid")
        if not isinstance(manifests, Sequence) or isinstance(manifests, (str, bytes)):
            raise ValueError("execution evidence manifests are invalid")
        manifest_paths = sources.get("manifest_paths")  # type: ignore[union-attr]
        if not isinstance(manifest_paths, Sequence) or isinstance(
            manifest_paths, (str, bytes)
        ):
            raise ValueError("execution evidence manifest paths are invalid")
        if len(manifest_paths) != len(manifests):
            raise ValueError("execution evidence manifest paths are incomplete")
        cells = parse_cell_keys(plan.get("cells"))  # type: ignore[union-attr]
        records = tuple(
            {
                "manifest_id": _text(record.get("manifest_id"), "manifest_id"),
                "path": normalize_contract_path(record.get("path"), "manifest.path"),
                "sha256": _sha256(record.get("sha256"), "manifest.sha256"),
            }
            for record in manifests
            if isinstance(record, Mapping)
        )
        if len(records) != len(manifests):
            raise ValueError("execution evidence manifest records are invalid")
        selection = payload.get("selection")
        if selection is not None and not isinstance(selection, Mapping):
            raise ValueError("execution evidence selection is invalid")
        inference_class = payload.get("inference_class")
        if inference_class is None:
            inference_class = CONFIRMATORY_INFERENCE_CLASS
        return cls(
            release_checksum=_sha256(release.get("sha256"), "release.sha256"),  # type: ignore[union-attr]
            lock_checksum=_sha256(lock.get("sha256"), "lock.sha256"),  # type: ignore[union-attr]
            protocol_version=_text(protocol.get("version"), "protocol.version"),  # type: ignore[union-attr]
            protocol_checksum=_sha256(protocol.get("sha256"), "protocol.sha256"),  # type: ignore[union-attr]
            release_id=_text(release.get("id"), "release.id"),  # type: ignore[union-attr]
            release_namespace=_text(release.get("namespace"), "release.namespace"),  # type: ignore[union-attr]
            partition=_text(payload.get("partition"), "partition"),
            evidence_class=_text(payload.get("evidence_class"), "evidence_class"),
            inference_class=_text(inference_class, "inference_class"),
            cell_plan_id=_text(plan.get("id"), "cell_plan.id"),  # type: ignore[union-attr]
            cell_plan_checksum=_sha256(plan.get("sha256"), "cell_plan.sha256"),  # type: ignore[union-attr]
            authorized_manifest_ids=tuple(record["manifest_id"] for record in records),
            authorized_cells=cells,
            result_schema_version=_text(
                payload.get("result_schema_version"), "result_schema_version"
            ),
            release_path=Path(_text(sources.get("release_path"), "sources.release_path")),  # type: ignore[union-attr]
            repo_root=Path(_text(sources.get("repo_root"), "sources.repo_root")),  # type: ignore[union-attr]
            manifest_paths=tuple(
                Path(_text(path, "sources.manifest_paths.item"))
                for path in manifest_paths
            ),
            authorized_manifest_records=records,
            parameters_path=(
                None
                if sources.get("parameters_path") is None  # type: ignore[union-attr]
                else Path(_text(sources.get("parameters_path"), "sources.parameters_path"))  # type: ignore[union-attr]
            ),
            plan_checksum=_sha256(payload.get("plan_checksum"), "plan_checksum"),
            selection_identity_sha256=(
                ""
                if selection is None
                else _sha256(selection.get("identity_sha256"), "selection.identity_sha256")
            ),
            selection_lock_checksum=(
                ""
                if selection is None
                else _sha256(selection.get("lock_sha256"), "selection.lock_sha256")
            ),
        )

    def to_payload(self) -> dict[str, Any]:
        return self.evidence_payload()

    @classmethod
    def _from_validated(
        cls,
        binding: ActiveReleaseBinding,
        selected: ManifestIndexBinding,
        cells: Sequence[CellKey],
        manifest_paths: Sequence[Path],
        parameters_path: Path | None = None,
    ) -> "VerifiedExecutionContext":
        release = binding.release.payload
        lock = binding.lock.payload
        records = tuple(
            {
                "manifest_id": record.manifest_id,
                "path": record.path,
                "sha256": record.sha256,
            }
            for record in selected.records
        )
        provenance = lock["cell_plan"]["provenance"]
        selection = provenance.get("selection_identity")
        if selection is not None and not isinstance(selection, Mapping):
            raise ValueError("cell-plan selection identity must be an object")
        inference_class = str(
            lock.get(
                "inference_class",
                family_inference_class(lock["cell_plan"]["cell_plan_family"]),
            )
        )
        context = cls(
            release_checksum=release["release_checksum"],
            lock_checksum=lock["lock_checksum"],
            protocol_version=binding.protocol.protocol_version,
            protocol_checksum=binding.protocol.checksum,
            release_id=release["release_id"],
            release_namespace=release["release_namespace"],
            partition=selected.partition,
            evidence_class=selected.evidence_class,
            inference_class=inference_class,
            cell_plan_id=lock["cell_plan"]["cell_plan_id"],
            cell_plan_checksum=lock["cell_plan"]["cell_plan_checksum"],
            authorized_manifest_ids=tuple(
                record.manifest_id for record in selected.records
            ),
            authorized_cells=tuple(cells),
            result_schema_version=release["result_schema_version"],
            release_path=binding.release_path,
            repo_root=binding.repo_root,
            manifest_paths=tuple(manifest_paths),
            authorized_manifest_records=records,
            parameters_path=parameters_path,
            selection_identity_sha256=(
                "" if selection is None else str(selection["selection_identity_sha256"])
            ),
            selection_lock_checksum=(
                "" if selection is None else str(selection["sha256"])
            ),
        )
        return dataclasses.replace(
            context,
            plan_checksum=context.evidence_payload()["plan_checksum"],
        )



@dataclass(frozen=True, slots=True)
class ExecutionPlanSnapshot:
    """Canonical objects produced by one successful authoritative revalidation."""

    binding: ActiveReleaseBinding
    context: VerifiedExecutionContext
    manifests: tuple[EpisodeManifest, ...]
    cells: tuple[CellKey, ...]
    cell_set: frozenset[CellKey] = field(init=False, repr=False)
    manifest_by_id: Mapping[str, EpisodeManifest] = field(init=False, repr=False)
    manifest_checksums: Mapping[str, str] = field(init=False, repr=False)
    manifest_authorizations: Mapping[str, ManifestAuthorization] = field(
        init=False, repr=False
    )
    cell_authorizations: Mapping[CellKey, str] = field(init=False, repr=False)
    parameter_authorizations: Mapping[float, ParameterAuthorization] = field(
        init=False, repr=False
    )
    worker_lock_identity: Mapping[str, Any] = field(init=False, repr=False)
    protocol_version: str = field(init=False, repr=False)
    protocol_checksum: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "cell_set", frozenset(self.cells))
        source_binding = self.binding
        manifest_records = {
            record["manifest_id"]: record
            for record in self.context.authorized_manifest_records
        }
        authorizations = {}
        for manifest in self.manifests:
            record = manifest_records.get(manifest.episode_id)
            if record is None:
                raise ValueError(
                    f"verified snapshot lacks manifest authorization for {manifest.episode_id!r}"
                )
            serialized = None
            serializer = getattr(manifest, "serialize", None)
            if callable(serializer):
                serialized = serializer().encode("utf-8")
            authorizations[manifest.episode_id] = ManifestAuthorization(
                manifest_id=manifest.episode_id,
                path=str(record["path"]),
                file_checksum=str(record["sha256"]),
                content_checksum=manifest.checksum(),
                manifest=manifest,
                serialized=serialized,
            )
        if set(self.cells) - {
            cell for cell in self.cells if cell.manifest_id in authorizations
        }:
            raise ValueError("verified snapshot contains a cell without a manifest")
        object.__setattr__(
            self,
            "manifest_by_id",
            _FrozenMapping(
                {
                    manifest_id: authorization.manifest
                    for manifest_id, authorization in authorizations.items()
                }
            ),
        )
        object.__setattr__(
            self,
            "manifest_checksums",
            _FrozenMapping(
                {
                    manifest_id: authorization.file_checksum
                    for manifest_id, authorization in authorizations.items()
                }
            ),
        )
        object.__setattr__(self, "manifest_authorizations", _FrozenMapping(authorizations))
        object.__setattr__(
            self,
            "cell_authorizations",
            _FrozenMapping({cell: cell.manifest_id for cell in self.cells}),
        )
        object.__setattr__(
            self,
            "parameter_authorizations",
            _FrozenMapping(_parameter_authorizations(source_binding, self.cells)),
        )
        object.__setattr__(
            self,
            "worker_lock_identity",
            _FrozenMapping(_canonical_worker_lock_identity_from_binding(source_binding)),
        )
        object.__setattr__(self, "protocol_version", source_binding.protocol.protocol_version)
        object.__setattr__(self, "protocol_checksum", source_binding.protocol.checksum)
        object.__setattr__(
            self,
            "binding",
            _SnapshotBinding(
                release=_SnapshotPayload(_deep_freeze(source_binding.release.payload)),
                lock=_SnapshotPayload(_deep_freeze(source_binding.lock.payload)),
                protocol=_SnapshotProtocol(
                    source_binding.protocol.protocol_version,
                    source_binding.protocol.checksum,
                ),
            ),
        )


_WORKER_ENVIRONMENT_FIELDS = (
    "cell_plan_id",
    "cell_plan_family",
    "cell_plan_checksum",
    "bundle_checksum",
    "manifest_list_checksum",
    "bundle_generation_revision",
    "execution_revision",
    "repo_tree_checksum",
    "analysis_revision",
    "execution_image",
    "package_lock_checksum",
    "package_set_checksum",
    "python_implementation",
    "python_version",
    "solver_identity_checksum",
    "inference_class",
)
_OPTIONAL_WORKER_ENVIRONMENT_FIELDS = (
    "selection_identity_sha256",
    "selection_lock_checksum",
)


def _canonical_worker_lock_identity_from_binding(
    binding: ActiveReleaseBinding,
) -> dict[str, Any]:
    """Capture worker identity as primitive values at snapshot creation time."""

    release = binding.release.payload
    lock = binding.lock.payload
    protocol = binding.protocol
    index = release["manifest_index"]
    plan = lock["cell_plan"]
    provenance = plan["provenance"]
    result: dict[str, Any] = {
        "schema": lock["schema"],
        "lock_version": lock["lock_version"],
        "lock_checksum": lock["lock_checksum"],
        "release_id": str(release["release_id"]),
        "release_namespace": str(release["release_namespace"]),
        "release_checksum": str(release["release_checksum"]),
        "protocol_version": str(protocol.protocol_version),
        "protocol_checksum": str(protocol.checksum),
        "manifest_index_path": str(index["path"]),
        "manifest_index_sha256": str(index["sha256"]),
        "partition": str(lock["partition"]),
        "evidence_class": str(lock["evidence_class"]),
        "inference_class": str(
            lock.get(
                "inference_class",
                family_inference_class(plan["cell_plan_family"]),
            )
        ),
        "cell_plan_id": str(plan["cell_plan_id"]),
        "cell_plan_family": str(plan["cell_plan_family"]),
        "cell_plan_checksum": str(plan["cell_plan_checksum"]),
    }
    for field in (
        "bundle_checksum",
        "manifest_list_checksum",
        "bundle_generation_revision",
        "execution_revision",
        "analysis_revision",
        "trace_schema_version",
        "package_lock_checksum",
        "package_set_checksum",
        "python_implementation",
        "python_version",
        "solver_identity_checksum",
    ):
        if field in provenance:
            result[field] = str(provenance[field])
    if "repo_tree_sha256" in provenance:
        result["repo_tree_checksum"] = str(provenance["repo_tree_sha256"])
    selection = provenance.get("selection_identity")
    if selection is not None:
        if not isinstance(selection, Mapping):
            raise ValueError("cell-plan selection identity must be an object")
        result["selection_identity_sha256"] = _sha256(
            selection.get("selection_identity_sha256"),
            "selection_identity.selection_identity_sha256",
        )
        result["selection_lock_checksum"] = _sha256(
            selection.get("sha256"), "selection_identity.sha256"
        )
    runtime_image = lock.get("runtime_image")
    if isinstance(runtime_image, Mapping) and isinstance(runtime_image.get("identity"), str):
        result["execution_image"] = runtime_image["identity"]
    return result


def _parameter_authorizations(
    binding: ActiveReleaseBinding,
    cells: Sequence[CellKey],
) -> dict[float, ParameterAuthorization]:
    """Extract immutable parameter identities from the validated v2 lock."""

    plan = binding.lock.payload["cell_plan"]
    provenance = plan["provenance"]
    file_checksum = plan.get("parameters_file_checksum")
    if file_checksum is None:
        file_checksum = provenance.get("parameters_file_checksum")
    if not isinstance(file_checksum, str):
        # Compatibility fixtures and non-production callers may not carry the
        # v2 parameter provenance.  Production active-v5 locks do, and those
        # snapshots therefore always receive parameter authority.
        return {}
    file_checksum = _sha256(file_checksum, "parameters_file_checksum")

    family = plan.get("cell_plan_family")
    expected_gammas = {float(cell.gamma) for cell in cells}
    if family == "preregistered_sensitivity":
        # The v2 contract places the per-gamma map in cell_plan itself.  Do not
        # fall back to the primary scalar: doing so would bind every sensitivity
        # cell to the wrong effective Parameters identity.
        effective = plan.get("parameters_checksums")
        if not isinstance(effective, Mapping):
            raise ValueError(
                "sensitivity cell-plan lock requires cell_plan.parameters_checksums"
            )
        normalized: dict[float, str] = {}
        for raw_gamma, checksum in effective.items():
            if not isinstance(raw_gamma, str):
                raise ValueError("sensitivity parameter checksum keys must be strings")
            try:
                gamma = float(raw_gamma)
            except (TypeError, ValueError) as error:
                raise ValueError(
                    f"invalid sensitivity parameter checksum gamma {raw_gamma!r}"
                ) from error
            if gamma != gamma or abs(gamma) == float("inf"):
                raise ValueError("sensitivity parameter checksum gamma must be finite")
            if gamma in normalized:
                raise ValueError(
                    f"duplicate sensitivity parameter checksum for gamma {gamma:g}"
                )
            normalized[gamma] = _sha256(
                checksum, f"parameters_checksums[{raw_gamma}]"
            )
        if set(normalized) != expected_gammas:
            raise ValueError(
                "sensitivity parameter checksums do not cover exactly the locked gammas"
            )
        effective_by_gamma = normalized
        scalar = plan.get("parameters_checksum")
        primary_gamma = float(binding.protocol.primary_gamma)
        if scalar is not None and primary_gamma in effective_by_gamma:
            if _sha256(scalar, "parameters_checksum") != effective_by_gamma[primary_gamma]:
                raise ValueError(
                    "sensitivity primary parameter checksum conflicts with per-gamma map"
                )
    else:
        # primary_gamma is the schema's scalar form.  Keep the compatibility
        # provenance fallback only for this scalar family.
        effective = plan.get("parameters_checksum")
        if effective is None:
            effective = provenance.get("parameters_checksum")
        if not isinstance(effective, str):
            return {}
        effective_by_gamma = {gamma: effective for gamma in expected_gammas}

    result: dict[float, ParameterAuthorization] = {}
    for gamma in expected_gammas:
        checksum = effective_by_gamma[gamma]
        result[gamma] = ParameterAuthorization(file_checksum, _sha256(
            checksum, f"parameters checksum for gamma {gamma:g}"
        ))
    return result


def canonical_worker_lock_identity(snapshot: ExecutionPlanSnapshot) -> dict[str, Any]:
    """Project the already-validated v2 lock into worker comparison data.

    This reads only the canonical objects returned by authoritative
    revalidation.  It does not parse or reconstruct lock semantics from the
    worker's separately supplied mapping.
    """

    if isinstance(snapshot, ExecutionPlanSnapshot):
        return dict(snapshot.worker_lock_identity)
    # Keep the canonical projection useful to the existing direct-worker
    # compatibility tests; production snapshot consumers use the immutable
    # projection above.
    binding = getattr(snapshot, "binding", None)
    if binding is not None and all(
        hasattr(binding, field) for field in ("release", "lock", "protocol")
    ):
        return _canonical_worker_lock_identity_from_binding(binding)
    raise TypeError("worker identity requires a verified execution snapshot")


def validate_worker_lock_identity(
    snapshot: ExecutionPlanSnapshot,
    supplied_lock: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Require worker-supplied identity to equal the canonical v2 snapshot."""

    if not isinstance(supplied_lock, Mapping):
        raise ValueError("active worker requires a supplied v2 lock identity")
    expected = canonical_worker_lock_identity(snapshot)
    schema_fields = tuple(
        field
        for field in ("schema", "schema_version", "lock_schema_version")
        if field in supplied_lock
    )
    if not schema_fields or any(
        supplied_lock[field] != expected["schema"] for field in schema_fields
    ):
        raise ValueError("worker lock schema identity mismatch")
    for field, expected_value in expected.items():
        if field == "schema":
            continue
        if supplied_lock.get(field) != expected_value:
            raise ValueError(f"worker lock identity mismatch for {field}")
    return expected


def canonical_worker_runner_identity(
    snapshot: ExecutionPlanSnapshot,
) -> tuple[str, dict[str, str]]:
    """Return runner trace identity derived from canonical lock evidence."""

    expected = canonical_worker_lock_identity(snapshot)
    missing = [field for field in _WORKER_ENVIRONMENT_FIELDS if field not in expected]
    if "trace_schema_version" not in expected:
        missing.append("trace_schema_version")
    if missing:
        raise ValueError(
            f"canonical v2 lock lacks trace environment identity {missing}"
        )
    environment = {field: expected[field] for field in _WORKER_ENVIRONMENT_FIELDS}
    environment.update(
        {
            field: expected[field]
            for field in _OPTIONAL_WORKER_ENVIRONMENT_FIELDS
            if field in expected
        }
    )
    return (
        expected["trace_schema_version"],
        environment,
    )


def validate_runner_identity(
    snapshot: ExecutionPlanSnapshot,
    trace_schema_version: str | None,
    supplied_environment: Mapping[str, str] | None,
) -> tuple[str, dict[str, str]]:
    """Validate the runner's trace identity against the verified snapshot."""

    expected_schema, expected_environment = canonical_worker_runner_identity(snapshot)
    if trace_schema_version != expected_schema:
        raise ValueError("runner trace schema does not match verified snapshot")
    supplied = dict(supplied_environment or {})
    for field, expected in expected_environment.items():
        if supplied.get(field) != expected:
            raise ValueError(f"runner identity mismatch for {field}")
    return expected_schema, expected_environment


def create_verified_execution_context(
    binding: ActiveReleaseBinding,
    manifest_paths: Sequence[str | Path],
    cells: Sequence[CellKey] | None = None,
    *,
    parameters_path: str | Path | None = None,
) -> VerifiedExecutionContext:
    """Create evidence for a complete requested batch.

    The returned object is not authorization.  Execution must call one of the
    authoritative revalidation functions below before consuming it.
    """

    if not isinstance(binding, ActiveReleaseBinding):
        raise TypeError("execution context requires a validated active release binding")
    selected_snapshots = [
        _selected_manifest(Path(path), index=binding.index, repo_root=binding.repo_root)
        for path in manifest_paths
    ]
    selected = [snapshot.record for snapshot in selected_snapshots]
    selected_binding = validate_selected_manifest_records(
        binding.index,
        selected,
        partition=binding.lock.payload["partition"],
        evidence_class=binding.lock.payload["evidence_class"],
    )
    locked_cells = _lock_cell_keys(binding.lock)
    selected_ids = {record.manifest_id for record in selected_binding.records}
    locked_ids = {key.manifest_id for key in locked_cells}
    if selected_ids != locked_ids:
        raise ValueError("requested manifests do not match active release authorization")
    requested_cells = tuple(_lock_cell_keys(binding.lock) if cells is None else cells)
    if not requested_cells or not _same_cell_set(requested_cells, locked_cells):
        raise ValueError("requested cells do not match active cell-plan lock")
    snapshot_by_id = {
        snapshot.record["manifest_id"]: snapshot for snapshot in selected_snapshots
    }
    ordered = [
        (record, snapshot_by_id[record.manifest_id])
        for record in selected_binding.records
    ]
    return VerifiedExecutionContext._from_validated(
        binding,
        selected_binding,
        requested_cells,
        manifest_paths=tuple(snapshot.path for _record, snapshot in ordered),
        parameters_path=(
            None if parameters_path is None else Path(parameters_path).resolve()
        ),
    )


def _coerce_evidence(value: VerifiedExecutionContext | Mapping[str, Any]) -> VerifiedExecutionContext:
    if isinstance(value, VerifiedExecutionContext):
        return value
    if isinstance(value, Mapping):
        return VerifiedExecutionContext.from_payload(value)
    raise TypeError("execution evidence must be a data carrier or mapping")


def _canonical_context_from_sources(
    evidence: VerifiedExecutionContext,
) -> ExecutionPlanSnapshot:
    binding = load_active_release(
        evidence.release_path,
        repo_root=evidence.repo_root,
    )
    selected_snapshots = [
        _selected_manifest(path, index=binding.index, repo_root=binding.repo_root)
        for path in evidence.manifest_paths
    ]
    selected_binding = validate_selected_manifest_records(
        binding.index,
        [snapshot.record for snapshot in selected_snapshots],
        partition=binding.lock.payload["partition"],
        evidence_class=binding.lock.payload["evidence_class"],
    )
    locked_cells = _lock_cell_keys(binding.lock)
    locked_ids = {key.manifest_id for key in locked_cells}
    selected_ids = {record.manifest_id for record in selected_binding.records}
    if selected_ids != locked_ids:
        raise ValueError("authoritative manifests do not match the active cell plan")
    registered: dict[str, set[CellKey]] = {}
    for manifest_id in sorted(locked_ids):
        registered[manifest_id] = {
            CellKey(
                manifest_id=cell.episode_id,
                method_id=cell.method_id,
                gamma=cell.gamma,
                seed_slot=cell.seed_slot,
                repetition_index=cell.repetition_index,
            )
            for cell in iter_protocol_cells(binding.protocol, manifest_id)
        }
    if any(cell not in registered[cell.manifest_id] for cell in locked_cells):
        raise ValueError("active cell plan contains a non-canonical protocol cell")
    snapshot_by_id = {
        snapshot.record["manifest_id"]: snapshot for snapshot in selected_snapshots
    }
    ordered = [
        (record, snapshot_by_id[record.manifest_id])
        for record in selected_binding.records
    ]
    authoritative_manifest_ids = tuple(
        record.manifest_id for record in selected_binding.records
    )
    if authoritative_manifest_ids != evidence.authorized_manifest_ids:
        raise ValueError("execution evidence manifest authorization mismatch")
    canonical = VerifiedExecutionContext._from_validated(
        binding,
        selected_binding,
        locked_cells,
        manifest_paths=tuple(snapshot.path for _record, snapshot in ordered),
        parameters_path=evidence.parameters_path,
    )
    supplied_payload = evidence.evidence_payload()
    canonical_payload = canonical.evidence_payload()
    supplied_checksum = supplied_payload.pop("plan_checksum", None)
    canonical_checksum = canonical_payload.pop("plan_checksum", None)
    if supplied_checksum != evidence.plan_checksum:
        raise ValueError("execution evidence plan_checksum is not self-consistent")
    if canonical_checksum != canonical.plan_checksum:
        raise ValueError("canonical execution evidence checksum is not self-consistent")
    if supplied_payload != canonical_payload:
        raise ValueError("execution evidence does not match authoritative sources")
    return ExecutionPlanSnapshot(
        binding=binding,
        context=canonical,
        manifests=tuple(snapshot.manifest for _record, snapshot in ordered),
        cells=locked_cells,
    )


def revalidate_execution_plan(
    evidence: VerifiedExecutionContext | Mapping[str, Any],
) -> ExecutionPlanSnapshot:
    """Recompute the complete plan from current authoritative sources."""

    return _canonical_context_from_sources(_coerce_evidence(evidence))


def verify_execution_cell(
    snapshot: ExecutionPlanSnapshot,
    *,
    expected_cell: CellKey,
    expected_manifest: EpisodeManifest,
    runtime_spec: Any | None = None,
    parameters: Any | None = None,
    expected_manifest_file_checksum: str | None = None,
) -> EpisodeManifest:
    """Authorize one cell against an already verified execution snapshot.

    This is intentionally a local membership and identity check.  It does not
    reload the release, lock, protocol, index, or the complete manifest plan.
    Full source revalidation belongs at the shard startup boundary.
    """

    if not isinstance(snapshot, ExecutionPlanSnapshot):
        raise TypeError("execution cell authorization requires a verified snapshot")
    authorized_manifest_id = snapshot.cell_authorizations.get(expected_cell)
    if authorized_manifest_id is None:
        raise ValueError("execution cell is not authorized by verified plan snapshot")
    if authorized_manifest_id != expected_cell.manifest_id:
        raise ValueError("execution manifest is not authorized by verified plan snapshot")
    authorization = snapshot.manifest_authorizations.get(authorized_manifest_id)
    if authorization is None:
        raise ValueError("execution manifest authorization is incomplete")
    if expected_manifest.episode_id != expected_cell.manifest_id:
        raise ValueError("execution manifest identity mismatch")
    if expected_manifest.checksum() != authorization.content_checksum:
        raise ValueError("execution manifest checksum changed after preflight")
    if expected_manifest_file_checksum is not None:
        if expected_manifest_file_checksum != authorization.file_checksum:
            raise ValueError("execution manifest file checksum changed after preflight")
    if authorization.serialized is None:
        if authorization.manifest.checksum() != authorization.content_checksum:
            raise ValueError("verified canonical manifest was mutated after preflight")
        canonical_manifest = authorization.manifest
    else:
        canonical_manifest = EpisodeManifest.from_json(
            json.loads(authorization.serialized.decode("utf-8"))
        )
    if runtime_spec is not None:
        if runtime_spec.protocol_version != snapshot.protocol_version:
            raise ValueError("execution protocol version mismatch")
        if runtime_spec.protocol_checksum != snapshot.protocol_checksum:
            raise ValueError("execution protocol checksum mismatch")
        actual_cell = CellKey(
            expected_cell.manifest_id,
            runtime_spec.method_id,
            runtime_spec.gamma,
            runtime_spec.seed_slot,
            runtime_spec.repetition_index,
        )
        if actual_cell != expected_cell:
            raise ValueError("execution ProtocolCell identity mismatch")
    parameter_authorization = snapshot.parameter_authorizations.get(
        float(expected_cell.gamma)
    )
    if parameter_authorization is not None:
        if not isinstance(parameters, Parameters):
            raise ValueError("verified execution requires bound parameters")
        if parameters.file_checksum != parameter_authorization.file_checksum:
            raise ValueError("execution parameter file checksum mismatch")
        if parameters.checksum != parameter_authorization.effective_checksum:
            raise ValueError("execution effective parameter checksum mismatch")
    return canonical_manifest


def verify_execution_boundary(
    evidence: VerifiedExecutionContext | Mapping[str, Any],
    *,
    expected_cell: CellKey,
    expected_manifest: EpisodeManifest,
    runtime_spec: Any | None = None,
    parameters: Any | None = None,
    expected_manifest_file_checksum: str | None = None,
) -> ExecutionPlanSnapshot:
    """Return canonical snapshots only after boundary identity verification."""

    snapshot = revalidate_execution_plan(evidence)
    verify_execution_cell(
        snapshot,
        expected_cell=expected_cell,
        expected_manifest=expected_manifest,
        runtime_spec=runtime_spec,
        parameters=parameters,
        expected_manifest_file_checksum=expected_manifest_file_checksum,
    )
    return snapshot
