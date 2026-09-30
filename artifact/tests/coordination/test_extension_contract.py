from __future__ import annotations

import pytest

from pact_artifact.coordination.cell_plan_families import (
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    family_inference_class,
    family_semantics,
)
from pact_artifact.coordination.extension_contract import (
    build_established_baseline_extension_contract,
    validate_established_baseline_extension_contract,
)
from pact_artifact.coordination.protocol import load_runtime_protocol


REGISTRIES = {"alns": "a" * 64, "dgls": "d" * 64}


def test_established_baseline_exploratory_contract_freezes_counts_and_controls():
    contract = build_established_baseline_extension_contract(
        manifest_count=243,
        gamma=1.0,
        method_registry_sha256=REGISTRIES,
    )

    assert contract["methods"] == ["pact", "alns", "dgls"]
    assert contract["expected_cell_count"] == 4_374
    assert contract["controls"] == [
        {"gamma": 1.0, "seed_slot": slot, "repetition_index": repetition}
        for slot in (0, 2, 4)
        for repetition in (0, 1)
    ]
    assert validate_established_baseline_extension_contract(
        contract,
        manifest_count=243,
        gamma=1.0,
        method_registry_sha256=REGISTRIES,
    ) == contract


def test_established_baseline_exploratory_contract_fails_closed():
    contract = build_established_baseline_extension_contract(
        manifest_count=243,
        gamma=1.0,
        method_registry_sha256=REGISTRIES,
    )
    contract["methods"] = ["pact", "alns"]

    with pytest.raises(ValueError, match="checksum mismatch"):
        validate_established_baseline_extension_contract(contract)


def test_established_baseline_family_is_exploratory_and_locks_six_controls():
    protocol = load_runtime_protocol("artifact/configs/runtime_protocol_v5.yaml")
    semantics = family_semantics(protocol, ESTABLISHED_BASELINE_EXPLORATORY_FAMILY)

    assert semantics.method_ids == ("pact",)
    assert semantics.seed_slots == (0, 2, 4)
    assert semantics.repetitions == (0, 1)
    assert family_inference_class(ESTABLISHED_BASELINE_EXPLORATORY_FAMILY) == (
        "exploratory_sensitivity"
    )
