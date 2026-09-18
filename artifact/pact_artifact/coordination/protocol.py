"""Versioned runtime and analysis protocol loading.

This module owns only the checked-in protocol contract.  It does not load a
manifest or derive any workload content; manifest controls remain construction
provenance and are deliberately absent from this API.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterator, Mapping, Sequence

import yaml

from .runtime import derive_runtime_seed


DEFAULT_RUNTIME_PROTOCOL_PATH = (
    Path(__file__).resolve().parents[3] / "artifact" / "configs" / "runtime_protocol.yaml"
)
_DEFAULT_PARAMETERS_PATH = DEFAULT_RUNTIME_PROTOCOL_PATH.with_name("parameters.yaml")
_TOP_LEVEL_KEYS = frozenset(
    {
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
        "method_configs",
        "ilp",
        "analysis",
    }
)
_ILP_KEYS = frozenset(
    {
        "backend",
        "solver_time_limit_seconds",
        "process_time_limit_seconds",
        "threads",
        "relative_gap",
        "logical_solver_seed_policy",
    }
)
_ANALYSIS_KEYS = frozenset(
    {
        "bootstrap_samples",
        "bootstrap_seed",
        "confidence_level",
        "unit",
        "primary_reference",
        "exact_reference_status",
        "exact_reference_requires_verified_proof",
    }
)
_CONFIRMATORY_SEED_SLOTS = (0, 1, 2, 3, 4, 5)
_CONFIRMATORY_PRIMARY_METHODS = (
    "independent_choice",
    "fixed_order_greedy",
    "conflict_aware_greedy",
    "central_greedy",
    "ilp",
    "pact",
)
_CONFIRMATORY_ABLATION_METHODS = (
    "pact_no_prices",
    "pact_congestion_only",
    "pact_conflict_only",
    "pact_log_linear",
)


@dataclass(frozen=True)
class ProtocolCell:
    """One registered method/gamma/seed/repetition execution cell."""

    episode_id: str
    method_id: str
    gamma: float
    seed_slot: int
    repetition_index: int
    runtime_seed: int

    @property
    def cell_id(self) -> str:
        payload = {
            "episode_id": self.episode_id,
            "method_id": self.method_id,
            "gamma": self.gamma,
            "seed_slot": self.seed_slot,
            "repetition_index": self.repetition_index,
        }
        return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _canonicalize(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _canonicalize(value[key])
            for key in sorted(value, key=lambda item: str(item))
        }
    if isinstance(value, tuple):
        return [_canonicalize(item) for item in value]
    if isinstance(value, list):
        return [_canonicalize(item) for item in value]
    return value


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        _canonicalize(value),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _require_mapping(payload: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError(f"{name} must be a mapping")
    return payload


def _reject_unknown_keys(
    payload: Mapping[str, Any], allowed: frozenset[str], name: str
) -> None:
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ValueError(f"{name} contains unknown key(s): {unknown}")


def _require_string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _require_positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _require_finite_number(value: Any, name: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    number = float(value)
    if not math.isfinite(number) or number < minimum:
        raise ValueError(f"{name} must be a finite number >= {minimum}")
    return number


def _freeze_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    return MappingProxyType({key: _freeze_value(item) for key, item in value.items()})


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _freeze_mapping(value)
    if isinstance(value, list):
        return tuple(_freeze_value(item) for item in value)
    return value


def _declared_gamma(parameters_path: Path) -> tuple[float, tuple[float, ...]]:
    try:
        payload = yaml.safe_load(parameters_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"cannot read declared parameters at {parameters_path}") from error
    gamma = _require_mapping(
        _require_mapping(payload, "parameters").get("gamma"), "parameters.gamma"
    )
    declared_primary = _require_finite_number(
        gamma.get("primary"), "parameters.gamma.primary"
    )
    declared = gamma.get("sweep")
    if not isinstance(declared, list | tuple):
        raise ValueError("parameters.gamma.sweep must be a sequence")
    return declared_primary, tuple(
        _require_finite_number(item, "parameters.gamma.sweep item") for item in declared
    )


@dataclass(frozen=True)
class RuntimeProtocol:
    """Immutable, hashed controls shared by all runtime cells."""

    protocol_version: str
    seed_namespace: str
    seed_slots: tuple[int, ...]
    repetitions: int
    activation_order_policy: str
    tie_breaking_policy: str
    primary_gamma: float
    gamma_sweep: tuple[float, ...]
    primary_methods: tuple[str, ...]
    ablation_methods: tuple[str, ...]
    ilp: Mapping[str, Any]
    analysis: Mapping[str, Any]
    _file_checksum: str
    method_configs: Mapping[str, Any] = MappingProxyType({})

    def __post_init__(self) -> None:
        object.__setattr__(self, "seed_slots", tuple(self.seed_slots))
        object.__setattr__(self, "gamma_sweep", tuple(self.gamma_sweep))
        object.__setattr__(self, "primary_methods", tuple(self.primary_methods))
        object.__setattr__(self, "ablation_methods", tuple(self.ablation_methods))
        ilp = _require_mapping(self.ilp, "ilp")
        analysis = _require_mapping(self.analysis, "analysis")
        method_configs = _require_mapping(self.method_configs, "method_configs")
        object.__setattr__(self, "ilp", _freeze_mapping(ilp))
        object.__setattr__(self, "analysis", _freeze_mapping(analysis))
        object.__setattr__(self, "method_configs", _freeze_mapping(method_configs))
        _require_string(self.protocol_version, "protocol_version")
        _require_string(self.seed_namespace, "seed_namespace")
        if not self.seed_slots or len(set(self.seed_slots)) != len(self.seed_slots):
            raise ValueError("seed_slots must be a non-empty sequence of unique slots")
        if any(isinstance(slot, bool) or not isinstance(slot, int) or slot < 0 for slot in self.seed_slots):
            raise ValueError("seed_slots must contain non-negative integers")
        _require_positive_int(self.repetitions, "repetitions")
        _require_string(self.activation_order_policy, "activation_order_policy")
        _require_string(self.tie_breaking_policy, "tie_breaking_policy")
        _require_finite_number(self.primary_gamma, "primary_gamma")
        if not self.gamma_sweep:
            raise ValueError("gamma_sweep must not be empty")
        if len(set(self.gamma_sweep)) != len(self.gamma_sweep):
            raise ValueError("gamma_sweep must not contain duplicates")
        if self.primary_gamma not in self.gamma_sweep:
            raise ValueError("primary_gamma must be present in gamma_sweep")
        all_methods = self.primary_methods + self.ablation_methods
        if any(not isinstance(method, str) or not method.strip() for method in all_methods):
            raise ValueError("method registries must contain non-empty strings")
        if len(set(self.primary_methods)) != len(self.primary_methods):
            raise ValueError("primary_methods must not contain duplicates")
        if len(set(self.ablation_methods)) != len(self.ablation_methods):
            raise ValueError("ablation_methods must not contain duplicates")
        if set(self.primary_methods) & set(self.ablation_methods):
            raise ValueError("primary and ablation method registries must not overlap")
        expected_methods = set(self.primary_methods + self.ablation_methods)
        if not method_configs and self.protocol_version != "runtime-confirmatory-v2":
            method_configs = {method: {"implementation": "legacy", "effective": {}}
                              for method in expected_methods}
            object.__setattr__(self, "method_configs", _freeze_mapping(method_configs))
        if self.protocol_version == "runtime-confirmatory-v2" and set(method_configs) != expected_methods:
            raise ValueError("runtime-confirmatory-v2 requires a complete method_configs inventory")
        for method_id, method_config in method_configs.items():
            config = _require_mapping(method_config, f"method_configs.{method_id}")
            _reject_unknown_keys(
                config, frozenset({"implementation", "effective"}),
                f"method_configs.{method_id}",
            )
            _require_string(
                config.get("implementation"),
                f"method_configs.{method_id}.implementation",
            )
            _require_mapping(config.get("effective"), f"method_configs.{method_id}.effective")
        ilp_config = method_configs.get("ilp")
        if isinstance(ilp_config, Mapping):
            effective_ilp = ilp_config.get("effective")
            if (
                isinstance(effective_ilp, Mapping)
                and ilp_config.get("implementation") != "legacy"
                and dict(effective_ilp) != dict(ilp)
            ):
                raise ValueError("method_configs.ilp.effective must equal protocol.ilp")
        if self.protocol_version in {"runtime-confirmatory-v1", "runtime-confirmatory-v2"}:
            if self.seed_slots != _CONFIRMATORY_SEED_SLOTS:
                raise ValueError(
                    f"{self.protocol_version} requires seed_slots to match the exact frozen value"
                )
            if self.repetitions != 6:
                raise ValueError(
                    f"{self.protocol_version} requires repetitions to match the exact frozen value"
                )
            if self.primary_methods != _CONFIRMATORY_PRIMARY_METHODS:
                raise ValueError(
                    f"{self.protocol_version} requires primary_methods to match the exact frozen value"
                )
            if self.ablation_methods != _CONFIRMATORY_ABLATION_METHODS:
                raise ValueError(
                    f"{self.protocol_version} requires ablation_methods to match the exact frozen value"
                )
        self._validate_ilp(self.ilp)
        self._validate_analysis(self.analysis)
        if not isinstance(self._file_checksum, str) or len(self._file_checksum) != 64:
            raise ValueError("_file_checksum must be a SHA-256 hex digest")

    @staticmethod
    def _validate_ilp(ilp: Mapping[str, Any]) -> None:
        ilp = _require_mapping(ilp, "ilp")
        _reject_unknown_keys(ilp, _ILP_KEYS, "ilp")
        _require_string(ilp.get("backend"), "ilp.backend")
        solver_limit = _require_finite_number(
            ilp.get("solver_time_limit_seconds"),
            "ilp.solver_time_limit_seconds",
        )
        process_limit = _require_finite_number(
            ilp.get("process_time_limit_seconds"),
            "ilp.process_time_limit_seconds",
        )
        if solver_limit <= 0 or process_limit <= solver_limit:
            raise ValueError("process_time_limit_seconds must exceed solver_time_limit_seconds")
        _require_positive_int(ilp.get("threads"), "ilp.threads")
        _require_finite_number(ilp.get("relative_gap"), "ilp.relative_gap")
        _require_string(
            ilp.get("logical_solver_seed_policy"),
            "ilp.logical_solver_seed_policy",
        )

    @staticmethod
    def _validate_analysis(analysis: Mapping[str, Any]) -> None:
        analysis = _require_mapping(analysis, "analysis")
        _reject_unknown_keys(analysis, _ANALYSIS_KEYS, "analysis")
        _require_positive_int(analysis.get("bootstrap_samples"), "analysis.bootstrap_samples")
        seed = analysis.get("bootstrap_seed")
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise ValueError("analysis.bootstrap_seed must be a non-negative integer")
        confidence = analysis.get("confidence_level")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0 < float(confidence) < 1
        ):
            raise ValueError("analysis.confidence_level must be between 0 and 1")
        _require_string(analysis.get("unit"), "analysis.unit")
        _require_string(analysis.get("primary_reference"), "analysis.primary_reference")
        _require_string(analysis.get("exact_reference_status"), "analysis.exact_reference_status")
        if not isinstance(analysis.get("exact_reference_requires_verified_proof"), bool):
            raise ValueError("analysis.exact_reference_requires_verified_proof must be boolean")

    @property
    def file_checksum(self) -> str:
        return self._file_checksum

    @property
    def checksum(self) -> str:
        payload = {
            "protocol_version": self.protocol_version,
            "seed_namespace": self.seed_namespace,
            "seed_slots": self.seed_slots,
            "repetitions": self.repetitions,
            "activation_order_policy": self.activation_order_policy,
            "tie_breaking_policy": self.tie_breaking_policy,
            "primary_gamma": self.primary_gamma,
            "gamma_sweep": self.gamma_sweep,
            "primary_methods": self.primary_methods,
            "ablation_methods": self.ablation_methods,
            "method_configs": self.method_configs,
            "ilp": self.ilp,
            "analysis": self.analysis,
        }
        return hashlib.sha256(_canonical_json(payload)).hexdigest()

    def seed_for(
        self,
        episode_id: str,
        seed_slot: int,
        purpose: str,
        method_id: str | None = None,
        *,
        repetition_index: int | None = None,
    ) -> int:
        self._validate_slot(seed_slot)
        if method_id is not None:
            self.validate_method(method_id)
        if repetition_index is not None:
            self._validate_repetition(repetition_index)
            purpose = f"{purpose}/repetition/{repetition_index}"
        return derive_runtime_seed(
            self.seed_namespace,
            episode_id,
            seed_slot,
            purpose,
            method_id,
        )

    def runtime_seed_for(
        self,
        episode_id: str,
        seed_slot: int,
        method_id: str,
        repetition_index: int,
    ) -> int:
        """Derive the method stream seed for one distinct repetition cell."""

        self.validate_method(method_id)
        self._validate_repetition(repetition_index)
        return self.seed_for(
            episode_id,
            seed_slot,
            "method",
            method_id,
            repetition_index=repetition_index,
        )

    def activation_order(
        self,
        episode_id: str,
        task_ids: Sequence[str],
        seed_slot: int,
    ) -> tuple[str, ...]:
        self._validate_slot(seed_slot)
        tasks = tuple(sorted(task_ids))
        if any(not isinstance(task_id, str) or not task_id for task_id in tasks):
            raise ValueError("task_ids must contain non-empty strings")
        if len(set(tasks)) != len(tasks):
            raise ValueError("task_ids must be unique")
        if self.activation_order_policy != "hash_shuffle_v1":
            raise ValueError(f"unsupported activation_order_policy: {self.activation_order_policy}")
        order = list(tasks)
        random.Random(self.seed_for(episode_id, seed_slot, "activation")).shuffle(order)
        return tuple(order)

    def validate_method(self, method_id: str) -> None:
        if method_id not in self.primary_methods + self.ablation_methods:
            raise ValueError(f"unknown method: {method_id}")

    def validate_gamma(self, gamma: float) -> None:
        if isinstance(gamma, bool) or not isinstance(gamma, (int, float)):
            raise ValueError("gamma must be a number")
        if not math.isfinite(float(gamma)) or gamma not in self.gamma_sweep:
            raise ValueError(f"gamma is not registered: {gamma}")

    def _validate_slot(self, seed_slot: int) -> None:
        if isinstance(seed_slot, bool) or not isinstance(seed_slot, int) or seed_slot not in self.seed_slots:
            raise ValueError(f"seed_slot is not registered: {seed_slot}")

    def _validate_repetition(self, repetition_index: int) -> None:
        if (
            isinstance(repetition_index, bool)
            or not isinstance(repetition_index, int)
            or repetition_index < 0
            or repetition_index >= self.repetitions
        ):
            raise ValueError(
                f"repetition_index is not registered: {repetition_index}"
            )

def method_registry_checksum(protocol: RuntimeProtocol) -> str:
    """Hash the protocol registry together with the runnable implementation registry."""

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    from .methods import RUNNABLE_METHODS

    if protocol.protocol_version == "runtime-confirmatory-v2":
        from .methods import validate_method_registry

        validate_method_registry(protocol)

    registry = [
        {
            "method_id": method_id,
            "module": factory.__module__,
            "qualname": factory.__qualname__,
        }
        for method_id, factory in RUNNABLE_METHODS.items()
    ]
    expected_methods = set(protocol.primary_methods + protocol.ablation_methods)
    if protocol.protocol_version == "runtime-confirmatory-v2" and set(protocol.method_configs) != expected_methods:
        raise ValueError("runtime-confirmatory-v2 requires a complete method_configs inventory")
    payload = {
        "primary_methods": protocol.primary_methods,
        "ablation_methods": protocol.ablation_methods,
        "runnable_methods": registry,
        "effective_method_configs": {
            method_id: protocol.method_configs[method_id]
            for method_id in (*protocol.primary_methods, *protocol.ablation_methods)
        },
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def iter_protocol_cells(
    protocol: RuntimeProtocol,
    episode_id: str,
) -> Iterator[ProtocolCell]:
    """Yield the complete deterministic method/gamma/repetition cell matrix."""

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    if not isinstance(episode_id, str) or not episode_id.strip():
        raise ValueError("episode_id must be a non-empty string")
    from .methods import validate_method_registry

    validate_method_registry(protocol)
    for method_id in (*protocol.primary_methods, *protocol.ablation_methods):
        protocol.validate_method(method_id)
        for gamma in protocol.gamma_sweep:
            protocol.validate_gamma(gamma)
            for seed_slot in protocol.seed_slots:
                for repetition_index in range(protocol.repetitions):
                    yield ProtocolCell(
                        episode_id=episode_id,
                        method_id=method_id,
                        gamma=gamma,
                        seed_slot=seed_slot,
                        repetition_index=repetition_index,
                        runtime_seed=protocol.runtime_seed_for(
                            episode_id,
                            seed_slot,
                            method_id,
                            repetition_index,
                        ),
                    )


def load_runtime_protocol(
    path: str | Path = DEFAULT_RUNTIME_PROTOCOL_PATH,
) -> RuntimeProtocol:
    """Load and validate a protocol artifact without reading any manifest."""

    protocol_path = Path(path)
    raw = protocol_path.read_bytes()
    payload = _require_mapping(yaml.safe_load(raw.decode("utf-8")), "protocol")
    _reject_unknown_keys(payload, _TOP_LEVEL_KEYS, "protocol")
    parameters_path = _DEFAULT_PARAMETERS_PATH
    declared_primary_gamma, declared_gamma_sweep = _declared_gamma(parameters_path)
    primary_gamma = _require_finite_number(payload.get("primary_gamma"), "primary_gamma")
    if primary_gamma != declared_primary_gamma:
        raise ValueError("primary_gamma must equal parameters.yaml primary")
    gamma_sweep = tuple(
        _require_finite_number(item, "gamma_sweep item")
        for item in payload.get("gamma_sweep", ())
    )
    if gamma_sweep != declared_gamma_sweep:
        raise ValueError("gamma_sweep must exactly equal parameters.yaml declared sweep")
    ilp = _require_mapping(payload.get("ilp"), "ilp")
    analysis = _require_mapping(payload.get("analysis"), "analysis")
    RuntimeProtocol._validate_ilp(ilp)
    method_configs = payload.get("method_configs")
    if method_configs is None and protocol_path != DEFAULT_RUNTIME_PROTOCOL_PATH:
        method_configs = load_runtime_protocol().method_configs
    method_configs = _require_mapping(method_configs, "method_configs")
    expected_method_configs = set(payload.get("primary_methods", ())) | set(
        payload.get("ablation_methods", ())
    )
    if set(method_configs) != expected_method_configs:
        raise ValueError("method_configs must contain exactly the registered methods")
    return RuntimeProtocol(
        protocol_version=_require_string(payload.get("protocol_version"), "protocol_version"),
        seed_namespace=_require_string(payload.get("seed_namespace"), "seed_namespace"),
        seed_slots=tuple(payload.get("seed_slots", ())),
        repetitions=payload.get("repetitions"),
        activation_order_policy=_require_string(
            payload.get("activation_order_policy"), "activation_order_policy"
        ),
        tie_breaking_policy=_require_string(
            payload.get("tie_breaking_policy"), "tie_breaking_policy"
        ),
        primary_gamma=primary_gamma,
        gamma_sweep=gamma_sweep,
        primary_methods=tuple(payload.get("primary_methods", ())),
    ablation_methods=tuple(payload.get("ablation_methods", ())),
        method_configs=_freeze_mapping(method_configs),
        ilp=_freeze_mapping(ilp),
        analysis=_freeze_mapping(analysis),
        _file_checksum=hashlib.sha256(raw).hexdigest(),
    )
