"""Canonical JSONL trace: versioned events, payload contract, deterministic writer."""

from .events import (
    EVENT_SCHEMA_VERSION,
    EVENT_TYPES,
    FAILURE_CODES,
    OUTCOMES,
    CanonicalEvent,
)
from .schema import (
    EVENT_CONTRACTS,
    EventContract,
    RunIdentity,
    is_canonical_resource,
    validate_payload,
)
from .writer import JsonlTraceWriter, counting_clock, read_trace

__all__ = [
    "EVENT_CONTRACTS",
    "EVENT_SCHEMA_VERSION",
    "EVENT_TYPES",
    "FAILURE_CODES",
    "OUTCOMES",
    "CanonicalEvent",
    "EventContract",
    "JsonlTraceWriter",
    "RunIdentity",
    "counting_clock",
    "is_canonical_resource",
    "read_trace",
    "validate_payload",
]
