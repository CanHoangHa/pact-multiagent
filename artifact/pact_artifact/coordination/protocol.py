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
EXACT_REFERENCE_MAX_TASKS = 16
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
        "cell_policy",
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
        "evidence_class",
        "estimand_lock_version",
        "endpoint_metric",
        "manifest_collapse_rule",
        "repository_aggregation_rule",
        "missing_data_rule",
        "duplicate_cell_policy",
        "exact_reference_max_tasks",
        "primary_cell_plan_family",
        "sensitivity_cell_plan_family",
        "sensitivity_gammas",
        "sample_size_adaptation",
        "baseline_tie_breaking_policy",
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
APPROVED_RUNTIME_PROTOCOL_CHECKSUMS = MappingProxyType(
    {
        "runtime-confirmatory-v2": (
            "5f63f9b2f8dd214045a5016c52c2dabfbdba21511d88666a0197b5d21aecb33d"
        ),
        "runtime-confirmatory-v3": (
            "10861de3457f87e821d2894491b77336d8cc22b9ab802603082414550d3d9168"
        ),
        "runtime-confirmatory-v4": (
            "ab9598b52fd2244b6f01d281170fbcb6c6fb3aa0c98872dd1c16ff8a1dcdc4a9"
        ),
        "runtime-confirmatory-v5": (
            "0ab188796023facd3c6065ecc2e9344051c8740ee0b4c34fe21f6e8eec177805"
        ),
    }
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

    def __post_init__(self) -> None:
        object.__setattr__(self, "seed_slots", tuple(self.seed_slots))
        object.__setattr__(self, "gamma_sweep", tuple(self.gamma_sweep))
        object.__setattr__(self, "primary_methods", tuple(self.primary_methods))
        object.__setattr__(self, "ablation_methods", tuple(self.ablation_methods))
        ilp = _require_mapping(self.ilp, "ilp")
        analysis = _require_mapping(self.analysis, "analysis")
        object.__setattr__(self, "ilp", _freeze_mapping(ilp))
        object.__setattr__(self, "analysis", _freeze_mapping(analysis))
        _require_string(self.protocol_version, "protocol_version")
        _require_string(self.seed_namespace, "seed_namespace")
        if not self.seed_slots or len(set(self.seed_slots)) != len(self.seed_slots):
            raise ValueError("seed_slots must be a non-empty sequence of unique slots")
        if any(isinstance(slot, bool) or not isinstance(slot, int) or slot < 0 for slot in self.seed_slots):
            raise ValueError("seed_slots must contain non-negative integers")
        _require_positive_int(self.repetitions, "repetitions")
        _require_string(self.activation_order_policy, "activation_order_policy")
        _require_string(self.tie_breaking_policy, "tie_breaking_policy")
        if (
            self.protocol_version == "runtime-confirmatory-v5"
            and self.tie_breaking_policy != "method_registered_v1"
        ):
            raise ValueError(
                "runtime-confirmatory-v5 requires the registered per-method "
                "tie-breaking policy"
            )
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
        if self.protocol_version in {
            "runtime-confirmatory-v1",
            "runtime-confirmatory-v2",
            "runtime-confirmatory-v3",
            "runtime-confirmatory-v4",
            "runtime-confirmatory-v5",
        }:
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
        self._validate_analysis(
            self.analysis,
            protocol_version=self.protocol_version,
            primary_gamma=self.primary_gamma,
            gamma_sweep=self.gamma_sweep,
        )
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
        cell_policy = ilp.get("cell_policy", "full_grid")
        if cell_policy not in {"full_grid", "one_per_episode"}:
            raise ValueError("ilp.cell_policy must be 'full_grid' or 'one_per_episode'")

    @staticmethod
    def _validate_analysis(
        analysis: Mapping[str, Any],
        *,
        protocol_version: str,
        primary_gamma: float,
        gamma_sweep: Sequence[float],
    ) -> None:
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
        if protocol_version == "runtime-confirmatory-v5":
            required_v5 = {
                "evidence_class": "confirmatory",
                "estimand_lock_version": "v1",
                "endpoint_metric": "modeled_social_cost",
                "manifest_collapse_rule": "mean_within_manifest",
                "repository_aggregation_rule": "mean_then_repository_bootstrap",
                "missing_data_rule": "complete_registered_pairs",
                "duplicate_cell_policy": "reject",
                "exact_reference_max_tasks": EXACT_REFERENCE_MAX_TASKS,
                "primary_cell_plan_family": "primary_gamma",
                "sensitivity_cell_plan_family": "preregistered_sensitivity",
            }
            for key, expected in required_v5.items():
                if analysis.get(key) != expected:
                    raise ValueError(
                        f"analysis.{key} must equal {expected!r} for "
                        "runtime-confirmatory-v5"
                    )
            tie_breaking = analysis.get("baseline_tie_breaking_policy")
            expected_tie_breaking = {
                "independent_choice": "task_local_sha256_seeded_v1",
                "fixed_order_greedy": "numeric_placement_order_v1",
                "conflict_aware_greedy": "numeric_placement_order_v1",
                "central_greedy": "numeric_placement_order_v1",
                "ilp": "solver_deterministic_seeded_v1",
            }
            if dict(tie_breaking or {}) != expected_tie_breaking:
                raise ValueError(
                    "analysis.baseline_tie_breaking_policy must match the "
                    "registered baseline implementations"
                )
            sensitivity = analysis.get("sensitivity_gammas")
            if not isinstance(sensitivity, (list, tuple)):
                raise ValueError("analysis.sensitivity_gammas must be a sequence")
            expected_sensitivity = tuple(
                gamma for gamma in gamma_sweep if gamma != primary_gamma
            )
            if tuple(float(gamma) for gamma in sensitivity) != expected_sensitivity:
                raise ValueError(
                    "analysis.sensitivity_gammas must contain the preregistered "
                    "non-primary gamma values in protocol order"
                )
            sample_rule = analysis.get("sample_size_adaptation")
            if not isinstance(sample_rule, Mapping):
                raise ValueError("analysis.sample_size_adaptation must be a mapping")
            expected_rule_keys = {
                "blinded_variance_only",
                "allowed_actions",
                "k_min",
                "k_max",
                "block_size",
                "minimum_effect",
                "critical_value_alpha",
                "critical_value_power",
            }
            if set(sample_rule) != expected_rule_keys:
                raise ValueError(
                    "analysis.sample_size_adaptation has missing or unknown keys"
                )
            if sample_rule["blinded_variance_only"] is not True:
                raise ValueError(
                    "sample-size adaptation must use blinded variance only"
                )
            if tuple(sample_rule["allowed_actions"]) != ("keep", "increase"):
                raise ValueError(
                    "sample-size adaptation may only keep or increase sample size"
                )
            k_min = _require_positive_int(
                sample_rule["k_min"], "analysis.sample_size_adaptation.k_min"
            )
            k_max = _require_positive_int(
                sample_rule["k_max"], "analysis.sample_size_adaptation.k_max"
            )
            if k_max < k_min:
                raise ValueError("sample-size adaptation k_max must be >= k_min")
            _require_positive_int(
                sample_rule["block_size"],
                "analysis.sample_size_adaptation.block_size",
            )
            for key in (
                "minimum_effect",
                "critical_value_alpha",
                "critical_value_power",
            ):
                value = _require_finite_number(
                    sample_rule[key],
                    f"analysis.sample_size_adaptation.{key}",
                )
                if value <= 0:
                    raise ValueError(
                        f"analysis.sample_size_adaptation.{key} must be positive"
                    )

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
            if method_id not in self.primary_methods + self.ablation_methods:
                from .methods import EXTENSION_METHODS
                if method_id not in EXTENSION_METHODS:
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

        if method_id not in self.primary_methods + self.ablation_methods:
            from .methods import EXTENSION_METHODS
            if method_id not in EXTENSION_METHODS:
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


def require_approved_runtime_protocol(protocol: RuntimeProtocol) -> None:
    """Fail closed unless ``protocol`` is an approved checked-in contract."""

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    expected = APPROVED_RUNTIME_PROTOCOL_CHECKSUMS.get(protocol.protocol_version)
    if expected is None or protocol.checksum != expected:
        raise ValueError(
            "production RuntimeRunSpec requires the approved checked-in protocol"
        )


def approved_solver_profile(protocol: RuntimeProtocol) -> Mapping[str, Any]:
    """Return immutable solver controls from an approved protocol artifact."""

    require_approved_runtime_protocol(protocol)
    return protocol.ilp


def method_registry_checksum(protocol: RuntimeProtocol) -> str:
    """Hash the protocol registry together with the runnable implementation registry."""

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    from .methods import RUNNABLE_METHODS

    registry = [
        {
            "method_id": method_id,
            "module": factory.__module__,
            "qualname": factory.__qualname__,
        }
        for method_id, factory in RUNNABLE_METHODS.items()
    ]
    payload = {
        "primary_methods": protocol.primary_methods,
        "ablation_methods": protocol.ablation_methods,
        "runnable_methods": registry,
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def extension_method_registry_checksum(
    protocol: RuntimeProtocol, *, method_config_hash: str | None = None,
    bound_method_id: str | None = None,
) -> str:
    """Hash the extension execution identity without changing frozen v5.

    Module/class names alone are not a source identity: an edited operator can
    retain both names.  Include the loaded source bytes, method config hash and
    optional framework distribution identity in this additive checksum.
    """

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    from .methods import EXTENSION_METHODS

    import importlib
    from importlib import metadata as package_metadata

    source_package_by_method = {
        "alns": "pact_artifact.coordination.baselines.alns",
        "dgls": "pact_artifact.coordination.baselines.dgls",
    }
    registry = []
    for method_name, factory in EXTENSION_METHODS.items():
        module = importlib.import_module(factory.__module__)
        source_modules = [module]
        try:
            baseline_package = source_package_by_method[method_name]
        except KeyError as error:
            raise ValueError(
                f"no source package mapping for extension method: {method_name}"
            ) from error
        for suffix in ("config", "solver", "operators", "state", "factorization", "penalties", "messages"):
            try:
                source_modules.append(importlib.import_module(f"{baseline_package}.{suffix}"))
            except ModuleNotFoundError:
                continue
        # Both adapters depend on the shared ledger/evaluator bridge.  Include
        # it in the extension identity so a change to budget accounting or the
        # canonical objective wiring cannot retain an old registry checksum.
        source_modules.append(
            importlib.import_module("pact_artifact.coordination.baselines.common")
        )
        source_hashes = {}
        repo_root = Path(__file__).resolve().parents[3]
        for source_module in source_modules:
            source_path = Path(source_module.__file__).resolve()
            try:
                source_name = str(source_path.relative_to(repo_root))
            except ValueError:
                source_name = source_path.name
            source_hashes[source_name] = hashlib.sha256(source_path.read_bytes()).hexdigest()
        instance = factory()
        config_hash = getattr(getattr(instance, "config", None), "config_hash", "")
        # The runtime spec may carry the actual YAML-bound hash.  Use it for
        # the method being identified while retaining defaults for the other
        # additive family member.
        if bound_method_id == method_name and method_config_hash:
            config_hash = method_config_hash
        registry.append({
            "method_id": method_name,
            "module": factory.__module__,
            "qualname": factory.__qualname__,
            "source_sha256": source_hashes,
            "config_hash": config_hash,
            "alns_version": package_metadata.version("alns") if method_name == "alns" and _package_available("alns") else None,
        })
    payload = {
        "base_protocol_checksum": protocol.checksum,
        "extension_methods": registry,
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _package_available(name: str) -> bool:
    from importlib import metadata as package_metadata

    try:
        package_metadata.version(name)
    except package_metadata.PackageNotFoundError:
        return False
    return True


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
        gamma_values = (
            (protocol.primary_gamma,)
            if method_id == "ilp" and protocol.ilp.get("cell_policy") == "one_per_episode"
            else protocol.gamma_sweep
        )
        seed_slots = (
            (protocol.seed_slots[0],)
            if method_id == "ilp" and protocol.ilp.get("cell_policy") == "one_per_episode"
            else protocol.seed_slots
        )
        repetitions = (
            1
            if method_id == "ilp" and protocol.ilp.get("cell_policy") == "one_per_episode"
            else protocol.repetitions
        )
        for gamma in gamma_values:
            protocol.validate_gamma(gamma)
            for seed_slot in seed_slots:
                for repetition_index in range(repetitions):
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
        ilp=_freeze_mapping(ilp),
        analysis=_freeze_mapping(analysis),
        _file_checksum=hashlib.sha256(raw).hexdigest(),
    )
