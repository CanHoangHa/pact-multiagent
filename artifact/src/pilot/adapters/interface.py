"""Structural interface implemented by P0 execution adapters."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..p0_types import Observation


@runtime_checkable
class ExecutionAdapter(Protocol):
    """Materialize and evaluate one runner request without changing its JSON contract."""

    def execute(self, request: object) -> Observation:
        """Return one validated observation for a task/footprint/seed request."""
        ...
