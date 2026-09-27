from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class DGLSConfig:
    """Frozen confirmatory DGLS controls."""

    manner: str = "multiplicative"
    scope: str = "column"
    evaporate: float = 0.5
    qlm_epsilon: float = 1e-6
    max_rounds: int = 64
    numeric_type: str = "float64"
    initial_modifiers: str = "zero"
    initial_assignment: str = "seeded_random"
    candidate_tie: str = "lowest_stable_candidate_index"
    gain_tie: str = "highest_gain_then_lowest_stable_task_id"
    synchronized_updates: bool = True
    normalization: bool = False
    message_accounting: str = "point_to_point_logical_messages_v1"
    provenance: str = "clean-room implementation of Deng, Wang & An, AAAI 2026"

    def __post_init__(self) -> None:
        if self.manner not in {"additive", "multiplicative"}:
            raise ValueError("manner must be additive or multiplicative")
        if self.scope not in {"cell", "table", "row", "column"}:
            raise ValueError("unsupported DGLS penalty scope")
        if not 0.0 < self.evaporate < 1.0:
            raise ValueError("evaporate must be in (0, 1)")
        if self.qlm_epsilon < 0.0:
            raise ValueError("qlm_epsilon must be non-negative")
        if self.max_rounds <= 0:
            raise ValueError("max_rounds must be positive")
        if self.numeric_type != "float64":
            raise ValueError("production DGLS uses float64")
        if self.initial_modifiers != "zero":
            raise ValueError("production DGLS starts with zero modifiers")
        if self.initial_assignment != "seeded_random":
            raise ValueError("production DGLS uses seeded random initialization")
        if not self.synchronized_updates:
            raise ValueError("production DGLS requires synchronized updates")
        if self.normalization:
            raise ValueError("production DGLS has normalization disabled")
        if self.message_accounting != "point_to_point_logical_messages_v1":
            raise ValueError("unsupported message accounting")

    @classmethod
    def from_yaml(cls, path: str | Path) -> "DGLSConfig":
        payload = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        values = payload.get("dgls")
        if not isinstance(values, dict):
            raise ValueError(f"{path} must contain a 'dgls' mapping")
        return cls(
            manner=str(values["manner"]),
            scope=str(values["scope"]),
            evaporate=float(values["evaporate"]),
            qlm_epsilon=float(values["qlm_epsilon"]),
            max_rounds=int(values["max_rounds"]),
            numeric_type=str(values.get("numeric_type", "float64")),
            initial_modifiers=str(values.get("initial_modifiers", "zero")),
            initial_assignment=str(values.get("initial_assignment", "seeded_random")),
            candidate_tie=str(values.get("candidate_tie", "lowest_stable_candidate_index")),
            gain_tie=str(values.get("gain_tie", "highest_gain_then_lowest_stable_task_id")),
            synchronized_updates=bool(values.get("synchronized_updates", True)),
            normalization=bool(values.get("normalization", False)),
            message_accounting=str(values.get("message_accounting", "point_to_point_logical_messages_v1")),
        )

    def to_json(self) -> dict[str, object]:
        return {
            "manner": self.manner,
            "scope": self.scope,
            "evaporate": self.evaporate,
            "qlm_epsilon": self.qlm_epsilon,
            "max_rounds": self.max_rounds,
            "numeric_type": self.numeric_type,
            "initial_modifiers": self.initial_modifiers,
            "initial_assignment": self.initial_assignment,
            "candidate_tie": self.candidate_tie,
            "gain_tie": self.gain_tie,
            "synchronized_updates": self.synchronized_updates,
            "normalization": self.normalization,
            "message_accounting": self.message_accounting,
        }

    @property
    def config_hash(self) -> str:
        encoded = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
