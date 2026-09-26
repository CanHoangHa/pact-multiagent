"""Deterministic append-only JSONL trace writer.

Determinism here means: given the same sequence of ``emit`` calls and the same clock,
the bytes on disk are identical.  The writer owns the sequence number so no caller can
produce a trace whose order depends on scheduling, and the clock is injectable so tests
and replays do not depend on wall time.  ``artifact/runs/`` is append-only raw evidence
(PLAN section 2), so the writer refuses to truncate an existing file.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from .events import CanonicalEvent
from .schema import RunIdentity


def counting_clock(step: float = 1.0, start: float = 0.0) -> Callable[[], float]:
    """A deterministic clock for tests and replays."""

    state = {"value": start - step}

    def tick() -> float:
        state["value"] += step
        return state["value"]

    return tick


class JsonlTraceWriter:
    """Writes canonical events for one run; one writer owns one file."""

    def __init__(
        self,
        path: str | Path,
        *,
        identity: RunIdentity,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.path = Path(path)
        if self.path.exists() and self.path.stat().st_size > 0:
            raise FileExistsError(
                f"{self.path} already holds trace evidence; runs are append-only and a "
                "new run must write a new file"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(identity, RunIdentity):
            raise TypeError("identity must be a RunIdentity")
        self.identity = identity
        self._clock = clock if clock is not None else counting_clock()
        self._sequence = 0
        self._stream = None

    def __enter__(self) -> "JsonlTraceWriter":
        self._stream = self.path.open("a", encoding="utf-8", newline="\n")
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._stream is not None:
            self._stream.flush()
            os.fsync(self._stream.fileno())
            self._stream.close()
            self._stream = None

    @property
    def events_written(self) -> int:
        return self._sequence

    def emit(
        self,
        event_type: str,
        *,
        outcome: str = "ok",
        task_id: str | None = None,
        action_id: str | None = None,
        resources: tuple[str, ...] = (),
        failure_code: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> CanonicalEvent:
        """Validate, stamp and append one event."""

        event = CanonicalEvent(
            schema_version=self.identity.trace_schema_version,
            run_id=self.identity.run_id,
            episode_id=self.identity.episode_id,
            method=self.identity.method,
            seed=self.identity.seed,
            manifest_checksum=self.identity.manifest_checksum,
            parameters_checksum=self.identity.parameters_checksum,
            seed_namespace=self.identity.seed_namespace,
            seed_slot=self.identity.seed_slot,
            activation_order_checksum=self.identity.activation_order_checksum,
            runtime_protocol_version=self.identity.runtime_protocol_version,
            protocol_checksum=self.identity.protocol_checksum,
            repetition_index=self.identity.repetition_index,
            construction_seed=self.identity.construction_seed,
            construction_activation_order_checksum=self.identity.construction_activation_order_checksum,
            method_registry_checksum=self.identity.method_registry_checksum,
            cell_plan_id=self.identity.cell_plan_id,
            cell_plan_family=self.identity.cell_plan_family,
            cell_plan_checksum=self.identity.cell_plan_checksum,
            bundle_checksum=self.identity.bundle_checksum,
            manifest_list_checksum=self.identity.manifest_list_checksum,
            bundle_generation_revision=self.identity.bundle_generation_revision,
            execution_revision=self.identity.execution_revision,
            repo_tree_checksum=self.identity.repo_tree_checksum,
            analysis_revision=self.identity.analysis_revision,
            execution_image=self.identity.execution_image,
            package_lock_checksum=self.identity.package_lock_checksum,
            package_set_checksum=self.identity.package_set_checksum,
            python_implementation=self.identity.python_implementation,
            python_version=self.identity.python_version,
            solver_identity_checksum=self.identity.solver_identity_checksum,
            inference_class=self.identity.inference_class,
            selection_identity_sha256=self.identity.selection_identity_sha256,
            selection_lock_checksum=self.identity.selection_lock_checksum,
            release_id=self.identity.release_id,
            release_checksum=self.identity.release_checksum,
            lock_checksum=self.identity.lock_checksum,
            lock_version=self.identity.lock_version,
            resource_contract_identity=self.identity.resource_contract_identity,
            sequence=self._sequence,
            timestamp=self._clock(),
            event_type=event_type,
            outcome=outcome,
            task_id=task_id,
            action_id=action_id,
            resources=tuple(resources),
            failure_code=failure_code,
            metadata=dict(metadata or {}),
        )
        if self._stream is None:
            raise RuntimeError("writer is not open; use it as a context manager")
        self._stream.write(event.serialize() + "\n")
        self._sequence += 1
        return event


def read_trace(path: str | Path) -> Iterator[CanonicalEvent]:
    """Read a trace back, enforcing schema and monotonic sequence."""

    expected = 0
    identity: tuple[str, ...] | None = None
    with Path(path).open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            line = line.strip()
            if not line:
                continue
            event = CanonicalEvent.from_json(json.loads(line))
            if event.sequence != expected:
                raise ValueError(
                    f"{path}:{line_number}: sequence {event.sequence} breaks "
                    f"monotonic order, expected {expected}"
                )
            stamp = (
                event.schema_version,
                event.run_id,
                event.episode_id,
                event.method,
                str(event.seed),
                event.manifest_checksum,
                event.parameters_checksum,
                event.seed_namespace,
                str(event.seed_slot),
                event.activation_order_checksum,
                event.runtime_protocol_version,
                event.protocol_checksum,
                str(event.repetition_index),
                str(event.construction_seed),
                event.construction_activation_order_checksum,
                event.method_registry_checksum,
                event.cell_plan_id,
                event.cell_plan_family,
                event.cell_plan_checksum,
                event.bundle_checksum,
                event.manifest_list_checksum,
                event.bundle_generation_revision,
                event.execution_revision,
                event.repo_tree_checksum,
                event.analysis_revision,
                event.execution_image,
                event.package_lock_checksum,
                event.package_set_checksum,
                event.python_implementation,
                event.python_version,
                event.solver_identity_checksum,
                event.inference_class,
                event.selection_identity_sha256,
                event.selection_lock_checksum,
                event.release_id,
                event.release_checksum,
                event.lock_checksum,
                str(event.lock_version),
                event.resource_contract_identity,
            )
            if identity is None:
                identity = stamp
            elif stamp != identity:
                raise ValueError(
                    f"{path}:{line_number}: run identity changes mid-trace; one trace "
                    "belongs to exactly one run"
                )
            expected += 1
            yield event
