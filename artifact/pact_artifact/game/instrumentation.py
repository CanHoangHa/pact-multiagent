"""O(1) event records; persistence belongs to caller-provided sinks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from threading import Lock
from typing import Protocol

from .types import AgentId, Bundle


class CommitMode(Enum):
    NONE = "none"
    CAS = "cas"
    TICKET = "ticket"


@dataclass(frozen=True)
class CasAbort:
    """One optimistic commit rejected because the read version became stale."""

    attempt: int
    selected_bundle: Bundle
    selected_cost: float


@dataclass(frozen=True)
class ActivationEvent:
    """One activation observed by ``PactEngine.run``.

    ``scored_current_bundle`` belongs to the scoring snapshot. For successful
    commits, ``committed_from_bundle`` is the bundle actually replaced; for no
    commit, it equals the scored bundle. The two may differ under stale ticket
    fallback, whose potential/system deltas are therefore unknown.
    """

    activation: int
    agent: AgentId
    temperature: float
    epsilon: float
    scored_current_bundle: Bundle
    committed_from_bundle: Bundle
    selected_bundle: Bundle
    commit_mode: CommitMode
    cas_failures: int
    cas_aborts: tuple[CasAbort, ...]
    scored_current_cost: float
    scored_selected_cost: float
    potential_delta: float | None
    system_cost_delta: float | None

    @property
    def committed(self) -> bool:
        return self.commit_mode is not CommitMode.NONE

    @property
    def moved(self) -> bool:
        return self.committed and self.committed_from_bundle != self.selected_bundle

    @property
    def scored_cost_delta(self) -> float:
        return self.scored_selected_cost - self.scored_current_cost


class ActivationSink(Protocol):
    """Receives activation events in the order observed by ``PactEngine.run``."""

    def record(self, event: ActivationEvent) -> None:
        ...


class InMemoryActivationSink:
    def __init__(self) -> None:
        self._events: list[ActivationEvent] = []
        self._lock = Lock()

    def record(self, event: ActivationEvent) -> None:
        if not isinstance(event, ActivationEvent):
            raise TypeError("event must be an ActivationEvent")
        with self._lock:
            self._events.append(event)

    @property
    def events(self) -> tuple[ActivationEvent, ...]:
        with self._lock:
            return tuple(self._events)
