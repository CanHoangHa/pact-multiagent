from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from pact_artifact.coordination.protocol import (
    load_runtime_protocol,
    require_approved_runtime_protocol,
)
from pact_artifact.coordination.provenance import CellKey, canonical_json_sha256
from pact_artifact.coordination.release_index import ACTIVE_SOURCE_SCHEMA
from pact_artifact.coordination.release_contract import (
    ACTIVE_RELEASE_SCHEMA,
    CELL_PLAN_LOCK_V2_SCHEMA,
    build_cell_plan_lock_v2,
    build_release_descriptor,
    canonical_lock_checksum_payload,
    canonical_release_checksum_payload,
    derive_protocol_controls,
    validate_cell_plan_lock_v2,
    validate_release_descriptor,
    validate_release_lock_pair,
)


APPROVED_PROTOCOL = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")


def _protocol() -> dict[str, str]:
    return {
        "path": "artifact/configs/runtime_protocol_v5.yaml",
        "version": APPROVED_PROTOCOL.protocol_version,
        "sha256": APPROVED_PROTOCOL.checksum,
    }


def _protocol_source():
    return APPROVED_PROTOCOL


def _protocol_mapping() -> dict[str, object]:
    def to_json(value):
        if isinstance(value, dict):
            return {key: to_json(item) for key, item in value.items()}
        if hasattr(value, "items"):
            return {key: to_json(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [to_json(item) for item in value]
        return value

    return {
        "protocol_version": APPROVED_PROTOCOL.protocol_version,
        "seed_namespace": APPROVED_PROTOCOL.seed_namespace,
        "seed_slots": list(APPROVED_PROTOCOL.seed_slots),
        "repetitions": APPROVED_PROTOCOL.repetitions,
        "activation_order_policy": APPROVED_PROTOCOL.activation_order_policy,
        "tie_breaking_policy": APPROVED_PROTOCOL.tie_breaking_policy,
        "primary_gamma": APPROVED_PROTOCOL.primary_gamma,
        "gamma_sweep": list(APPROVED_PROTOCOL.gamma_sweep),
        "primary_methods": list(APPROVED_PROTOCOL.primary_methods),
        "ablation_methods": list(APPROVED_PROTOCOL.ablation_methods),
        "ilp": to_json(APPROVED_PROTOCOL.ilp),
        "analysis": to_json(APPROVED_PROTOCOL.analysis),
        "protocol_checksum": APPROVED_PROTOCOL.checksum,
    }


def _source_metadata(*, partition: str = "pilot", evidence_class: str = "pilot") -> dict[str, str]:
    return {
        "schema": ACTIVE_SOURCE_SCHEMA,
        "manifest_index_schema": "pact.active-v5-manifest-index/v1",
        "protocol_version": APPROVED_PROTOCOL.protocol_version,
        "protocol_checksum": APPROVED_PROTOCOL.checksum,
        "partition": partition,
        "evidence_class": evidence_class,
        "lifecycle": "development_rehearsal",
        "eligibility": "active_v5",
    }


def _manifest_index() -> dict[str, str]:
    return {
        "path": "releases/v5/manifest_index.jsonl",
        "sha256": "b" * 64,
    }


def _keys() -> tuple[CellKey, ...]:
    return (CellKey("episode-1", "independent_choice", 1.0, 0, 0),)


def _cell_plan_provenance() -> dict[str, object]:
    return {
        "bundle_checksum": "c" * 64,
        "manifest_list_checksum": "d" * 64,
        "parameters_checksum": "e" * 64,
        "parameters_file_checksum": "f" * 64,
        "method_registry_checksum": "0" * 64,
        "execution_revision": "revision-1",
        "repo_tree_sha256": "1" * 64,
        "bundle_generation_revision": "bundle-1",
        "analysis_revision": "analysis-1",
        "trace_schema_version": "2.0.0",
    }


def _lock(**changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "release_id": "v5-rehearsal-001",
        "release_namespace": "pact-v5/rehearsal-001",
        "protocol_identity": _protocol(),
        "manifest_index_identity": _manifest_index(),
        "partition": "pilot",
        "evidence_class": "pilot",
        "cell_plan_id": "primary-episode-1",
        "cell_plan_family": "primary_gamma",
        "cell_keys": _keys(),
        "cell_plan_provenance": _cell_plan_provenance(),
        "runtime_image_identity": {"status": "not_available"},
    }
    values.update(changes)
    values.setdefault(
        "source_metadata",
        _source_metadata(
            partition=values["partition"],
            evidence_class=values["evidence_class"],
        ),
    )
    return build_cell_plan_lock_v2(**values)  # type: ignore[arg-type]


def _release(lock: dict[str, object], **changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "release_id": "v5-rehearsal-001",
        "release_namespace": "pact-v5/rehearsal-001",
        "lifecycle": "development_rehearsal",
        "protocol_identity": _protocol(),
        "manifest_index_identity": _manifest_index(),
        "partition": "pilot",
        "evidence_class": "pilot",
        "cell_plan_lock_reference": {
            "path": "releases/v5/primary.lock.json",
            "schema": CELL_PLAN_LOCK_V2_SCHEMA,
            "sha256": lock["lock_checksum"],
        },
        "cell_plan_id": "primary-episode-1",
        "cell_plan_family": "primary_gamma",
        "cell_plan_checksum": lock["cell_plan"]["cell_plan_checksum"],  # type: ignore[index]
        "result_schema_version": "pact.result/v5",
        "protocol_source": _protocol_source(),
        "deterministic_controls": derive_protocol_controls(_protocol_source()),
        "runtime_image_identity": {"status": "not_available"},
    }
    values.update(changes)
    values.setdefault(
        "source_metadata",
        _source_metadata(
            partition=values["partition"],
            evidence_class=values["evidence_class"],
        ),
    )
    return build_release_descriptor(**values)  # type: ignore[arg-type]


def test_release_descriptor_and_lock_are_byte_deterministic():
    first_lock = _lock()
    second_lock = _lock()
    assert first_lock == second_lock

    first_release = _release(first_lock)
    second_release = _release(second_lock)
    assert first_release == second_release


@pytest.mark.parametrize(
    "family", ("primary_ablation_core", "log_linear_exploratory")
)
def test_v2_lock_accepts_production_ablation_families(family):
    provenance = _cell_plan_provenance()
    if family == "log_linear_exploratory":
        provenance["selection_identity"] = {
            "path": "selection/selection_lock.json",
            "sha256": "8" * 64,
            "selection_identity_sha256": "9" * 64,
        }
    lock = _lock(cell_plan_family=family, cell_plan_provenance=provenance)

    assert lock["cell_plan"]["cell_plan_family"] == family
    assert validate_cell_plan_lock_v2(lock)["cell_plan"]["cell_plan_family"] == family


@pytest.mark.parametrize(
    "field,change",
    [
        ("protocol_identity", {"path": "artifact/configs/other.yaml"}),
        ("manifest_index_identity", {"path": "releases/v5/other.jsonl"}),
        ("partition", "confirmatory"),
        ("evidence_class", "confirmatory"),
        ("release_namespace", "pact-v5/other"),
    ],
)
def test_identity_inputs_change_the_release_and_lock_checksum(field, change):
    original_lock = _lock()
    original_release = _release(original_lock)
    lock_changes = {field: change}
    if field in {"protocol_identity", "manifest_index_identity"}:
        lock_changes[field] = {
            **(_protocol() if field == "protocol_identity" else _manifest_index()),
            **change,
        }
    if field in {"partition", "evidence_class"}:
        lock_changes["partition"] = change
        lock_changes["evidence_class"] = change
        lock_changes["runtime_image_identity"] = {
            "status": "immutable_digest",
            "identity": "sha256:" + "2" * 64,
        }
    changed_lock = _lock(**lock_changes)
    assert changed_lock["lock_checksum"] != original_lock["lock_checksum"]

    release_changes = {field: change}
    if field in {"protocol_identity", "manifest_index_identity"}:
        release_changes[field] = {
            **(_protocol() if field == "protocol_identity" else _manifest_index()),
            **change,
        }
    if field in {"partition", "evidence_class"}:
        release_changes["partition"] = change
        release_changes["evidence_class"] = change
    changed_release = _release(changed_lock, **release_changes)
    assert changed_release["release_checksum"] != original_release["release_checksum"]


def test_lock_checksum_payload_excludes_its_own_checksum():
    lock = _lock()
    payload = canonical_lock_checksum_payload(lock)
    assert "lock_checksum" not in payload
    assert lock["lock_checksum"] == canonical_json_sha256(payload)

    release = _release(lock)
    release_payload = canonical_release_checksum_payload(release)
    assert "release_checksum" not in release_payload
    assert release["release_checksum"] == canonical_json_sha256(release_payload)


@pytest.mark.parametrize(
    "builder,field",
    [
        (_lock, "release_id"),
        (_lock, "protocol_identity"),
        (_lock, "manifest_index_identity"),
        (_lock, "partition"),
        (_lock, "evidence_class"),
    ],
)
def test_missing_required_v2_fields_fail_closed(builder, field):
    payload = builder()
    nested_field = {
        "release_id": ("release", "id"),
        "protocol_identity": ("protocol",),
        "manifest_index_identity": ("manifest_index",),
        "partition": ("partition",),
        "evidence_class": ("evidence_class",),
    }[field]
    target = payload
    for part in nested_field[:-1]:
        target = target[part]
    target.pop(nested_field[-1])
    expected_error = {
        "release_id": "release.id",
        "protocol_identity": "protocol",
        "manifest_index_identity": "manifest_index",
        "partition": "partition",
        "evidence_class": "evidence_class",
    }[field]
    with pytest.raises(ValueError, match=expected_error):
        validate_cell_plan_lock_v2(payload)


def test_unknown_schema_version_fails_closed():
    lock = _lock()
    lock["schema"] = "pact.cell-plan-lock/v99"
    with pytest.raises(ValueError, match="schema"):
        validate_cell_plan_lock_v2(lock)


def test_v1_lock_cannot_satisfy_active_v5_validation():
    legacy = _lock()
    legacy["schema"] = "pact.cell-plan-lock/v1"
    legacy["lock_version"] = 1
    with pytest.raises(ValueError, match="v2"):
        validate_cell_plan_lock_v2(legacy)


def test_release_and_lock_bind_one_another_without_checksum_recursion():
    lock = _lock()
    release = _release(lock)
    validate_release_lock_pair(release, lock, protocol_source=_protocol_source())

    changed_release = deepcopy(release)
    changed_release["release_namespace"] = "pact-v5/changed"
    changed_release["release_checksum"] = canonical_json_sha256(
        canonical_release_checksum_payload(changed_release)
    )
    with pytest.raises(ValueError, match="release identity"):
        validate_release_lock_pair(
            changed_release, lock, protocol_source=_protocol_source()
        )


def test_historical_source_metadata_is_not_silently_promoted():
    lock = _lock()
    with pytest.raises(ValueError, match="active-v5"):
        _release(
            lock,
            release_id="pilot-v9-alias",
            release_namespace="renamed-source",
            source_metadata={
                "schema": "pact.pilot-data-compile/v1",
                "protocol_version": "runtime-confirmatory-v4",
                "freeze_status": "FROZEN",
            },
        )


def test_name_does_not_authorize_or_deny_a_source():
    lock = _lock()
    for name in ("pilot-v9", "pilot_manifests_v9", "neutral-v5-source"):
        release = _release(lock, release_id=name, release_namespace=name)
        assert release["release_id"] == name


def test_protocol_controls_are_derived_and_caller_assertions_must_match():
    lock = _lock()
    controls = derive_protocol_controls(_protocol_source())
    controls["primary_gamma"] = 999
    with pytest.raises(ValueError, match="protocol controls"):
        _release(lock, deterministic_controls=controls)


@pytest.mark.parametrize(
    "field,value",
    [
        ("primary_gamma", 999),
        ("seed_slots", [0]),
        ("repetitions", 1),
        ("cell_policy", "caller_supplied"),
        ("threads", 99),
    ],
)
def test_protocol_control_projection_rejects_mutation(field, value):
    lock = _lock()
    controls = derive_protocol_controls(_protocol_source())
    if field in {"cell_policy", "threads"}:
        controls["ilp"][field] = value
    else:
        controls[field] = value
    with pytest.raises(ValueError, match="protocol controls"):
        _release(lock, deterministic_controls=controls)


@pytest.mark.parametrize(
    "field,value",
    [
        ("primary_gamma", 999),
        ("gamma_sweep", [999]),
        ("seed_slots", [99]),
        ("repetitions", 999),
        ("ilp", {"cell_policy": "caller_supplied"}),
    ],
)
def test_caller_forged_protocol_mapping_cannot_authorize_controls(field, value):
    lock = _lock()
    forged = _protocol_mapping()
    if field == "ilp":
        forged["ilp"].update(value)  # type: ignore[union-attr]
    else:
        forged[field] = value
    forged_controls = {
        key: value.copy() if isinstance(value, dict) else list(value) if isinstance(value, list) else value
        for key, value in forged.items()
        if key != "protocol_checksum"
    }
    with pytest.raises(
        (TypeError, ValueError), match="protocol|approved|RuntimeProtocol|canonical"
    ):
        _release(
            lock,
            protocol_source=forged,
            deterministic_controls=forged_controls,
        )


def test_genuine_checksum_claim_does_not_override_mutated_protocol_content():
    lock = _lock()
    forged = _protocol_mapping()
    forged["primary_gamma"] = 999
    forged_controls = {
        key: value.copy() if isinstance(value, dict) else list(value) if isinstance(value, list) else value
        for key, value in forged.items()
        if key != "protocol_checksum"
    }
    with pytest.raises(
        (TypeError, ValueError), match="protocol|approved|RuntimeProtocol|canonical"
    ):
        _release(
            lock,
            protocol_source=forged,
            deterministic_controls=forged_controls,
        )


def test_mutated_runtime_protocol_object_is_rejected_by_approval_boundary():
    forged = replace(APPROVED_PROTOCOL, seed_namespace="caller-forged")
    with pytest.raises(ValueError, match="approved"):
        require_approved_runtime_protocol(forged)


def test_repository_protocol_path_is_loaded_and_approved():
    lock = _lock()
    release = _release(
        lock,
        protocol_source="artifact/configs/runtime_protocol_v5.yaml",
    )
    assert release["protocol"]["version"] == "runtime-confirmatory-v5"


def test_approved_protocol_projection_is_deterministic():
    first = derive_protocol_controls(APPROVED_PROTOCOL)
    second = derive_protocol_controls(
        load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    )
    assert first == second


def test_control_projection_rejects_mapping_authority_directly():
    with pytest.raises(TypeError, match="RuntimeProtocol"):
        derive_protocol_controls(_protocol_mapping())


@pytest.mark.parametrize(
    "lifecycle,image",
    [
        ("confirmatory", {"status": "not_available"}),
        ("confirmatory", {"status": "recorded_build_identity", "identity": "build-1"}),
    ],
)
def test_confirmatory_release_requires_immutable_image_identity(lifecycle, image):
    lock = _lock(
        partition="confirmatory",
        evidence_class="confirmatory",
        runtime_image_identity={
            "status": "immutable_digest",
            "identity": "sha256:" + "2" * 64,
        },
    )
    with pytest.raises(ValueError, match="immutable"):
        _release(
            lock,
            lifecycle=lifecycle,
            partition="confirmatory",
            evidence_class="confirmatory",
            runtime_image_identity=image,
        )


def test_validation_accepts_development_release_with_explicit_unavailable_image():
    lock = _lock()
    release = _release(lock)
    assert validate_cell_plan_lock_v2(lock)["schema"] == CELL_PLAN_LOCK_V2_SCHEMA
    assert validate_release_descriptor(
        release, protocol_source=_protocol_source()
    )["schema"] == ACTIVE_RELEASE_SCHEMA
