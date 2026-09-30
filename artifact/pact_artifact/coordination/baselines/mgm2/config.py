from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class MGM2Config:
    """Frozen controls for the extension run (not a replacement protocol)."""

    offer_probability: float = 0.5
    max_cycles: int = 32
    no_change_cycles: int | None = 8
    tie_tolerance: float = 1e-12
    tie_policy: str = "smallest_participant_v1"
    evaluation_budget_policy: str = "cycle_limit_candidate_diagnostic_v1"
    message_accounting: str = "point_to_point_logical_messages_v1"
    provenance: str = "MGM-2 local reimplementation from Pearce & Tambe (2007)"

    def __post_init__(self) -> None:
        if not 0.0 <= self.offer_probability <= 1.0:
            raise ValueError("offer_probability must be in [0, 1]")
        if self.max_cycles <= 0:
            raise ValueError("max_cycles must be positive")
        if self.no_change_cycles is not None and self.no_change_cycles <= 0:
            raise ValueError("no_change_cycles must be positive when supplied")
        if self.tie_tolerance < 0.0:
            raise ValueError("tie_tolerance must be non-negative")
        if not isinstance(self.tie_policy, str) or not self.tie_policy.strip():
            raise ValueError("tie_policy must be a non-empty string")
        if self.evaluation_budget_policy != "cycle_limit_candidate_diagnostic_v1":
            raise ValueError("unsupported MGM-2 evaluation_budget_policy")
        if self.message_accounting != "point_to_point_logical_messages_v1":
            raise ValueError("unsupported MGM-2 message_accounting")

    @classmethod
    def from_yaml(cls, path: str | Path) -> "MGM2Config":
        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        values = payload.get("mgm2")
        if not isinstance(values, dict):
            raise ValueError(f"{path} must contain an 'mgm2' mapping")
        no_change = values.get("no_change_cycles")
        return cls(
            offer_probability=float(values["offer_probability"]),
            max_cycles=int(values["max_cycles"]),
            no_change_cycles=None if no_change is None else int(no_change),
            tie_tolerance=float(values["tie_tolerance"]),
            tie_policy=str(values.get("tie_policy", "smallest_participant_v1")),
            evaluation_budget_policy=str(values.get("evaluation_budget_policy", "cycle_limit_candidate_diagnostic_v1")),
            message_accounting=str(values.get("message_accounting", "point_to_point_logical_messages_v1")),
        )

    def to_json(self) -> dict[str, object]:
        return {
            "offer_probability": self.offer_probability,
            "max_cycles": self.max_cycles,
            "no_change_cycles": self.no_change_cycles,
            "tie_tolerance": self.tie_tolerance,
            "tie_policy": self.tie_policy,
            "evaluation_budget_policy": self.evaluation_budget_policy,
            "message_accounting": self.message_accounting,
        }

    @property
    def config_hash(self) -> str:
        encoded = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
