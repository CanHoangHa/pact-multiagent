"""Runtime-only controls for executing a frozen episode.

The manifest remains the immutable construction input.  This module deliberately does
not load manifests, read Git state, or derive workload content.  It owns only the
per-run controls that may vary after construction has been frozen.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping, Sequence


RUNTIME_PROTOCOL_VERSION = "runtime-v1"


@dataclass(frozen=True)
class SolverConfig:
    """Explicit solver controls carried by an ILP runtime run."""

    backend: str
    solver_time_limit_seconds: float
    process_time_limit_seconds: float
    threads: int
    logical_solver_seed: int
    relative_gap: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.backend, str) or not self.backend.strip():
            raise ValueError("solver backend must be a non-empty string")
        if not math.isfinite(float(self.solver_time_limit_seconds)) or self.solver_time_limit_seconds <= 0:
            raise ValueError("solver_time_limit_seconds must be positive and finite")
        if not math.isfinite(float(self.process_time_limit_seconds)) or self.process_time_limit_seconds <= 0:
            raise ValueError("process_time_limit_seconds must be positive and finite")
        if self.process_time_limit_seconds <= self.solver_time_limit_seconds:
            raise ValueError("process_time_limit_seconds must exceed solver_time_limit_seconds")
        if isinstance(self.threads, bool) or not isinstance(self.threads, int) or self.threads < 1:
            raise ValueError("threads must be a positive integer")
        if isinstance(self.logical_solver_seed, bool) or not isinstance(self.logical_solver_seed, int) or self.logical_solver_seed < 0:
            raise ValueError("logical_solver_seed must be a non-negative integer")
        if not math.isfinite(float(self.relative_gap)) or self.relative_gap < 0:
            raise ValueError("relative_gap must be finite and non-negative")

    def to_json(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "solver_time_limit_seconds": self.solver_time_limit_seconds,
            "process_time_limit_seconds": self.process_time_limit_seconds,
            "threads": self.threads,
            "logical_solver_seed": self.logical_solver_seed,
            "relative_gap": self.relative_gap,
        }

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "SolverConfig":
        return cls(**dict(payload))


def _canonical_seed_material(
    namespace: str,
    episode_id: str,
    seed_slot: int,
    purpose: str,
    method_id: str | None,
) -> bytes:
    payload = {
        "namespace": namespace,
        "episode_id": episode_id,
        "seed_slot": seed_slot,
        "purpose": purpose,
        "method_id": method_id,
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return b"pact-runtime-seed/v1\0" + encoded


def derive_runtime_seed(
    seed_namespace: str,
    episode_id: str,
    seed_slot: int,
    purpose: str,
    method_id: str | None = None,
) -> int:
    """Derive a stable 64-bit seed using canonical, domain-separated SHA-256 input."""

    if not isinstance(seed_namespace, str) or not seed_namespace.strip():
        raise ValueError("seed_namespace must be a non-empty string")
    if not isinstance(episode_id, str) or not episode_id.strip():
        raise ValueError("episode_id must be a non-empty string")
    if not isinstance(seed_slot, int) or isinstance(seed_slot, bool) or seed_slot < 0:
        raise ValueError("seed_slot must be a non-negative integer")
    if not isinstance(purpose, str) or not purpose.strip():
        raise ValueError("purpose must be a non-empty string")
    if method_id is not None and (
        not isinstance(method_id, str) or not method_id.strip()
    ):
        raise ValueError("method_id must be a non-empty string when supplied")
    digest = hashlib.sha256(
        _canonical_seed_material(
            seed_namespace, episode_id, seed_slot, purpose, method_id
        )
    ).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False)


def validate_activation_order(
    activation_order: Sequence[str], task_ids: Sequence[str]
) -> tuple[str, ...]:
    """Validate and return a runtime order without changing the supplied sequence."""

    order = tuple(activation_order)
    expected = tuple(task_ids)
    if any(not isinstance(task_id, str) or not task_id for task_id in order):
        raise ValueError("activation_order entries must be non-empty strings")
    if len(order) != len(set(order)):
        raise ValueError("activation_order must be a permutation without duplicates")
    if set(order) != set(expected) or len(order) != len(expected):
        raise ValueError("activation_order must be a permutation of the episode tasks")
    return order


def activation_order_checksum(activation_order: Sequence[str]) -> str:
    """Hash the canonical JSON representation of a runtime activation order."""

    order = tuple(activation_order)
    payload = json.dumps(list(order), ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RuntimeRunSpec:
    """Immutable controls for one runtime execution of one frozen episode."""

    protocol_version: str
    seed_namespace: str
    seed_slot: int
    effective_seed: int
    activation_order: tuple[str, ...]
    method_id: str
    gamma: float
    solver_config: Mapping[str, Any]
    protocol_checksum: str = ""
    method_registry_checksum: str = ""
    repetition_index: int | None = None
    _loaded_protocol: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.protocol_version, str) or not self.protocol_version.strip():
            raise ValueError("protocol_version must be a non-empty string")
        if self.protocol_version not in {"runtime-v1", "legacy-compatibility-v1"}:
            if not re.fullmatch(r"[0-9a-f]{64}", self.protocol_checksum):
                raise ValueError(
                    "production RuntimeRunSpec requires a protocol_checksum"
                )
            if self.protocol_version == "runtime-confirmatory-v2" and not re.fullmatch(
                r"[0-9a-f]{64}", self.method_registry_checksum
            ):
                raise ValueError(
                    "production RuntimeRunSpec requires a method_registry_checksum"
                )
            if self.repetition_index is None:
                raise ValueError(
                    "production RuntimeRunSpec requires a repetition_index"
                )
        elif self.protocol_checksum and not re.fullmatch(
            r"[0-9a-f]{64}", self.protocol_checksum
        ):
            raise ValueError("protocol_checksum must be a sha256 hex digest")
        elif self.method_registry_checksum and not re.fullmatch(
            r"[0-9a-f]{64}", self.method_registry_checksum
        ):
            raise ValueError("method_registry_checksum must be a sha256 hex digest")
        if self.repetition_index is not None and (
            isinstance(self.repetition_index, bool)
            or not isinstance(self.repetition_index, int)
            or self.repetition_index < 0
        ):
            raise ValueError("repetition_index must be a non-negative integer")
        if not isinstance(self.seed_namespace, str) or not self.seed_namespace.strip():
            raise ValueError("seed_namespace must be a non-empty string")
        if not isinstance(self.seed_slot, int) or isinstance(self.seed_slot, bool) or self.seed_slot < 0:
            raise ValueError("seed_slot must be a non-negative integer")
        if not isinstance(self.effective_seed, int) or isinstance(self.effective_seed, bool):
            raise TypeError("effective_seed must be an integer")
        if not isinstance(self.method_id, str) or not self.method_id.strip():
            raise ValueError("method_id must be a non-empty string")
        if isinstance(self.gamma, bool) or not isinstance(self.gamma, (int, float)):
            raise TypeError("gamma must be a real number")
        if not math.isfinite(float(self.gamma)) or self.gamma < 0:
            raise ValueError("gamma must be finite and non-negative")
        validate_activation_order(self.activation_order, self.activation_order)
        if not self.activation_order:
            raise ValueError("activation_order must contain at least one task")
        if not isinstance(self.solver_config, (Mapping, SolverConfig)):
            raise TypeError("solver_config must be a mapping")
        if isinstance(self.solver_config, SolverConfig):
            frozen_solver_config = self.solver_config.to_json()
        else:
            try:
                frozen_solver_config = dict(self.solver_config)
            except (TypeError, ValueError) as error:
                raise TypeError("solver_config must be a mapping or SolverConfig") from error
        try:
            json.dumps(frozen_solver_config, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError) as error:
            raise TypeError("solver_config must be JSON-serializable") from error
        if self.method_id == "ilp":
            required = {
                "backend", "solver_time_limit_seconds", "process_time_limit_seconds",
                "threads", "logical_solver_seed", "relative_gap",
            }
            missing = required - set(frozen_solver_config)
            if missing:
                raise ValueError(
                    f"ILP RuntimeRunSpec requires explicit solver settings: {sorted(missing)}"
                )
            frozen_solver_config = SolverConfig.from_json(frozen_solver_config).to_json()
        object.__setattr__(self, "activation_order", tuple(self.activation_order))
        object.__setattr__(self, "solver_config", MappingProxyType(frozen_solver_config))

    @classmethod
    def from_protocol(
        cls,
        protocol: Any,
        *,
        episode_id: str,
        task_ids: Sequence[str],
        method_id: str,
        gamma: float,
        seed_slot: int,
        repetition_index: int,
        solver_config: Mapping[str, Any] | None = None,
    ) -> "RuntimeRunSpec":
        """Construct runtime controls exclusively from a loaded protocol.

        The manifest is intentionally absent from this interface.  Its seed and
        activation order remain construction provenance and cannot become runtime
        controls through this factory.
        """

        from .protocol import RuntimeProtocol
        from .protocol import method_registry_checksum

        if not isinstance(protocol, RuntimeProtocol):
            raise TypeError("protocol must be a RuntimeProtocol")
        if not isinstance(episode_id, str) or not episode_id.strip():
            raise ValueError("episode_id must be a non-empty string")
        protocol.validate_method(method_id)
        protocol.validate_gamma(gamma)
        protocol._validate_slot(seed_slot)
        if (
            isinstance(repetition_index, bool)
            or not isinstance(repetition_index, int)
            or repetition_index < 0
            or repetition_index >= protocol.repetitions
        ):
            raise ValueError(f"repetition_index is not registered: {repetition_index}")

        order = protocol.activation_order(episode_id, task_ids, seed_slot)
        effective_solver_config: dict[str, Any]
        if method_id == "ilp":
            policy = protocol.ilp["logical_solver_seed_policy"]
            if policy != "sha256_episode_slot_v1":
                raise ValueError(f"unsupported logical solver seed policy: {policy}")
            effective_solver_config = {
                key: value
                for key, value in protocol.ilp.items()
                if key != "logical_solver_seed_policy"
            }
            effective_solver_config["logical_solver_seed"] = protocol.seed_for(
                episode_id,
                seed_slot,
                "solver",
                repetition_index=repetition_index,
            )
            if solver_config is not None:
                supplied = dict(solver_config)
                for key, value in supplied.items():
                    if key in effective_solver_config and value != effective_solver_config[key]:
                        raise ValueError(
                            f"solver_config[{key!r}] does not match the runtime protocol"
                        )
                effective_solver_config.update(supplied)
        else:
            effective_solver_config = dict(solver_config or {})

        return cls(
            protocol_version=protocol.protocol_version,
            seed_namespace=protocol.seed_namespace,
            seed_slot=seed_slot,
            effective_seed=protocol.runtime_seed_for(
                episode_id, seed_slot, method_id, repetition_index
            ),
            activation_order=order,
            method_id=method_id,
            gamma=gamma,
            solver_config=effective_solver_config,
            protocol_checksum=protocol.checksum,
            method_registry_checksum=method_registry_checksum(protocol),
            repetition_index=repetition_index,
            _loaded_protocol=protocol,
        )

    @property
    def loaded_protocol(self) -> Any:
        """The validated protocol used by ``from_protocol``, if any."""

        return self._loaded_protocol

    def validate_against_protocol(
        self,
        protocol: Any,
        *,
        episode_id: str,
        task_ids: Sequence[str],
    ) -> None:
        """Recompute protocol-derived controls and reject dataclass tampering."""

        from .protocol import RuntimeProtocol
        from .protocol import method_registry_checksum

        if not isinstance(protocol, RuntimeProtocol):
            raise TypeError("protocol must be a RuntimeProtocol")
        if self.protocol_version != protocol.protocol_version:
            raise ValueError("runtime protocol version does not match loaded RuntimeProtocol")
        if self.protocol_checksum != protocol.checksum:
            raise ValueError("runtime protocol checksum does not match loaded RuntimeProtocol")
        expected_registry_checksum = method_registry_checksum(protocol)
        if self.method_registry_checksum != expected_registry_checksum:
            raise ValueError(
                "method registry checksum does not match loaded RuntimeProtocol"
            )
        protocol.validate_method(self.method_id)
        protocol.validate_gamma(self.gamma)
        protocol._validate_slot(self.seed_slot)
        protocol._validate_repetition(self.repetition_index)

        expected_seed = protocol.runtime_seed_for(
            episode_id,
            self.seed_slot,
            self.method_id,
            self.repetition_index,
        )
        expected_order = protocol.activation_order(
            episode_id, task_ids, self.seed_slot
        )
        if self.effective_seed != expected_seed:
            raise ValueError(
                "runtime effective_seed is not protocol-derived for this cell"
            )
        if self.activation_order != expected_order:
            raise ValueError(
                "runtime activation_order is not protocol-derived for this cell"
            )

    def seed_for(
        self, episode_id: str, purpose: str, *, method_id: str | None = None
    ) -> int:
        """Derive a domain-separated stream seed from this runtime identity."""

        if self.repetition_index is not None:
            purpose = f"{purpose}/repetition/{self.repetition_index}"
        return derive_runtime_seed(
            self.seed_namespace,
            episode_id,
            self.seed_slot,
            purpose,
            method_id=method_id,
        )

    @property
    def order_checksum(self) -> str:
        return activation_order_checksum(self.activation_order)

    def to_json(self) -> dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "seed_namespace": self.seed_namespace,
            "seed_slot": self.seed_slot,
            "effective_seed": self.effective_seed,
            "activation_order": list(self.activation_order),
            "activation_order_checksum": self.order_checksum,
            "method_id": self.method_id,
            "gamma": self.gamma,
            "solver_config": dict(self.solver_config),
            "protocol_checksum": self.protocol_checksum,
            "method_registry_checksum": self.method_registry_checksum,
            "repetition_index": self.repetition_index,
        }

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "RuntimeRunSpec":
        spec = cls(
            protocol_version=payload["protocol_version"],
            seed_namespace=payload["seed_namespace"],
            seed_slot=payload["seed_slot"],
            effective_seed=payload["effective_seed"],
            activation_order=tuple(payload["activation_order"]),
            method_id=payload["method_id"],
            gamma=payload["gamma"],
            solver_config=payload.get("solver_config", {}),
            protocol_checksum=payload.get("protocol_checksum", ""),
            method_registry_checksum=payload.get("method_registry_checksum", ""),
            repetition_index=payload.get("repetition_index"),
        )
        if payload.get("activation_order_checksum", spec.order_checksum) != spec.order_checksum:
            raise ValueError("activation_order_checksum does not match activation_order")
        return spec

    @property
    def checksum(self) -> str:
        payload = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
