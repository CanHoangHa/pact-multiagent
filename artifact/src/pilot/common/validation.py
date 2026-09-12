"""Validation primitives shared by every P0 execution adapter."""

from __future__ import annotations

import math
import re
from typing import cast

from .. import p0
from ..p0_types import ObservationStatus


class AdapterError(ValueError):
    """An adapter error carrying the P0 status reported to the runner."""

    def __init__(self, message: str, status: ObservationStatus = "environment_error") -> None:
        super().__init__(message)
        self.status = status


def require(condition: object, message: str,
            status: ObservationStatus = "environment_error") -> None:
    """Raise ``AdapterError`` with the requested P0 status when validation fails."""
    if not condition:
        raise AdapterError(message, status)


def positive(value: object, label: str) -> int | float:
    """Validate and return a positive finite numeric setting."""
    require(type(value) in (int, float) and math.isfinite(value) and value > 0,
            f"{label} must be a positive finite number")
    return cast(int | float, value)


def argv(value: object, label: str) -> list[str]:
    """Validate a subprocess argument list; shell command strings are unsupported."""
    require(isinstance(value, list) and value and
            all(isinstance(item, str) and item and "\x00" not in item for item in value),
            f"{label} must be a nonempty argv list (shell strings are not supported)")
    return cast(list[str], value)


def safe_path(value: object) -> str:
    """Validate a cross-platform, repository-relative editable path."""
    try:
        path = p0.relative_file(value)
    except p0.P0Error as exc:
        raise AdapterError(str(exc), "footprint_violation") from exc
    parts = path.split("/")
    require(not any(part.casefold() == ".git" for part in parts),
            "Git metadata is not an editable repository file", "footprint_violation")
    require(not any(re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)
                    for part in parts), "Windows device paths are unsupported", "footprint_violation")
    return path
