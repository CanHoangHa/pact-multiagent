"""Minimal configuration for the pure game and pricing model."""

from __future__ import annotations

from dataclasses import dataclass

from ._validation import _validate_nonnegative_finite


@dataclass(frozen=True)
class GameConfig:
    gamma: float = 1.0

    def __post_init__(self) -> None:
        _validate_nonnegative_finite(self.gamma, "gamma")
