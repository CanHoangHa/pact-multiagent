from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class ALNSConfig:
    destroy_fraction: float = 0.20
    start_temperature: float = 1.0
    end_temperature: float = 1e-3
    # Exponential cooling reaches the configured end temperature over the
    # registered 64-iteration horizon (1e-3 ** 1/64 ~= 0.898).
    cooling: float = 0.89817
    roulette_decay: float = 0.80
    operator_scores: tuple[float, float, float, float] = (5.0, 2.0, 1.0, 0.0)
    destroy_operators: tuple[str, ...] = (
        "random_removal",
        "congestion_hotspot_removal",
        "conflict_hotspot_removal",
    )
    repair_operators: tuple[str, ...] = ("greedy_insertion", "regret_2_insertion")
    max_iterations: int = 64
    tie_policy: str = "placement_sort_key_v1"
    budget_policy: str = "completed_iterations_v1"
    repair_scoring: str = "exact_partial_incremental_marginal_v1"
    full_objective_policy: str = "canonical_complete_allocation_v1"
    provenance: str = "alns 7.0.0 framework; PACT state/operators are local"

    def __post_init__(self) -> None:
        if not 0.0 < self.destroy_fraction <= 1.0:
            raise ValueError("destroy_fraction must be in (0, 1]")
        if not 0.0 < self.end_temperature <= self.start_temperature:
            raise ValueError("temperatures must satisfy 0 < end <= start")
        if not 0.0 < self.cooling <= 1.0:
            raise ValueError("cooling must be in (0, 1]")
        if not 0.0 <= self.roulette_decay <= 1.0:
            raise ValueError("roulette_decay must be in [0, 1]")
        if len(self.operator_scores) != 4 or any(score < 0 for score in self.operator_scores):
            raise ValueError("operator_scores must contain four non-negative values")
        if not self.destroy_operators or not self.repair_operators:
            raise ValueError("at least one destroy and repair operator are required")
        if len(set(self.destroy_operators)) != len(self.destroy_operators):
            raise ValueError("destroy_operators must not contain duplicates")
        if len(set(self.repair_operators)) != len(self.repair_operators):
            raise ValueError("repair_operators must not contain duplicates")
        if self.max_iterations <= 0:
            raise ValueError("max_iterations must be positive")
        if not isinstance(self.tie_policy, str) or not self.tie_policy.strip():
            raise ValueError("tie_policy must be a non-empty string")
        for name in ("budget_policy", "repair_scoring", "full_objective_policy"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")

    @classmethod
    def from_yaml(cls, path: str | Path) -> "ALNSConfig":
        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        values = payload.get("alns")
        if not isinstance(values, dict):
            raise ValueError(f"{path} must contain an 'alns' mapping")
        return cls(
            destroy_fraction=float(values["destroy_fraction"]),
            start_temperature=float(values["start_temperature"]),
            end_temperature=float(values["end_temperature"]),
            cooling=float(values["cooling"]),
            roulette_decay=float(values["roulette_decay"]),
            operator_scores=tuple(float(value) for value in values["operator_scores"]),
            destroy_operators=tuple(str(value) for value in values["destroy_operators"]),
            repair_operators=tuple(str(value) for value in values["repair_operators"]),
            max_iterations=int(values["max_iterations"]),
            tie_policy=str(values.get("tie_policy", "placement_sort_key_v1")),
            budget_policy=str(values.get("budget_policy", "completed_iterations_v1")),
            repair_scoring=str(values.get("repair_scoring", "exact_partial_incremental_marginal_v1")),
            full_objective_policy=str(values.get("full_objective_policy", "canonical_complete_allocation_v1")),
        )

    def to_json(self) -> dict[str, object]:
        return {
            "destroy_fraction": self.destroy_fraction,
            "start_temperature": self.start_temperature,
            "end_temperature": self.end_temperature,
            "cooling": self.cooling,
            "roulette_decay": self.roulette_decay,
            "operator_scores": list(self.operator_scores),
            "destroy_operators": list(self.destroy_operators),
            "repair_operators": list(self.repair_operators),
            "max_iterations": self.max_iterations,
            "tie_policy": self.tie_policy,
            "budget_policy": self.budget_policy,
            "repair_scoring": self.repair_scoring,
            "full_objective_policy": self.full_objective_policy,
        }

    @property
    def config_hash(self) -> str:
        encoded = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
