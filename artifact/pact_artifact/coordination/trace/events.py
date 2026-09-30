"""Versioned canonical trace events.

Field list from ``docs/PLAN.md`` section 7.3.  Two properties matter more than the
field names:

* the sequence number is assigned by the writer and is monotonic within a run, so a
  trace can be ordered without trusting a clock;
* ``metadata`` must be sufficient to *recompute* a metric, not merely restate one.  An
  event that records "cost = 12.5" and nothing else cannot be audited; one that records
  the committed placement and the occupancies it was scored against can.

This module is method-neutral: it knows nothing about prices, coordinators or
comparators, so no method can smuggle a metric into the trace format.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Mapping

from .schema import (
    EVENT_CONTRACTS,
    LEGACY_EVENT_SCHEMA_VERSION,
    RunIdentity,
    SUPPORTED_EVENT_SCHEMA_VERSIONS,
    TRACE_SCHEMA_VERSION,
    TRACE_ENVIRONMENT_FIELDS,
    validate_payload,
)

#: Bumped whenever the event field set or semantics change.  1.1.0 adds the input
#: checksums to run identity and makes per-event-type payloads mandatory.
# Existing callers intentionally keep the v4 writer default. New release
# protocols select TRACE_SCHEMA_VERSION through RunIdentity.
EVENT_SCHEMA_VERSION = LEGACY_EVENT_SCHEMA_VERSION
NEW_EVENT_SCHEMA_VERSION = TRACE_SCHEMA_VERSION

#: Closed event vocabulary for the allocation experiment.  Adding a type is a protocol
#: change: the evaluator dispatches on it.
EVENT_TYPES = (
    "episode_started",
    "episode_finished",
    "activation_started",
    "candidate_scored",
    "placement_committed",
    "placement_rejected",
    "method_converged",
    "method_terminated",
    "failure",
)

#: Structured failure codes.  ``None`` is only valid on a successful outcome.
FAILURE_CODES = (
    "cas_version_conflict",
    "budget_exhausted",
    "infeasible_candidate",
    "solver_timeout",
    "solver_infeasible",
    "internal_error",
)

OUTCOMES = ("ok", "rejected", "failed")


@dataclass(frozen=True)
class CanonicalEvent:
    """One line of ``events.jsonl``."""

    schema_version: str
    run_id: str
    episode_id: str
    method: str
    seed: int
    manifest_checksum: str
    parameters_checksum: str
    sequence: int
    timestamp: float
    event_type: str
    outcome: str
    task_id: str | None = None
    action_id: str | None = None
    resources: tuple[str, ...] = ()
    failure_code: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    seed_namespace: str = ""
    seed_slot: int | None = None
    activation_order_checksum: str = ""
    runtime_protocol_version: str = ""
    protocol_checksum: str = ""
    repetition_index: int | None = None
    construction_seed: int | None = None
    construction_activation_order_checksum: str = ""
    method_registry_checksum: str = ''
    cell_plan_id: str = ''
    cell_plan_family: str = ''
    cell_plan_checksum: str = ''
    bundle_checksum: str = ''
    manifest_list_checksum: str = ''
    bundle_generation_revision: str = ''
    execution_revision: str = ''
    repo_tree_checksum: str = ''
    analysis_revision: str = ''
    execution_image: str = ''
    package_lock_checksum: str = ''
    package_set_checksum: str = ''
    python_implementation: str = ''
    python_version: str = ''
    solver_identity_checksum: str = ''
    inference_class: str = ''
    selection_identity_sha256: str = ''
    selection_lock_checksum: str = ''
    release_id: str = ''
    release_checksum: str = ''
    lock_checksum: str = ''
    lock_version: int | None = None
    resource_contract_identity: str = ''

    def __post_init__(self) -> None:
        if self.schema_version not in SUPPORTED_EVENT_SCHEMA_VERSIONS:
            raise ValueError(
                f"event schema {self.schema_version} is not the supported "
                f"{sorted(SUPPORTED_EVENT_SCHEMA_VERSIONS)}"
            )
        for value, label in (
            (self.run_id, "run_id"),
            (self.episode_id, "episode_id"),
            (self.method, "method"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string")
        for value, label in ((self.seed, "seed"), (self.sequence, "sequence")):
            if not isinstance(value, int) or isinstance(value, bool):
                raise TypeError(f"{label} must be an integer")
        if self.sequence < 0:
            raise ValueError("sequence must be non-negative")
        if not isinstance(self.timestamp, (int, float)) or isinstance(self.timestamp, bool):
            raise TypeError("timestamp must be a real number")
        if not math.isfinite(float(self.timestamp)):
            raise ValueError("timestamp must be finite")
        if self.event_type not in EVENT_TYPES:
            raise ValueError(
                f"unknown event_type {self.event_type!r}; the vocabulary is {EVENT_TYPES}"
            )
        if self.outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}, got {self.outcome!r}")
        if self.failure_code is not None and self.failure_code not in FAILURE_CODES:
            raise ValueError(
                f"unknown failure_code {self.failure_code!r}; the vocabulary is "
                f"{FAILURE_CODES}"
            )
        if self.outcome == "ok" and self.failure_code is not None:
            raise ValueError("a successful outcome must not carry a failure code")
        if self.outcome == "failed" and self.failure_code is None:
            raise ValueError("a failed outcome must carry a structured failure code")
        if self.event_type not in EVENT_CONTRACTS:
            raise ValueError(
                f"event type {self.event_type!r} has no payload contract; see "
                "coordination.trace.schema.EVENT_CONTRACTS"
            )
        if not all(isinstance(resource, str) and resource for resource in self.resources):
            raise TypeError("resources must be non-empty strings")
        _check_jsonable(self.metadata)
        # Identity validation, including the two input checksums.
        RunIdentity(
            run_id=self.run_id,
            episode_id=self.episode_id,
            method=self.method,
            seed=self.seed,
            manifest_checksum=self.manifest_checksum,
            parameters_checksum=self.parameters_checksum,
            seed_namespace=self.seed_namespace,
            seed_slot=self.seed_slot,
            activation_order_checksum=self.activation_order_checksum,
            runtime_protocol_version=self.runtime_protocol_version,
            protocol_checksum=self.protocol_checksum,
            repetition_index=self.repetition_index,
            construction_seed=self.construction_seed,
            construction_activation_order_checksum=self.construction_activation_order_checksum,
            trace_schema_version=self.schema_version,
            method_registry_checksum=self.method_registry_checksum,
            cell_plan_id=self.cell_plan_id,
            cell_plan_family=self.cell_plan_family,
            cell_plan_checksum=self.cell_plan_checksum,
            bundle_checksum=self.bundle_checksum,
            manifest_list_checksum=self.manifest_list_checksum,
            bundle_generation_revision=self.bundle_generation_revision,
            execution_revision=self.execution_revision,
            repo_tree_checksum=self.repo_tree_checksum,
            analysis_revision=self.analysis_revision,
            execution_image=self.execution_image,
            package_lock_checksum=self.package_lock_checksum,
            package_set_checksum=self.package_set_checksum,
            python_implementation=self.python_implementation,
            python_version=self.python_version,
            solver_identity_checksum=self.solver_identity_checksum,
            inference_class=self.inference_class,
            selection_identity_sha256=self.selection_identity_sha256,
            selection_lock_checksum=self.selection_lock_checksum,
            release_id=self.release_id,
            release_checksum=self.release_checksum,
            lock_checksum=self.lock_checksum,
            lock_version=self.lock_version,
            resource_contract_identity=self.resource_contract_identity,
        )
        validate_payload(
            self.event_type,
            task_id=self.task_id,
            action_id=self.action_id,
            resources=self.resources,
            metadata=self.metadata,
        )

    def to_json(self) -> dict[str, Any]:
        payload = {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "episode_id": self.episode_id,
            "method": self.method,
            "seed": self.seed,
            "manifest_checksum": self.manifest_checksum,
            "parameters_checksum": self.parameters_checksum,
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "outcome": self.outcome,
            "task_id": self.task_id,
            "action_id": self.action_id,
            "resources": list(self.resources),
            "failure_code": self.failure_code,
            "metadata": dict(self.metadata),
            "seed_namespace": self.seed_namespace,
            "seed_slot": self.seed_slot,
            "activation_order_checksum": self.activation_order_checksum,
            "runtime_protocol_version": self.runtime_protocol_version,
            "protocol_checksum": self.protocol_checksum,
            "repetition_index": self.repetition_index,
            "construction_seed": self.construction_seed,
            "construction_activation_order_checksum": self.construction_activation_order_checksum,
        }
        if self.schema_version == TRACE_SCHEMA_VERSION:
            payload.update(
                {
                    'method_registry_checksum': self.method_registry_checksum,
                    **{name: getattr(self, name) for name in TRACE_ENVIRONMENT_FIELDS},
                    'python_implementation': self.python_implementation,
                    'resource_contract_identity': self.resource_contract_identity,
                    'selection_identity_sha256': self.selection_identity_sha256,
                    'selection_lock_checksum': self.selection_lock_checksum,
                }
            )
            if self.runtime_protocol_version == 'runtime-confirmatory-v5' and self.release_id:
                payload.update(
                    {
                        'release_id': self.release_id,
                        'release_checksum': self.release_checksum,
                        'lock_checksum': self.lock_checksum,
                        'lock_version': self.lock_version,
                    }
                )
        return payload

    @classmethod
    def from_json(cls, payload: Mapping[str, Any]) -> "CanonicalEvent":
        return cls(
            schema_version=payload["schema_version"],
            run_id=payload["run_id"],
            episode_id=payload["episode_id"],
            method=payload["method"],
            seed=payload["seed"],
            manifest_checksum=payload["manifest_checksum"],
            parameters_checksum=payload["parameters_checksum"],
            sequence=payload["sequence"],
            timestamp=payload["timestamp"],
            event_type=payload["event_type"],
            outcome=payload["outcome"],
            task_id=payload.get("task_id"),
            action_id=payload.get("action_id"),
            resources=tuple(payload.get("resources", ())),
            failure_code=payload.get("failure_code"),
            metadata=payload.get("metadata", {}),
            seed_namespace=payload.get("seed_namespace", ""),
            seed_slot=payload.get("seed_slot"),
            activation_order_checksum=payload.get("activation_order_checksum", ""),
            runtime_protocol_version=payload.get("runtime_protocol_version", ""),
            protocol_checksum=payload.get("protocol_checksum", ""),
            repetition_index=payload.get("repetition_index"),
            construction_seed=payload.get("construction_seed"),
            construction_activation_order_checksum=payload.get(
                "construction_activation_order_checksum", ""
            ),
            method_registry_checksum=payload.get('method_registry_checksum', ''),
            cell_plan_id=payload.get('cell_plan_id', ''),
            cell_plan_family=payload.get('cell_plan_family', ''),
            cell_plan_checksum=payload.get('cell_plan_checksum', ''),
            bundle_checksum=payload.get('bundle_checksum', ''),
            manifest_list_checksum=payload.get('manifest_list_checksum', ''),
            bundle_generation_revision=payload.get(
                'bundle_generation_revision', ''
            ),
            execution_revision=payload.get('execution_revision', ''),
            repo_tree_checksum=payload.get('repo_tree_checksum', ''),
            analysis_revision=payload.get('analysis_revision', ''),
            execution_image=payload.get('execution_image', ''),
            package_lock_checksum=payload.get('package_lock_checksum', ''),
            package_set_checksum=payload.get('package_set_checksum', ''),
            python_implementation=payload.get('python_implementation', ''),
            python_version=payload.get('python_version', ''),
            solver_identity_checksum=payload.get('solver_identity_checksum', ''),
            inference_class=payload.get('inference_class', ''),
            selection_identity_sha256=payload.get('selection_identity_sha256', ''),
            selection_lock_checksum=payload.get('selection_lock_checksum', ''),
            release_id=payload.get('release_id', ''),
            release_checksum=payload.get('release_checksum', ''),
            lock_checksum=payload.get('lock_checksum', ''),
            lock_version=payload.get('lock_version'),
            resource_contract_identity=payload.get('resource_contract_identity', ''),
        )

    def serialize(self) -> str:
        return json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))


def _check_jsonable(metadata: Mapping[str, Any]) -> None:
    if not isinstance(metadata, Mapping):
        raise TypeError("metadata must be a mapping")
    try:
        json.dumps(dict(metadata), sort_keys=True)
    except (TypeError, ValueError) as error:
        raise TypeError(f"metadata must be JSON-serializable: {error}") from error
    for key in metadata:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("metadata keys must be non-empty strings")
