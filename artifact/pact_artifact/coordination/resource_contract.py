"""Versioned resource and concurrency contracts for active executions.

The scientific protocol owns methods, seeds, budgets, and solver controls.  This
module owns only the execution envelope around that protocol.  In particular,
values which need measurement are represented explicitly and never silently
converted into production defaults.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import hashlib
import json
import re
from typing import Any, Mapping


RESOURCE_CONTRACT_SCHEMA = "pact.resource-contract/v1"
TELEMETRY_CONTRACT_VERSION = "pact.resource-telemetry/v1"


class ResourceProfile(str, Enum):
    PORTABLE = "PORTABLE"
    REFERENCE = "REFERENCE"


class CalibrationState(str, Enum):
    NOT_CALIBRATED = "NOT_CALIBRATED"
    FROZEN = "FROZEN"


class UnresolvedValue(str, Enum):
    """Sentinels that are valid data, but never valid frozen limits."""

    NOT_CALIBRATED = "NOT_CALIBRATED"
    MEASURE_FIRST = "MEASURE_FIRST"


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _copy_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _copy_json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_copy_json(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    return value


def is_unresolved(value: Any) -> bool:
    """Return whether a value contains an explicit unresolved marker."""

    if isinstance(value, UnresolvedValue):
        return True
    if isinstance(value, str):
        return value in {item.value for item in UnresolvedValue}
    if isinstance(value, Mapping):
        status = value.get("status")
        if status in {item.value for item in UnresolvedValue}:
            return True
        return any(is_unresolved(item) for item in value.values())
    if isinstance(value, (tuple, list)):
        return any(is_unresolved(item) for item in value)
    return False


def _require_nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


_CPUSET_RE = re.compile(r"^(?:[0-9]+(?:-[0-9]+)?)(?:,(?:[0-9]+(?:-[0-9]+)?))*$")
_SUPPORTED_PLATFORMS = {"linux"}
_SUPPORTED_ARCHITECTURES = {"amd64", "x86_64", "arm64", "aarch64"}
_IDENTITY_RE = re.compile(r"^[0-9a-f]{64}$")


def _require_positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def _validate_cpuset(value: Any) -> None:
    if not isinstance(value, str) or not _CPUSET_RE.fullmatch(value):
        raise ValueError("cpu.cpuset must be a canonical CPU set such as '0' or '0-3'")
    for item in value.split(","):
        bounds = [int(part) for part in item.split("-")]
        if len(bounds) == 2 and bounds[0] > bounds[1]:
            raise ValueError("cpu.cpuset ranges must be ascending")


def _validate_frozen_measurements(contract: "ResourceContract") -> None:
    """Validate measured REFERENCE values by schema, not by placeholder names."""

    cpu = contract.cpu
    _validate_cpuset(cpu["cpuset"])
    _require_positive_int(cpu["quota_us"], "cpu.quota_us")
    _require_positive_int(cpu["period_us"], "cpu.period_us")

    memory_limit = _require_positive_int(
        contract.memory["limit_bytes"], "memory.limit_bytes"
    )
    memory_peak = _require_positive_int(
        contract.memory["peak_bytes"], "memory.peak_bytes"
    )
    if memory_peak > memory_limit:
        raise ValueError("memory.peak_bytes cannot exceed memory.limit_bytes")

    if contract.swap.get("policy") != "disabled":
        raise ValueError("REFERENCE requires the explicit no-swap policy 'disabled'")
    _require_positive_int(contract.pid["limit"], "pid.limit")
    if _require_positive_int(
        contract.thread_pool["highs_threads"], "thread_pool.highs_threads"
    ) != 1:
        raise ValueError("approved HiGHS solver thread count must remain 1")

    if contract.platform.get("os") not in _SUPPORTED_PLATFORMS:
        raise ValueError("platform.os is not a supported frozen platform")
    if contract.platform.get("architecture") not in _SUPPORTED_ARCHITECTURES:
        raise ValueError("platform.architecture is not a supported frozen architecture")
    evidence = contract.calibration_evidence
    if not isinstance(evidence, Mapping):
        raise ValueError("FROZEN REFERENCE requires calibration evidence")
    if evidence.get("status") != "MEASURED":
        raise ValueError("calibration evidence status must be MEASURED")
    for field in ("calibration_plan_identity", "measurement_identity"):
        value = evidence.get(field)
        if not isinstance(value, str) or not _IDENTITY_RE.fullmatch(value):
            raise ValueError(f"calibration evidence requires a SHA-256 {field}")


@dataclass(frozen=True, slots=True)
class ResourceContract:
    """Immutable, serializable execution resource contract.

    Numeric host limits are intentionally mappings rather than guessed fields:
    ``{"memory_limit_bytes": "MEASURE_FIRST"}`` is valid for PORTABLE and
    invalid for a frozen REFERENCE execution.  This keeps the schema extensible
    without making an accidental zero or ``None`` look like a measured limit.
    """

    profile: ResourceProfile
    outer_workers: int = 1
    cpu: Mapping[str, Any] = None  # type: ignore[assignment]
    memory: Mapping[str, Any] = None  # type: ignore[assignment]
    swap: Mapping[str, Any] = None  # type: ignore[assignment]
    pid: Mapping[str, Any] = None  # type: ignore[assignment]
    thread_pool: Mapping[str, Any] = None  # type: ignore[assignment]
    platform: Mapping[str, Any] = None  # type: ignore[assignment]
    calibration_evidence: Mapping[str, Any] = None  # type: ignore[assignment]
    telemetry_contract_version: str = TELEMETRY_CONTRACT_VERSION
    calibration_state: CalibrationState = CalibrationState.NOT_CALIBRATED
    schema: str = RESOURCE_CONTRACT_SCHEMA

    def __post_init__(self) -> None:
        profile = self.profile
        if not isinstance(profile, ResourceProfile):
            try:
                profile = ResourceProfile(str(profile))
            except ValueError as error:
                raise ValueError("profile must be PORTABLE or REFERENCE") from error
            object.__setattr__(self, "profile", profile)
        if self.schema != RESOURCE_CONTRACT_SCHEMA:
            raise ValueError(f"schema must be {RESOURCE_CONTRACT_SCHEMA}")
        object.__setattr__(self, "outer_workers", _require_nonnegative_int(self.outer_workers, "outer_workers"))
        if self.outer_workers < 1:
            raise ValueError("outer_workers must be at least one")
        for field_name in (
            "cpu",
            "memory",
            "swap",
            "pid",
            "thread_pool",
            "platform",
            "calibration_evidence",
        ):
            value = getattr(self, field_name)
            if value is None:
                value = {}
            if not isinstance(value, Mapping):
                raise TypeError(f"{field_name} must be a mapping")
            _canonical_json(value)
            object.__setattr__(self, field_name, dict(_copy_json(value)))
        if not isinstance(self.telemetry_contract_version, str) or not self.telemetry_contract_version.strip():
            raise ValueError("telemetry_contract_version must be non-empty")
        if not isinstance(self.calibration_state, CalibrationState):
            try:
                object.__setattr__(self, "calibration_state", CalibrationState(str(self.calibration_state)))
            except ValueError as error:
                raise ValueError("invalid calibration_state") from error
        if self.profile is ResourceProfile.REFERENCE and self.outer_workers != 1:
            raise ValueError("REFERENCE requires outer_workers=1")

    @classmethod
    def portable(cls, **overrides: Any) -> "ResourceContract":
        values = {
            "profile": ResourceProfile.PORTABLE,
            "outer_workers": 1,
            "calibration_state": CalibrationState.NOT_CALIBRATED,
        }
        values.update(overrides)
        return cls(**values)

    @classmethod
    def reference_unfrozen(cls, **overrides: Any) -> "ResourceContract":
        values = {
            "profile": ResourceProfile.REFERENCE,
            "outer_workers": 1,
            "calibration_state": CalibrationState.NOT_CALIBRATED,
        }
        values.update(overrides)
        return cls(**values)

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "profile": self.profile.value,
            "outer_workers": self.outer_workers,
            "cpu": _copy_json(self.cpu),
            "memory": _copy_json(self.memory),
            "swap": _copy_json(self.swap),
            "pid": _copy_json(self.pid),
            "thread_pool": _copy_json(self.thread_pool),
            "platform": _copy_json(self.platform),
            "calibration_evidence": _copy_json(self.calibration_evidence),
            "telemetry_contract_version": self.telemetry_contract_version,
            "calibration_state": self.calibration_state.value,
        }

    @property
    def identity(self) -> str:
        return hashlib.sha256(_canonical_json(self.to_payload())).hexdigest()

    @property
    def checksum(self) -> str:
        return self.identity

    def unresolved_fields(self) -> tuple[str, ...]:
        required = {
            "cpu": ("cpuset", "quota_us", "period_us"),
            "memory": ("limit_bytes", "peak_bytes"),
            "swap": ("policy",),
            "pid": ("limit",),
            "thread_pool": ("highs_threads",),
            "platform": ("os", "architecture"),
        }
        unresolved: list[str] = []
        for field_name, keys in required.items():
            value = getattr(self, field_name)
            if is_unresolved(value) or not all(
                key in value
                and value[key] is not None
                and not is_unresolved(value[key])
                for key in keys
            ):
                unresolved.append(field_name)
        return tuple(unresolved)

    def validate_for_execution(
        self,
        *,
        official: bool = False,
        calibration_mode: bool = False,
    ) -> None:
        """Validate admission without choosing any empirical limits."""

        if self.profile is ResourceProfile.REFERENCE:
            if self.outer_workers != 1:
                raise ValueError("REFERENCE execution requires outer_workers=1")
            if self.calibration_state is not CalibrationState.FROZEN or self.unresolved_fields():
                raise ValueError(
                    "REFERENCE cannot authorize execution until all measured values "
                    "are frozen; unresolved=" + ",".join(self.unresolved_fields())
                )
            _validate_frozen_measurements(self)
        elif self.outer_workers != 1 and not calibration_mode:
            raise ValueError("PORTABLE outer_workers>1 is calibration-only")
        if official and self.profile is not ResourceProfile.REFERENCE:
            raise ValueError("official timing requires the REFERENCE profile")
        if official and self.calibration_state is not CalibrationState.FROZEN:
            raise ValueError("official timing requires a frozen resource contract")

    def bind_to_execution(self, evidence: Mapping[str, Any]) -> dict[str, Any]:
        """Return deterministic evidence binding without copying host paths."""

        result = dict(evidence)
        result["resource_contract_schema"] = self.schema
        result["resource_contract_identity"] = self.identity
        result["resource_profile"] = self.profile.value
        result["resource_calibration_state"] = self.calibration_state.value
        return result

    def for_outer_workers(self, outer_workers: int) -> "ResourceContract":
        """Return the same contract bound to one calibration pool width.

        This is intentionally a calibration-only projection.  A REFERENCE contract
        remains immutable at one worker, while a PORTABLE contract records the
        effective pool width in its identity instead of leaving the requested width
        as telemetry-only metadata.
        """

        if outer_workers not in (1, 2, 4):
            raise ValueError("calibration outer_workers must be 1, 2, or 4")
        if self.profile is ResourceProfile.REFERENCE and outer_workers != 1:
            raise ValueError("REFERENCE requires outer_workers=1")
        return replace(self, outer_workers=outer_workers)


def resource_contract_from_payload(payload: Mapping[str, Any]) -> ResourceContract:
    if not isinstance(payload, Mapping):
        raise TypeError("resource contract must be a mapping")
    return ResourceContract(
        schema=payload.get("schema", RESOURCE_CONTRACT_SCHEMA),
        profile=payload.get("profile"),
        outer_workers=payload.get("outer_workers", 1),
        cpu=payload.get("cpu", {}),
        memory=payload.get("memory", {}),
        swap=payload.get("swap", {}),
        pid=payload.get("pid", {}),
        thread_pool=payload.get("thread_pool", {}),
        platform=payload.get("platform", {}),
        calibration_evidence=payload.get("calibration_evidence", {}),
        telemetry_contract_version=payload.get(
            "telemetry_contract_version", TELEMETRY_CONTRACT_VERSION
        ),
        calibration_state=payload.get(
            "calibration_state", CalibrationState.NOT_CALIBRATED.value
        ),
    )


__all__ = [
    "CalibrationState",
    "RESOURCE_CONTRACT_SCHEMA",
    "ResourceContract",
    "ResourceProfile",
    "TELEMETRY_CONTRACT_VERSION",
    "UnresolvedValue",
    "is_unresolved",
    "resource_contract_from_payload",
]
