from __future__ import annotations

import json

import pytest

from pact_artifact.coordination import (
    CalibrationState,
    ResourceContract,
    ResourceProfile,
    UnresolvedValue,
    resource_contract_from_payload,
)


def test_same_contract_inputs_have_stable_identity_and_no_host_path():
    left = ResourceContract.portable(
        cpu={"cpuset": "MEASURE_FIRST"},
        memory={"limit_bytes": "MEASURE_FIRST"},
    )
    right = resource_contract_from_payload(json.loads(json.dumps(left.to_payload())))
    assert left.identity == right.identity
    assert "/" not in left.identity
    assert "MEASURE_FIRST" in json.dumps(left.to_payload())


def test_unresolved_reference_cannot_authorize_frozen_execution():
    contract = ResourceContract.reference_unfrozen()
    assert contract.calibration_state is CalibrationState.NOT_CALIBRATED
    with pytest.raises(ValueError, match="frozen|unresolved"):
        contract.validate_for_execution()


def test_reference_requires_one_worker_and_measured_fields():
    measured = ResourceContract(
        profile=ResourceProfile.REFERENCE,
        outer_workers=1,
        cpu={"cpuset": "0", "quota_us": 100000, "period_us": 100000},
        memory={"limit_bytes": 8_000_000_000, "peak_bytes": 4_000_000_000},
        swap={"policy": "disabled"},
        pid={"limit": 512},
        thread_pool={"highs_threads": 1},
        platform={"os": "linux", "architecture": "amd64"},
        calibration_evidence={
            "status": "MEASURED",
            "calibration_plan_identity": "a" * 64,
            "measurement_identity": "b" * 64,
        },
        calibration_state=CalibrationState.FROZEN,
    )
    measured.validate_for_execution(official=True)
    with pytest.raises(ValueError, match="REFERENCE"):
        ResourceContract(profile=ResourceProfile.REFERENCE, outer_workers=2)


@pytest.mark.parametrize(
    "field, value",
    [
        ("cpu", {"cpuset": "placeholder", "quota_us": 100000, "period_us": 100000}),
        ("cpu", {"cpuset": "0", "quota_us": "100000", "period_us": 100000}),
        ("memory", {"limit_bytes": "", "peak_bytes": 1}),
        ("memory", {"limit_bytes": 0, "peak_bytes": 1}),
        ("swap", {"policy": "arbitrary"}),
        ("pid", {"limit": -1}),
        ("thread_pool", {"highs_threads": "1"}),
        ("platform", {"os": "windows", "architecture": "amd64"}),
    ],
)
def test_reference_rejects_malformed_frozen_measurements(field, value):
    values = {
        "cpu": {"cpuset": "0", "quota_us": 100000, "period_us": 100000},
        "memory": {"limit_bytes": 8_000_000_000, "peak_bytes": 4_000_000_000},
        "swap": {"policy": "disabled"},
        "pid": {"limit": 512},
        "thread_pool": {"highs_threads": 1},
        "platform": {"os": "linux", "architecture": "amd64"},
        "calibration_evidence": {
            "status": "MEASURED",
            "calibration_plan_identity": "a" * 64,
            "measurement_identity": "b" * 64,
        },
    }
    values[field] = value
    contract = ResourceContract(
        profile=ResourceProfile.REFERENCE,
        outer_workers=1,
        calibration_state=CalibrationState.FROZEN,
        **values,
    )
    with pytest.raises(ValueError):
        contract.validate_for_execution(official=True)


def test_frozen_reference_requires_measurement_evidence():
    contract = ResourceContract(
        profile=ResourceProfile.REFERENCE,
        outer_workers=1,
        cpu={"cpuset": "0", "quota_us": 100000, "period_us": 100000},
        memory={"limit_bytes": 8_000_000_000, "peak_bytes": 4_000_000_000},
        swap={"policy": "disabled"},
        pid={"limit": 512},
        thread_pool={"highs_threads": 1},
        platform={"os": "linux", "architecture": "amd64"},
        calibration_state=CalibrationState.FROZEN,
    )
    with pytest.raises(ValueError, match="evidence"):
        contract.validate_for_execution(official=True)


def test_portable_acceleration_requires_explicit_calibration_mode():
    contract = ResourceContract.portable(outer_workers=2)
    with pytest.raises(ValueError, match="calibration"):
        contract.validate_for_execution()
    contract.validate_for_execution(calibration_mode=True)
    assert UnresolvedValue.NOT_CALIBRATED.value == "NOT_CALIBRATED"
