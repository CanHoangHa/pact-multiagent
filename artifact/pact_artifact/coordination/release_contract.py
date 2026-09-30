"""Versioned active-release and cell-plan-lock contracts.

The functions in this module are deliberately filesystem-free.  They accept
already measured source identities and produce canonical JSON-compatible
payloads.  Filesystem materializers are responsible for measuring bytes before
calling these functions.

The two checksums are intentionally acyclic:

* a release descriptor hashes its payload without ``release_checksum``;
* a v2 cell-plan lock hashes its payload without ``lock_checksum``;
* the release descriptor references the lock checksum;
* the lock contains only the release id and namespace, never the descriptor
  checksum.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

from .cell_plan_families import (
    CELL_PLAN_FAMILIES,
    INFERENCE_CLASSES,
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    LOG_LINEAR_EXPLORATORY_FAMILY,
    SINGLE_GAMMA_FAMILIES,
    family_inference_class,
)

from .protocol import RuntimeProtocol, load_runtime_protocol, require_approved_runtime_protocol
from .extension_contract import validate_established_baseline_extension_contract
from .provenance import (
    CellKey,
    CellPlanLock,
    canonical_json_sha256,
    reject_duplicate_cell_keys,
)


ACTIVE_RELEASE_SCHEMA = "pact.active-v5-release/v1"
CELL_PLAN_LOCK_V2_SCHEMA = "pact.cell-plan-lock/v2"
ACTIVE_PROTOCOL_VERSION = "runtime-confirmatory-v5"
RELEASE_LIFECYCLES = ("development_rehearsal", "frozen_pilot", "confirmatory")
PARTITIONS = ("pilot", "confirmatory")
EVIDENCE_CLASSES = ("pilot", "confirmatory")
IMAGE_STATUSES = ("not_available", "recorded_build_identity", "immutable_digest")

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_IMAGE_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_REQUIRED_PROVENANCE = (
    "bundle_checksum",
    "manifest_list_checksum",
    "parameters_checksum",
    "parameters_file_checksum",
    "method_registry_checksum",
    "execution_revision",
    "repo_tree_sha256",
    "bundle_generation_revision",
    "analysis_revision",
    "trace_schema_version",
    "source_metadata",
)


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _sha256(value: Any, field: str) -> str:
    value = _text(value, field).lower()
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def normalize_contract_path(value: Any, field: str = "path") -> str:
    """Return a repository/release-relative POSIX path.

    Absolute paths and traversal are rejected.  Backslashes are accepted only
    as an input spelling and are normalized once here, so the contract never
    carries host-specific path syntax.
    """

    value = _text(value, field).replace("\\", "/")
    if value.startswith("/") or re.match(r"^[A-Za-z]:/", value):
        raise ValueError(f"{field} must be relative")
    parts = [part for part in value.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ValueError(f"{field} must not escape its root")
    return "/".join(parts)


def _identity(value: Mapping[str, Any], field: str, *, version: bool = False) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be an object")
    path = normalize_contract_path(value.get("path"), f"{field}.path")
    checksum = _sha256(value.get("sha256"), f"{field}.sha256")
    result = {"path": path, "sha256": checksum}
    if version:
        result["version"] = _text(value.get("version"), f"{field}.version")
    return result


def _lock_reference(value: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("cell_plan_lock_reference must be an object")
    schema = _text(value.get("schema"), "cell_plan_lock_reference.schema")
    if schema != CELL_PLAN_LOCK_V2_SCHEMA:
        raise ValueError("cell_plan_lock_reference.schema must be pact.cell-plan-lock/v2")
    return {
        "path": normalize_contract_path(
            value.get("path"), "cell_plan_lock_reference.path"
        ),
        "schema": schema,
        "sha256": _sha256(
            value.get("sha256"), "cell_plan_lock_reference.sha256"
        ),
    }


def _image_identity(value: Mapping[str, Any], lifecycle: str) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("runtime_image_identity must be an object")
    status = _text(value.get("status"), "runtime_image_identity.status")
    if status not in IMAGE_STATUSES:
        raise ValueError("runtime_image_identity.status is unknown")
    result = {"status": status}
    identity = value.get("identity")
    if status == "not_available":
        if identity is not None:
            raise ValueError("not_available image identity must not carry an identity")
    elif status == "recorded_build_identity":
        result["identity"] = _text(identity, "runtime_image_identity.identity")
    else:
        identity = _text(identity, "runtime_image_identity.identity")
        if not _IMAGE_DIGEST.fullmatch(identity):
            raise ValueError("immutable image identity must be sha256:<64-hex>")
        result["identity"] = identity
    if lifecycle == "confirmatory" and status != "immutable_digest":
        raise ValueError("confirmatory release requires immutable image identity")
    if lifecycle == "frozen_pilot" and status == "not_available":
        raise ValueError("frozen pilot release requires recorded image identity")
    return result


def _json_mapping(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or not value:
        raise ValueError(f"{field} must be a non-empty object")
    result = deepcopy(dict(value))
    # canonical_json_sha256 gives the definitive compatibility check and also
    # rejects NaN/infinite/non-JSON values.
    canonical_json_sha256(result)
    return result


def _validate_partition_evidence(partition: Any, evidence_class: Any) -> tuple[str, str]:
    partition = _text(partition, "partition")
    evidence_class = _text(evidence_class, "evidence_class")
    if partition not in PARTITIONS:
        raise ValueError("partition must be pilot or confirmatory")
    if evidence_class not in EVIDENCE_CLASSES:
        raise ValueError("evidence_class must be pilot or confirmatory")
    if partition != evidence_class:
        raise ValueError("partition and evidence_class must agree")
    return partition, evidence_class


def _validate_cell_family(value: Any) -> str:
    value = _text(value, "cell_plan_family")
    if value not in CELL_PLAN_FAMILIES:
        raise ValueError("cell_plan_family is unknown")
    return value


def _validate_inference_class(value: Any, family: str) -> str:
    expected = family_inference_class(family)
    if value is None:
        return expected
    inference_class = _text(value, "inference_class")
    if inference_class not in INFERENCE_CLASSES:
        raise ValueError("inference_class is unknown")
    if inference_class != expected:
        raise ValueError("inference_class does not match cell-plan family")
    return inference_class


def _selection_identity(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("selection_identity must be an object")
    return {
        "path": normalize_contract_path(value.get("path"), "selection_identity.path"),
        "sha256": _sha256(value.get("sha256"), "selection_identity.sha256"),
        "selection_identity_sha256": _sha256(
            value.get("selection_identity_sha256"),
            "selection_identity.selection_identity_sha256",
        ),
    }


def _validate_method_implementation_inventory(
    provenance: Mapping[str, Any],
) -> None:
    inventory = provenance.get("method_implementation_inventory")
    checksum = provenance.get("method_implementation_inventory_checksum")
    if inventory is None and checksum is None:
        return
    if not isinstance(inventory, Sequence) or isinstance(
        inventory, (str, bytes)
    ):
        raise ValueError("method implementation inventory must be a list")
    expected_methods = (
        "pact",
        "pact_no_prices",
        "pact_congestion_only",
        "pact_conflict_only",
        "pact_log_linear",
    )
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(inventory):
        if not isinstance(item, Mapping):
            raise ValueError("method implementation inventory item must be an object")
        method_id = _text(item.get("method_id"), f"inventory[{index}].method_id")
        factory = _text(item.get("factory"), f"inventory[{index}].factory")
        sources = item.get("sources")
        if not isinstance(sources, Sequence) or isinstance(sources, (str, bytes)):
            raise ValueError("method implementation inventory sources must be a list")
        normalized_sources = [
            {
                "path": normalize_contract_path(
                    source.get("path"), f"inventory[{index}].source.path"
                ),
                "sha256": _sha256(
                    source.get("sha256"), f"inventory[{index}].source.sha256"
                ),
            }
            for source in sources
            if isinstance(source, Mapping)
        ]
        if len(normalized_sources) != len(sources) or not normalized_sources:
            raise ValueError("method implementation inventory sources are invalid")
        descriptor = {
            "method_id": method_id,
            "factory": factory,
            "sources": normalized_sources,
        }
        implementation_sha256 = canonical_json_sha256(descriptor)
        if _sha256(
            item.get("implementation_sha256"),
            f"inventory[{index}].implementation_sha256",
        ) != implementation_sha256:
            raise ValueError("method implementation inventory identity mismatch")
        normalized.append(
            {**descriptor, "implementation_sha256": implementation_sha256}
        )
    if tuple(item["method_id"] for item in normalized) != expected_methods:
        raise ValueError("method implementation inventory has wrong method set or order")
    if _sha256(
        checksum, "method_implementation_inventory_checksum"
    ) != canonical_json_sha256(normalized):
        raise ValueError("method implementation inventory checksum mismatch")


def _cell_key_payloads(keys: Sequence[CellKey]) -> list[dict[str, Any]]:
    return sorted(
        [
            {
                "manifest_id": key.manifest_id,
                "method_id": key.method_id,
                "gamma": key.gamma,
                "seed_slot": key.seed_slot,
                "repetition_index": key.repetition_index,
            }
            for key in keys
        ],
        key=lambda item: (
            item["manifest_id"],
            item["method_id"],
            item["gamma"],
            str(item["seed_slot"]),
            -1 if item["repetition_index"] is None else item["repetition_index"],
        ),
    )


def canonical_cell_key_payloads(keys: Sequence[CellKey]) -> list[dict[str, Any]]:
    """Return the one canonical JSON representation of registered cells."""

    return _cell_key_payloads(tuple(keys))


def contract_json_bytes(payload: Mapping[str, Any]) -> bytes:
    """Serialize a contract document deterministically for storage."""

    return json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        indent=2,
    ).encode("utf-8") + b"\n"


def parse_cell_keys(value: Any) -> tuple[CellKey, ...]:
    """Parse the canonical serialized representation of cell identities."""

    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ValueError("cell_keys must be an array")
    if not value:
        raise ValueError("cell identity is required")
    keys = tuple(
        CellKey(
            manifest_id=item.get("manifest_id"),
            method_id=item.get("method_id"),
            gamma=item.get("gamma"),
            seed_slot=item.get("seed_slot"),
            repetition_index=item.get("repetition_index"),
        )
        for item in value
        if isinstance(item, Mapping)
    )
    if len(keys) != len(value):
        raise ValueError("cell_keys must contain objects")
    reject_duplicate_cell_keys(keys)
    return keys


def canonical_release_checksum_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact release payload covered by ``release_checksum``."""

    result = deepcopy(dict(payload))
    result.pop("release_checksum", None)
    return result


