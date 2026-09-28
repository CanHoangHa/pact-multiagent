"""Frozen contract for the stratified established-baseline extension."""

from __future__ import annotations

from typing import Any, Mapping

from .provenance import canonical_json_sha256


ESTABLISHED_BASELINE_EXTENSION_SCHEMA = (
    "pact.established-baseline-exploratory-contract/v1"
)
ESTABLISHED_BASELINE_EXTENSION_METHODS = ("pact", "alns", "dgls")
ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES = {
    "alns": "b069733e8013f1ae444d8a987de43b7280b6bda82362f6463075f743859e37dd",
    "dgls": "be9c81d44ca0dc8a6daee2a9cdae1e2c7e2ebd04aa281fa332568ab8b15fde64",
}
ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS = (0, 2, 4)
ESTABLISHED_BASELINE_EXTENSION_REPETITIONS = (0, 1)
ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256 = (
    "d26aa7bf25115382b845c0f007ff32388ea3a3a491773f60c62b8d5cbe83119b"
)
ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256 = (
    "b75d75a85f6186b05ad801b7c60d659c913070a37f48e37ab8fc9b7ab785cb26"
)


def build_established_baseline_extension_contract(
    *,
    manifest_count: int,
    gamma: float,
    method_registry_sha256: Mapping[str, str],
) -> dict[str, Any]:
    if not isinstance(manifest_count, int) or manifest_count < 1:
        raise ValueError("extension manifest_count must be positive")
    gamma = float(gamma)
    controls = [
        {
            "gamma": gamma,
            "seed_slot": seed_slot,
            "repetition_index": repetition,
        }
        for seed_slot in ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS
        for repetition in ESTABLISHED_BASELINE_EXTENSION_REPETITIONS
    ]
    payload: dict[str, Any] = {
        "schema": ESTABLISHED_BASELINE_EXTENSION_SCHEMA,
        "classification": "stratified_exploratory_established_baseline_extension",
        "methods": list(ESTABLISHED_BASELINE_EXTENSION_METHODS),
        "method_config_sha256": dict(
            sorted(ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES.items())
        ),
        "method_registry_sha256": dict(sorted(method_registry_sha256.items())),
        "controls": controls,
        "manifest_count": manifest_count,
        "expected_cell_count": (
            manifest_count * len(controls) * len(ESTABLISHED_BASELINE_EXTENSION_METHODS)
        ),
        "missingness": "fail_on_any_missing_paired_cell_no_imputation",
        "analysis_unit": "repository",
    }
    payload["contract_sha256"] = canonical_json_sha256(payload)
    return payload


def validate_established_baseline_extension_contract(
    value: Any,
    *,
    manifest_count: int | None = None,
    gamma: float | None = None,
    method_registry_sha256: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("established-baseline extension contract is required")
    result = dict(value)
    supplied_checksum = result.pop("contract_sha256", None)
    if supplied_checksum != canonical_json_sha256(result):
        raise ValueError("established-baseline extension contract checksum mismatch")
    if result.get("schema") != ESTABLISHED_BASELINE_EXTENSION_SCHEMA:
        raise ValueError("unknown established-baseline extension contract schema")
    if tuple(result.get("methods", ())) != ESTABLISHED_BASELINE_EXTENSION_METHODS:
        raise ValueError("established-baseline extension methods are not frozen")
    if result.get("method_config_sha256") != dict(
        sorted(ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES.items())
    ):
        raise ValueError("established-baseline extension config hashes are not frozen")
    registries = result.get("method_registry_sha256")
    if not isinstance(registries, Mapping) or set(registries) != {"alns", "dgls"}:
        raise ValueError("established-baseline extension registry hashes are invalid")
    if any(
        not isinstance(checksum, str)
        or len(checksum) != 64
        or checksum.lower() != checksum
        or any(character not in "0123456789abcdef" for character in checksum)
        for checksum in registries.values()
    ):
        raise ValueError("established-baseline extension registry hash is invalid")
    if method_registry_sha256 is not None and dict(registries) != dict(
        sorted(method_registry_sha256.items())
    ):
        raise ValueError("established-baseline extension registry identity mismatch")
    observed_manifest_count = result.get("manifest_count")
    if not isinstance(observed_manifest_count, int) or observed_manifest_count < 1:
        raise ValueError("established-baseline extension manifest_count is invalid")
    controls = result.get("controls")
    expected_controls = build_established_baseline_extension_contract(
        manifest_count=observed_manifest_count,
        gamma=(
            float(gamma)
            if gamma is not None
            else float(controls[0]["gamma"])
            if isinstance(controls, list) and controls
            else 0.0
        ),
        method_registry_sha256=dict(registries),
    )["controls"]
    if controls != expected_controls:
        raise ValueError("established-baseline extension controls are not frozen")
    expected_cells = (
        observed_manifest_count
        * len(expected_controls)
        * len(ESTABLISHED_BASELINE_EXTENSION_METHODS)
    )
    if result.get("expected_cell_count") != expected_cells:
        raise ValueError("established-baseline extension cell count is inconsistent")
    if result.get("classification") != (
        "stratified_exploratory_established_baseline_extension"
    ):
        raise ValueError("established-baseline extension classification is invalid")
    if result.get("missingness") != "fail_on_any_missing_paired_cell_no_imputation":
        raise ValueError("established-baseline extension missingness rule is invalid")
    if result.get("analysis_unit") != "repository":
        raise ValueError("established-baseline extension analysis unit is invalid")
    if manifest_count is not None and observed_manifest_count != manifest_count:
        raise ValueError("established-baseline extension manifest count mismatch")
    return {**result, "contract_sha256": supplied_checksum}


__all__ = [
    "ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES",
    "ESTABLISHED_BASELINE_EXTENSION_METHODS",
    "ESTABLISHED_BASELINE_EXTENSION_REPETITIONS",
    "ESTABLISHED_BASELINE_EXTENSION_SCHEMA",
    "ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS",
    "ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256",
    "ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256",
    "build_established_baseline_extension_contract",
    "validate_established_baseline_extension_contract",
]
