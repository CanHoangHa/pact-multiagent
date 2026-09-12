"""Structural interface implemented by P0 model-provider drivers."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..p0_types import DriverInput, DriverResponse


@runtime_checkable
class Driver(Protocol):
    """Generate a validated edit proposal for one adapter request."""

    def generate(self, driver_input: DriverInput) -> DriverResponse:
        """Return edits and measured usage without changing a repository directly."""
        ...