def canonical_lock_checksum_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact lock payload covered by ``lock_checksum``."""

    result = deepcopy(dict(payload))
    result.pop("lock_checksum", None)
    return result


_PROTOCOL_CONTROL_FIELDS = (
    "protocol_version",
    "seed_namespace",
    "seed_slots",
    "repetitions",
    "activation_order_policy",
    "tie_breaking_policy",
    "primary_gamma",
    "gamma_sweep",
    "primary_methods",
    "ablation_methods",
    "ilp",
    "analysis",
)


def _resolve_approved_protocol(
    protocol_source: str | Path | RuntimeProtocol,
) -> RuntimeProtocol:
    """Resolve protocol authority through the canonical loader and approval gate."""

    if isinstance(protocol_source, RuntimeProtocol):
        protocol = protocol_source
    elif isinstance(protocol_source, (str, Path)):
        protocol = load_runtime_protocol(protocol_source)
    else:
        raise TypeError(
            "active-v5 protocol_source must be a protocol path or RuntimeProtocol"
        )
    require_approved_runtime_protocol(protocol)
    return protocol


def derive_protocol_controls(protocol: RuntimeProtocol) -> dict[str, Any]:
    """Project deterministic controls from the approved protocol object.

    This is a projection, not a second protocol parser.  ``RuntimeProtocol``
    validation remains owned by ``coordination.protocol``; this helper merely
    copies the already-validated controls into the release audit document.
    """

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("derive_protocol_controls requires RuntimeProtocol")
    require_approved_runtime_protocol(protocol)

    def copy_json(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {str(key): copy_json(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [copy_json(item) for item in value]
        return value

    projected: dict[str, Any] = {}
    for field in _PROTOCOL_CONTROL_FIELDS:
        value = getattr(protocol, field)
        projected[field] = copy_json(value)
    _json_mapping(projected, "derived deterministic_protocol_controls")
    return projected


def _protocol_identity(protocol: RuntimeProtocol) -> dict[str, str]:
    return {
        "version": protocol.protocol_version,
        "sha256": protocol.checksum,
    }


def _validate_release_payload(
    payload: Mapping[str, Any],
    *,
    require_checksum: bool,
    protocol_source: str | Path | RuntimeProtocol,
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("release descriptor must be an object")
    result = deepcopy(dict(payload))
    if result.get("schema") != ACTIVE_RELEASE_SCHEMA:
        raise ValueError(f"release descriptor schema must be {ACTIVE_RELEASE_SCHEMA}")
    release_id = _text(result.get("release_id"), "release_id")
    namespace = _text(result.get("release_namespace"), "release_namespace")
    lifecycle = _text(result.get("release_lifecycle"), "release_lifecycle")
    if lifecycle not in RELEASE_LIFECYCLES:
        raise ValueError("release_lifecycle is unknown")
    protocol = _identity(result.get("protocol"), "protocol", version=True)
    if protocol["version"] != ACTIVE_PROTOCOL_VERSION:
        raise ValueError("active release must bind runtime-confirmatory-v5")
    approved_protocol_object = _resolve_approved_protocol(protocol_source)
    approved_protocol = _protocol_identity(approved_protocol_object)
    if protocol["version"] != approved_protocol["version"] or protocol["sha256"] != approved_protocol["sha256"]:
        raise ValueError("release protocol identity does not match approved protocol")
    index = _identity(result.get("manifest_index"), "manifest_index")
    partition, evidence_class = _validate_partition_evidence(
        result.get("partition"), result.get("evidence_class")
    )
    lock_reference = _lock_reference(result.get("cell_plan_lock"))
    cell_plan_id = _text(result.get("cell_plan_id"), "cell_plan_id")
    cell_plan_family = _validate_cell_family(result.get("cell_plan_family"))
    cell_plan_checksum = _sha256(result.get("cell_plan_checksum"), "cell_plan_checksum")
    inference_was_bound = "inference_class" in result
    inference_class = _validate_inference_class(
        result.get("inference_class"), cell_plan_family
    )
    result_schema_version = _text(
        result.get("result_schema_version"), "result_schema_version"
    )
    controls = _json_mapping(
        result.get("deterministic_protocol_controls"),
        "deterministic_protocol_controls",
    )
    derived_controls = derive_protocol_controls(approved_protocol_object)
    if canonical_json_sha256(controls) != canonical_json_sha256(derived_controls):
        raise ValueError("release protocol controls do not match approved protocol controls")
    source_metadata = result.get("source_metadata")
    if not isinstance(source_metadata, Mapping):
        raise ValueError("source_metadata must be an object")
    from .release_index import validate_active_v5_source_metadata

    source_metadata = validate_active_v5_source_metadata(
        source_metadata,
        protocol_version=approved_protocol["version"],
        protocol_checksum=approved_protocol["sha256"],
        partition=partition,
        evidence_class=evidence_class,
    )
    image = _image_identity(result.get("runtime_image"), lifecycle)
    result.update(
        {
            "schema": ACTIVE_RELEASE_SCHEMA,
            "release_id": release_id,
            "release_namespace": namespace,
            "release_lifecycle": lifecycle,
            "protocol": protocol,
            "manifest_index": index,
            "partition": partition,
            "evidence_class": evidence_class,
            "cell_plan_lock": lock_reference,
            "cell_plan_id": cell_plan_id,
            "cell_plan_family": cell_plan_family,
            "cell_plan_checksum": cell_plan_checksum,
            "result_schema_version": result_schema_version,
            "deterministic_protocol_controls": controls,
            "source_metadata": source_metadata,
            "runtime_image": image,
        }
    )
    if inference_was_bound:
        result["inference_class"] = inference_class
    checksum = canonical_json_sha256(canonical_release_checksum_payload(result))
    supplied = result.get("release_checksum")
    if require_checksum:
        if supplied is None:
            raise ValueError("release_checksum is required")
        if _sha256(supplied, "release_checksum") != checksum:
            raise ValueError("release_checksum does not match canonical payload")
    result["release_checksum"] = checksum
    if inference_was_bound:
        result["inference_class"] = inference_class
    return result


def build_release_descriptor(
    *,
    release_id: str,
    release_namespace: str,
    lifecycle: str,
    protocol_identity: Mapping[str, Any],
    manifest_index_identity: Mapping[str, Any],
    partition: str,
    evidence_class: str,
    cell_plan_lock_reference: Mapping[str, Any],
    cell_plan_id: str,
    cell_plan_family: str,
    cell_plan_checksum: str,
    result_schema_version: str,
    protocol_source: str | Path | RuntimeProtocol,
    source_metadata: Mapping[str, Any],
    deterministic_controls: Mapping[str, Any] | None,
    runtime_image_identity: Mapping[str, Any],
    inference_class: str | None = None,
) -> dict[str, Any]:
    approved_protocol_object = _resolve_approved_protocol(protocol_source)
    derived_controls = derive_protocol_controls(approved_protocol_object)
    if deterministic_controls is not None and (
        canonical_json_sha256(deterministic_controls)
        != canonical_json_sha256(derived_controls)
    ):
        raise ValueError("release protocol controls do not match approved protocol controls")
    protocol = dict(protocol_identity)
    approved_protocol = _protocol_identity(approved_protocol_object)
    if protocol.get("version") != approved_protocol["version"] or protocol.get("sha256") != approved_protocol["sha256"]:
        raise ValueError("release protocol identity does not match approved protocol")
    normalized_inference = _validate_inference_class(
        inference_class, cell_plan_family
    )
    payload = {
        "schema": ACTIVE_RELEASE_SCHEMA,
        "release_id": release_id,
        "release_namespace": release_namespace,
        "release_lifecycle": lifecycle,
        "protocol": protocol,
        "manifest_index": dict(manifest_index_identity),
        "partition": partition,
        "evidence_class": evidence_class,
        "cell_plan_lock": dict(cell_plan_lock_reference),
        "cell_plan_id": cell_plan_id,
        "cell_plan_family": cell_plan_family,
        "inference_class": normalized_inference,
        "cell_plan_checksum": cell_plan_checksum,
        "result_schema_version": result_schema_version,
        "deterministic_protocol_controls": derived_controls,
        "source_metadata": dict(source_metadata),
        "runtime_image": dict(runtime_image_identity),
    }
    return _validate_release_payload(
        payload, require_checksum=False, protocol_source=protocol_source
    )


def validate_release_descriptor(
    payload: Mapping[str, Any],
    *,
    protocol_source: str | Path | RuntimeProtocol,
) -> dict[str, Any]:
    return _validate_release_payload(
        payload, require_checksum=True, protocol_source=protocol_source
    )


def _validate_lock_payload(payload: Mapping[str, Any], *, require_checksum: bool) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("cell-plan lock must be an object")
    result = deepcopy(dict(payload))
    if result.get("schema") != CELL_PLAN_LOCK_V2_SCHEMA:
        raise ValueError(f"cell-plan lock schema must be {CELL_PLAN_LOCK_V2_SCHEMA}")
    if result.get("lock_version") != 2:
        raise ValueError("cell-plan lock v2 requires lock_version 2")
    release = result.get("release")
    if not isinstance(release, Mapping):
        raise ValueError("release must be an object")
    release_id = _text(release.get("id"), "release.id")
    namespace = _text(release.get("namespace"), "release.namespace")
    protocol = _identity(result.get("protocol"), "protocol", version=True)
    if protocol["version"] != ACTIVE_PROTOCOL_VERSION:
        raise ValueError("active v2 lock must bind runtime-confirmatory-v5")
    index = _identity(result.get("manifest_index"), "manifest_index")
    partition, evidence_class = _validate_partition_evidence(
        result.get("partition"), result.get("evidence_class")
    )
    release_index_path = normalize_contract_path(
        release.get("manifest_index_path"), "release.manifest_index_path"
    )
    release_index_sha256 = _sha256(
        release.get("manifest_index_sha256"), "release.manifest_index_sha256"
    )
    release_partition, release_evidence = _validate_partition_evidence(
        release.get("manifest_partition"), release.get("evidence_class")
    )
    if (
        release_index_path != index["path"]
        or release_index_sha256 != index["sha256"]
        or release_partition != partition
        or release_evidence != evidence_class
    ):
        raise ValueError("release binding does not match lock identity")
    cell_plan = result.get("cell_plan")
    if not isinstance(cell_plan, Mapping):
        raise ValueError("cell_plan must be an object")
    cell_plan_id = _text(cell_plan.get("cell_plan_id"), "cell_plan.cell_plan_id")
    family = _validate_cell_family(cell_plan.get("cell_plan_family"))
    inference_was_bound = "inference_class" in result
    inference_class = _validate_inference_class(result.get("inference_class"), family)
    keys = parse_cell_keys(cell_plan.get("cell_keys"))
    expected_plan_checksum = CellPlanLock.checksum_for(keys)
    plan_checksum = _sha256(
        cell_plan.get("cell_plan_checksum"), "cell_plan.cell_plan_checksum"
    )
    if plan_checksum != expected_plan_checksum:
        raise ValueError("cell_plan_checksum does not match canonical cell keys")
    if cell_plan.get("cell_count") != len(keys):
        raise ValueError("cell_plan.cell_count does not match cell_keys")
    provenance = cell_plan.get("provenance")
    if not isinstance(provenance, Mapping):
        raise ValueError("cell_plan.provenance must be an object")
    for field in _REQUIRED_PROVENANCE:
        if field not in provenance:
            raise ValueError(f"cell_plan.provenance missing {field}")
    for field in (
        "bundle_checksum",
        "manifest_list_checksum",
        "parameters_checksum",
        "parameters_file_checksum",
        "method_registry_checksum",
        "repo_tree_sha256",
    ):
        _sha256(provenance[field], f"cell_plan.provenance.{field}")
    for field in (
        "execution_revision",
        "bundle_generation_revision",
        "analysis_revision",
        "trace_schema_version",
    ):
        _text(provenance[field], f"cell_plan.provenance.{field}")
    from .release_index import validate_active_v5_source_metadata

    source_metadata = provenance["source_metadata"]
    if not isinstance(source_metadata, Mapping):
        raise ValueError("cell_plan.provenance.source_metadata must be an object")
    source_metadata = validate_active_v5_source_metadata(
        source_metadata,
        protocol_version=protocol["version"],
        protocol_checksum=protocol["sha256"],
        partition=partition,
        evidence_class=evidence_class,
    )
    if provenance.get("enumeration") != "registered_protocol_cells":
        raise ValueError("cell_plan.provenance.enumeration must be registered_protocol_cells")
    if provenance.get("protocol_checksum") != protocol["sha256"]:
        raise ValueError("cell-plan protocol provenance mismatch")
    if provenance.get("manifest_index_checksum") != index["sha256"]:
        raise ValueError("cell-plan manifest-index provenance mismatch")
    if provenance.get("partition") != partition:
        raise ValueError("cell-plan partition provenance mismatch")
    if provenance.get("evidence_class") != evidence_class:
        raise ValueError("cell-plan evidence provenance mismatch")
    provenance_inference = _validate_inference_class(
        provenance.get("inference_class"), family
    )
    if provenance_inference != inference_class:
        raise ValueError("cell-plan inference provenance mismatch")
    selection = provenance.get("selection_identity")
    if family in {
        LOG_LINEAR_EXPLORATORY_FAMILY,
        ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    }:
        provenance = deepcopy(dict(provenance))
        provenance["selection_identity"] = _selection_identity(selection)
    elif selection is not None:
        raise ValueError("selection identity is valid only for a selected exploratory family")
    if family == ESTABLISHED_BASELINE_EXPLORATORY_FAMILY:
        validate_established_baseline_extension_contract(
            provenance.get("extension_contract")
        )
    elif provenance.get("extension_contract") is not None:
        raise ValueError(
            "extension contract is valid only for established-baseline exploratory"
        )
    _validate_method_implementation_inventory(provenance)
    image = _image_identity(result.get("runtime_image"), "confirmatory" if evidence_class == "confirmatory" else "development_rehearsal")
    normalized_cell_plan = deepcopy(dict(cell_plan))
    normalized_cell_plan.update(
        {
            "cell_plan_id": cell_plan_id,
            "cell_plan_family": family,
            "cell_count": len(keys),
            "cell_keys": _cell_key_payloads(keys),
            "cell_plan_checksum": plan_checksum,
            "provenance": deepcopy(dict(provenance)),
        }
    )
    result.update(
        {
            "schema": CELL_PLAN_LOCK_V2_SCHEMA,
            "lock_version": 2,
            "release": {
                "id": release_id,
                "namespace": namespace,
                "manifest_partition": partition,
                "manifest_index_path": index["path"],
                "manifest_index_sha256": index["sha256"],
                "evidence_class": evidence_class,
            },
            "protocol": protocol,
            "manifest_index": index,
            "partition": partition,
            "evidence_class": evidence_class,
            "cell_plan": normalized_cell_plan,
            "runtime_image": image,
        }
    )
    if inference_was_bound:
        result["inference_class"] = inference_class
    checksum = canonical_json_sha256(canonical_lock_checksum_payload(result))
    supplied = result.get("lock_checksum")
    if require_checksum:
        if supplied is None:
            raise ValueError("lock_checksum is required")
        if _sha256(supplied, "lock_checksum") != checksum:
            raise ValueError("lock_checksum does not match canonical payload")
    result["lock_checksum"] = checksum
    if inference_was_bound:
        result["inference_class"] = inference_class
    return result


def build_cell_plan_lock_v2(
    *,
    release_id: str,
    release_namespace: str,
    protocol_identity: Mapping[str, Any],
    manifest_index_identity: Mapping[str, Any],
    partition: str,
    evidence_class: str,
    cell_plan_id: str,
    cell_plan_family: str,
    cell_keys: Sequence[CellKey],
    cell_plan_provenance: Mapping[str, Any],
    source_metadata: Mapping[str, Any],
    runtime_image_identity: Mapping[str, Any],
    inference_class: str | None = None,
) -> dict[str, Any]:
    protocol = _identity(protocol_identity, "protocol", version=True)
    index = _identity(manifest_index_identity, "manifest_index")
    partition, evidence_class = _validate_partition_evidence(partition, evidence_class)
    keys = reject_duplicate_cell_keys(tuple(cell_keys))
    family = _validate_cell_family(cell_plan_family)
    normalized_inference = _validate_inference_class(inference_class, family)
    gamma_values = {key.gamma for key in keys}
    if family in SINGLE_GAMMA_FAMILIES and len(gamma_values) != 1:
        raise ValueError(f"{family} must contain exactly one gamma")
    provenance = _json_mapping(cell_plan_provenance, "cell_plan_provenance")
    from .release_index import validate_active_v5_source_metadata

    source_metadata = validate_active_v5_source_metadata(
        source_metadata,
        protocol_version=protocol["version"],
        protocol_checksum=protocol["sha256"],
        partition=partition,
        evidence_class=evidence_class,
    )
    provenance["source_metadata"] = source_metadata
    provenance.update(
        {
            "enumeration": "registered_protocol_cells",
            "protocol_checksum": protocol["sha256"],
            "manifest_index_checksum": index["sha256"],
            "partition": partition,
            "evidence_class": evidence_class,
            "inference_class": normalized_inference,
        }
    )
    selection = provenance.get("selection_identity")
    if family in {
        LOG_LINEAR_EXPLORATORY_FAMILY,
        ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    }:
        provenance["selection_identity"] = _selection_identity(selection)
    elif selection is not None:
        raise ValueError("selection identity is valid only for a selected exploratory family")
    payload = {
        "schema": CELL_PLAN_LOCK_V2_SCHEMA,
        "lock_version": 2,
        "release": {
            "id": _text(release_id, "release_id"),
            "namespace": _text(release_namespace, "release_namespace"),
            "manifest_partition": partition,
            "manifest_index_path": index["path"],
            "manifest_index_sha256": index["sha256"],
            "evidence_class": evidence_class,
        },
        "protocol": protocol,
        "manifest_index": index,
        "partition": partition,
        "evidence_class": evidence_class,
        "inference_class": normalized_inference,
        "cell_plan": {
            "cell_plan_id": _text(cell_plan_id, "cell_plan_id"),
            "cell_plan_family": family,
            "cell_count": len(keys),
            "cell_keys": _cell_key_payloads(keys),
            "cell_plan_checksum": CellPlanLock.checksum_for(keys),
            "provenance": provenance,
        },
        "runtime_image": dict(runtime_image_identity),
    }
    return _validate_lock_payload(payload, require_checksum=False)


def validate_cell_plan_lock_v2(payload: Mapping[str, Any]) -> dict[str, Any]:
    return _validate_lock_payload(payload, require_checksum=True)


def validate_release_lock_pair(
    release_payload: Mapping[str, Any],
    lock_payload: Mapping[str, Any],
    *,
    protocol_source: str | Path | RuntimeProtocol,
) -> tuple[dict[str, Any], dict[str, Any]]:
    release = validate_release_descriptor(
        release_payload, protocol_source=protocol_source
    )
    lock = validate_cell_plan_lock_v2(lock_payload)
    if release["release_id"] != lock["release"]["id"] or release["release_namespace"] != lock["release"]["namespace"]:
        raise ValueError("release identity does not match lock")
    if release["protocol"] != lock["protocol"]:
        raise ValueError("release protocol identity does not match lock")
    if release["manifest_index"] != lock["manifest_index"]:
        raise ValueError("release manifest-index identity does not match lock")
    if release["partition"] != lock["partition"] or release["evidence_class"] != lock["evidence_class"]:
        raise ValueError("release partition/evidence identity does not match lock")
    release_inference = release.get(
        "inference_class",
        family_inference_class(release["cell_plan_family"]),
    )
    lock_inference = lock.get(
        "inference_class",
        family_inference_class(lock["cell_plan"]["cell_plan_family"]),
    )
    if release_inference != lock_inference:
        raise ValueError("release inference identity does not match lock")
    if release["cell_plan_id"] != lock["cell_plan"]["cell_plan_id"] or release["cell_plan_family"] != lock["cell_plan"]["cell_plan_family"] or release["cell_plan_checksum"] != lock["cell_plan"]["cell_plan_checksum"]:
        raise ValueError("release cell-plan identity does not match lock")
    reference = release["cell_plan_lock"]
    if reference["sha256"] != lock["lock_checksum"]:
        raise ValueError("release lock reference does not match lock checksum")
    return release, lock


@dataclass(frozen=True, slots=True)
class ReleaseDescriptor:
    """Validated immutable view of an active v5 release descriptor."""

    payload: Mapping[str, Any]
    protocol_source: str | Path | RuntimeProtocol

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "payload",
            validate_release_descriptor(
                self.payload, protocol_source=self.protocol_source
            ),
        )

    @property
    def checksum(self) -> str:
        return self.payload["release_checksum"]

    @classmethod
    def from_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        protocol_source: str | Path | RuntimeProtocol,
    ) -> "ReleaseDescriptor":
        return cls(payload, protocol_source)


@dataclass(frozen=True, slots=True)
class CellPlanLockV2:
    """Validated immutable view of an active v5 cell-plan lock."""

    payload: Mapping[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, "payload", validate_cell_plan_lock_v2(self.payload))

    @property
    def checksum(self) -> str:
        return self.payload["lock_checksum"]

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "CellPlanLockV2":
        return cls(payload)
