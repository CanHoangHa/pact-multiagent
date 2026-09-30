"""Per-event-type payload contract and run identity.

A schema version and a closed event vocabulary are not enough to make a trace an
integration contract between teams.  If ``placement_committed`` may be written without
a task, an action or its resources, then the common evaluator cannot reconstruct the
allocation, and two teams will disagree about what a trace means without either of them
being wrong.

This module states, per event type, exactly which top-level fields and metadata keys are
required, so an under-specified event fails at the writer rather than at analysis time.
The rule of thumb behind every entry: the evaluator must be able to **recompute** the
paper metrics from ``manifest + parameters + events.jsonl`` alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from ..cell_plan_families import (
    CELL_PLAN_FAMILIES,
    SELECTION_BOUND_FAMILIES,
    family_inference_class,
)

#: Canonical resource identifiers, owned by the workload codec.  Repeated here as a
#: validation rule so a trace cannot carry an ad-hoc resource spelling.
REPO_RESOURCE_RE = re.compile(r"^repo:.+@w\d+$")
WORKER_RESOURCE_RE = re.compile(r"^validation_worker\[\d+\]$")
_CONFIRMATORY_PROTOCOL_VERSIONS = frozenset(
    {
        "runtime-confirmatory-v1",
        "runtime-confirmatory-v2",
        "runtime-confirmatory-v3",
        "runtime-confirmatory-v4",
        "runtime-confirmatory-v5",
    }
)
_CONFIRMATORY_SEED_SLOTS = frozenset(range(6))
_CONFIRMATORY_REPETITIONS = frozenset(range(6))
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


LEGACY_EVENT_SCHEMA_VERSION = '1.1.0'
TRACE_SCHEMA_VERSION = '2.0.0'
SUPPORTED_EVENT_SCHEMA_VERSIONS = frozenset(
    {LEGACY_EVENT_SCHEMA_VERSION, TRACE_SCHEMA_VERSION}
)

_LEGACY_PROTOCOL_VERSIONS = frozenset(
    {
        'runtime-v1',
        'legacy-compatibility-v1',
        'runtime-confirmatory-v1',
        'runtime-confirmatory-v2',
        'runtime-confirmatory-v3',
        'runtime-confirmatory-v4',
    }
)

TRACE_ENVIRONMENT_FIELDS = (
    'cell_plan_id',
    'cell_plan_family',
    'cell_plan_checksum',
    'bundle_checksum',
    'manifest_list_checksum',
    'bundle_generation_revision',
    'execution_revision',
    'repo_tree_checksum',
    'analysis_revision',
    'execution_image',
    'package_lock_checksum',
    'package_set_checksum',
    'python_version',
    'solver_identity_checksum',
    'inference_class',
)
ACTIVE_RUNTIME_ENVIRONMENT_FIELDS = (*TRACE_ENVIRONMENT_FIELDS, 'python_implementation')

def is_canonical_resource(resource: str) -> bool:
    return bool(REPO_RESOURCE_RE.match(resource) or WORKER_RESOURCE_RE.match(resource))


@dataclass(frozen=True)
class EventContract:
    """What one event type must carry."""

    required_fields: tuple[str, ...] = ()
    required_metadata: tuple[str, ...] = ()
    requires_canonical_resources: bool = False


#: The contract.  Adding or relaxing an entry is a protocol change: the evaluator and
#: every method implementation depend on it.
EVENT_CONTRACTS: dict[str, EventContract] = {
    "episode_started": EventContract(
        required_metadata=("task_count", "manifest_checksum", "parameters_checksum"),
    ),
    "activation_started": EventContract(
        required_fields=("task_id",),
        required_metadata=("decision_index",),
    ),
    "candidate_scored": EventContract(
        required_fields=("task_id", "action_id"),
        required_metadata=("candidate_cost",),
    ),
    # The evaluator rebuilds the allocation from these events alone, so each one must
    # name the task, the action and the concrete resources the action occupies.
    # ``final`` separates the settled allocation from trajectory commits: a method that
    # moves several times leaves several commits per task, and exactly one of them --
    # written by the runner after the trajectory -- is the allocation to be evaluated.
    "placement_committed": EventContract(
        required_fields=("task_id", "action_id"),
        required_metadata=("decision_index", "workspace_id", "worker_id", "final"),
        requires_canonical_resources=True,
    ),
    "placement_rejected": EventContract(
        required_fields=("task_id", "action_id"),
        required_metadata=("decision_index",),
    ),
    "method_converged": EventContract(
        required_metadata=("decisions", "termination"),
    ),
    "method_terminated": EventContract(
        required_metadata=("decisions", "termination"),
    ),
    "episode_finished": EventContract(
        required_metadata=("status", "committed_tasks"),
    ),
    "failure": EventContract(
        required_metadata=("stage",),
    ),
}


@dataclass(frozen=True)
class RunIdentity:
    """What every event of one run is stamped with.

    ``manifest_checksum`` and ``parameters_checksum`` are part of identity, not
    metadata: a trace whose inputs cannot be named is not evidence, and two runs that
    differ only in a parameter value must be distinguishable without consulting a
    separate log.
    """

    run_id: str
    episode_id: str
    method: str
    seed: int
    manifest_checksum: str
    parameters_checksum: str
    seed_namespace: str = ""
    seed_slot: int | None = None
    activation_order_checksum: str = ""
    runtime_protocol_version: str = ""
    protocol_checksum: str = ""
    repetition_index: int | None = None
    construction_seed: int | None = None
    construction_activation_order_checksum: str = ""
    # Optional on legacy traces so v4 readers and historical fixtures remain
    # valid. They become required when trace_schema_version is 2.0.0.
    trace_schema_version: str = LEGACY_EVENT_SCHEMA_VERSION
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
    # Snapshot-backed active-v5 traces carry release/lock provenance so an
    # orphan trace can be safely adopted after a crash before journal append.
    release_id: str = ''
    release_checksum: str = ''
    lock_checksum: str = ''
    lock_version: int | None = None
    # Optional on existing schema-2 traces; active Batch-B runs bind it.
    resource_contract_identity: str = ''

    def __post_init__(self) -> None:
        if self.trace_schema_version not in SUPPORTED_EVENT_SCHEMA_VERSIONS:
            raise ValueError(
                'trace_schema_version must be one of '
                f'{sorted(SUPPORTED_EVENT_SCHEMA_VERSIONS)}'
            )
        if (
            self.runtime_protocol_version == "runtime-confirmatory-v5"
            and self.trace_schema_version != TRACE_SCHEMA_VERSION
        ):
            raise ValueError(
                "runtime-confirmatory-v5 requires the complete locked runtime "
                "identity in trace schema 2.0.0"
            )
        for value, label in (
            (self.run_id, "run_id"),
            (self.episode_id, "episode_id"),
            (self.method, "method"),
            (self.manifest_checksum, "manifest_checksum"),
            (self.parameters_checksum, "parameters_checksum"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} must be a non-empty string")
        for value, label in (
            (self.manifest_checksum, "manifest_checksum"),
            (self.parameters_checksum, "parameters_checksum"),
        ):
            if not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(f"{label} must be a sha256 hex digest")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise TypeError("seed must be an integer")
        if self.seed_slot is not None and (
            not isinstance(self.seed_slot, int)
            or isinstance(self.seed_slot, bool)
            or self.seed_slot < 0
        ):
            raise ValueError("seed_slot must be a non-negative integer")
        if self.protocol_checksum and not re.fullmatch(
            _SHA256_RE.pattern, self.protocol_checksum
        ):
            raise ValueError("protocol_checksum must be a sha256 hex digest")
        if self.runtime_protocol_version not in {"", "runtime-v1", "legacy-compatibility-v1"}:
            if not self.protocol_checksum:
                raise ValueError(
                    "production trace identity requires protocol_checksum"
                )
            if self.repetition_index is None:
                raise ValueError(
                    "production trace identity requires repetition_index"
                )
        if self.repetition_index is not None and (
            isinstance(self.repetition_index, bool)
            or not isinstance(self.repetition_index, int)
            or self.repetition_index < 0
        ):
            raise ValueError("repetition_index must be a non-negative integer")
        if self.runtime_protocol_version in _CONFIRMATORY_PROTOCOL_VERSIONS:
            if not isinstance(self.seed_namespace, str) or not self.seed_namespace.strip():
                raise ValueError("seed_namespace is required for runtime-confirmatory-v1")
            if self.seed_slot not in _CONFIRMATORY_SEED_SLOTS:
                raise ValueError(
                    "seed_slot must be one of 0..5 for runtime-confirmatory-v1"
                )
            if not _SHA256_RE.fullmatch(self.activation_order_checksum):
                raise ValueError(
                    "activation_order_checksum is required for runtime-confirmatory-v1"
                )
            if not isinstance(self.construction_seed, int) or isinstance(
                self.construction_seed, bool
            ):
                raise ValueError(
                    "construction_seed is required for runtime-confirmatory-v1"
                )
            if not _SHA256_RE.fullmatch(self.construction_activation_order_checksum):
                raise ValueError(
                    "construction_activation_order_checksum is required for "
                    "runtime-confirmatory-v1"
                )
            if not _SHA256_RE.fullmatch(self.protocol_checksum):
                raise ValueError(
                    "protocol_checksum is required for runtime-confirmatory-v1"
                )
            if self.repetition_index not in _CONFIRMATORY_REPETITIONS:
                raise ValueError(
                    "repetition_index must be one of 0..5 for runtime-confirmatory-v1"
                )

        if self.method_registry_checksum and not _SHA256_RE.fullmatch(
            self.method_registry_checksum
        ):
            raise ValueError('method_registry_checksum must be a sha256 hex digest')
        for field_name in (
            'cell_plan_checksum',
            'bundle_checksum',
            'manifest_list_checksum',
            'repo_tree_checksum',
            'package_lock_checksum',
            'package_set_checksum',
            'solver_identity_checksum',
            'resource_contract_identity',
            'selection_identity_sha256',
            'selection_lock_checksum',
        ):
            value = getattr(self, field_name)
            if value and not _SHA256_RE.fullmatch(value):
                raise ValueError(f'{field_name} must be a sha256 hex digest')
        if self.release_checksum and not _SHA256_RE.fullmatch(self.release_checksum):
            raise ValueError('release_checksum must be a sha256 hex digest')
        if self.lock_checksum and not _SHA256_RE.fullmatch(self.lock_checksum):
            raise ValueError('lock_checksum must be a sha256 hex digest')
        if self.release_id and not isinstance(self.release_id, str):
            raise TypeError('release_id must be a string')
        if self.lock_version is not None and (
            not isinstance(self.lock_version, int)
            or isinstance(self.lock_version, bool)
            or self.lock_version <= 0
        ):
            raise ValueError('lock_version must be a positive integer')
        if self.trace_schema_version == TRACE_SCHEMA_VERSION:
            required_fields = (
                ACTIVE_RUNTIME_ENVIRONMENT_FIELDS
                if self.runtime_protocol_version == 'runtime-confirmatory-v5'
                else TRACE_ENVIRONMENT_FIELDS
            )
            required = ('method_registry_checksum', *required_fields)
            missing = [
                name
                for name in required
                if not isinstance(getattr(self, name), str)
                or not getattr(self, name).strip()
            ]
            if missing:
                raise ValueError(
                    'trace schema 2.0.0 requires identity fields '
                    f'{sorted(set(missing))}'
                )
            if self.cell_plan_family not in CELL_PLAN_FAMILIES:
                raise ValueError(
                    f'cell_plan_family must be one of {CELL_PLAN_FAMILIES}'
                )
            expected_inference = family_inference_class(self.cell_plan_family)
            if self.inference_class != expected_inference:
                raise ValueError(
                    'inference_class does not match cell_plan_family'
                )
            selection_bound = bool(
                self.selection_identity_sha256 and self.selection_lock_checksum
            )
            if self.cell_plan_family in SELECTION_BOUND_FAMILIES:
                if not selection_bound:
                    raise ValueError(
                        'selection-bound trace identity requires selection identity'
                    )
            elif self.selection_identity_sha256 or self.selection_lock_checksum:
                raise ValueError(
                    'selection identity is only valid for selection-bound traces'
                )

    def to_json(self) -> dict[str, Any]:
        payload = {
            "run_id": self.run_id,
            "episode_id": self.episode_id,
            "method": self.method,
            "seed": self.seed,
            "manifest_checksum": self.manifest_checksum,
            "parameters_checksum": self.parameters_checksum,
            "seed_namespace": self.seed_namespace,
            "seed_slot": self.seed_slot,
            "activation_order_checksum": self.activation_order_checksum,
            "runtime_protocol_version": self.runtime_protocol_version,
            "protocol_checksum": self.protocol_checksum,
            "repetition_index": self.repetition_index,
            "construction_seed": self.construction_seed,
            "construction_activation_order_checksum": self.construction_activation_order_checksum,
        }

        if self.trace_schema_version == TRACE_SCHEMA_VERSION:
            payload.update(
                {
                    'trace_schema_version': self.trace_schema_version,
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

    @property
    def runtime_seed(self) -> int:
        """Explicit alias: ``seed`` is the effective runtime seed on new traces."""

        return self.seed


def trace_schema_version_for_protocol(protocol_version: str) -> str:
    '''Select the versioned trace contract without changing v4.'''

    if not isinstance(protocol_version, str):
        raise TypeError('protocol_version must be a string')
    if protocol_version in _LEGACY_PROTOCOL_VERSIONS:
        return LEGACY_EVENT_SCHEMA_VERSION
    # Future release/confirmatory protocols must opt into the identity-complete
    # trace. Unknown versions are intentionally treated as new, not legacy.
    return TRACE_SCHEMA_VERSION


def validate_payload(
    event_type: str,
    *,
    task_id: str | None,
    action_id: str | None,
    resources: tuple[str, ...],
    metadata: Mapping[str, Any],
) -> None:
    """Enforce the contract for ``event_type``; raise with the missing piece named."""

    contract = EVENT_CONTRACTS.get(event_type)
    if contract is None:
        raise ValueError(f"no payload contract declared for event type {event_type!r}")

    present = {"task_id": task_id, "action_id": action_id}
    missing_fields = [
        name for name in contract.required_fields if not present.get(name)
    ]
    if missing_fields:
        raise ValueError(
            f"{event_type} requires {sorted(missing_fields)}; the common evaluator "
            "cannot reconstruct the allocation without them"
        )

    missing_metadata = [key for key in contract.required_metadata if key not in metadata]
    if missing_metadata:
        raise ValueError(
            f"{event_type} requires metadata {sorted(missing_metadata)}; "
            "recomputing paper metrics from the trace depends on them"
        )

    if contract.requires_canonical_resources:
        if not resources:
            raise ValueError(f"{event_type} must name the resources it occupies")
        offending = [
            resource for resource in resources if not is_canonical_resource(resource)
        ]
        if offending:
            raise ValueError(
                f"{event_type} carries non-canonical resource identifiers {offending}; "
                "use repo:<abstract>@w<k> or validation_worker[v]"
            )
