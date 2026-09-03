"""Minimal configuration for the pure game and pricing model."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class GameConfig:
    gamma: float = 1.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.gamma) or self.gamma < 0:
            raise ValueError("gamma must be finite and non-negative")
