"""AllocationRunner: the one path from a frozen episode to canonical evidence.

Every confirmatory method runs through here, so the trace a method produces is a
function of the shared contract and not of the method's own logging taste.  The runner
owns the events; a method owns its :class:`CoordinationResult` and, optionally, the
:class:`MethodTranscript` describing how it got there.

Two rules the rest of the harness depends on:

* a method never writes a byte.  A trajectory reaches the trace only by being recorded
  as ``DecisionRecord`` values that this module replays;
* the final allocation is written as ``placement_committed`` events carrying
  ``final: true``, exactly one per task, after any trajectory events.  The evaluator
  reads those and treats earlier commits as audit history.

Determinism: given deterministic method output, the runner-generated event order and
timestamps are byte-stable for the same manifest, parameters and seed.  Diagnostics
that intentionally measure the outside world (for example solver runtime) are allowed
to vary and are not part of that byte-stability claim.  The runner itself never reads
wall time; its clock is injectable.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping
import re

from ..game import system_cost
from .adapter import AdaptedEpisode, action_id, adapt, bundle_key
from .contracts import (
    CoordinationMethod,
    CoordinationResult,
    DecisionKind,
    RunBudget,
    TerminationReason,
    validate_coordination_result,
)
from .trace import JsonlTraceWriter, RunIdentity, counting_clock
from .trace.schema import (
    ACTIVE_RUNTIME_ENVIRONMENT_FIELDS,
    TRACE_ENVIRONMENT_FIELDS,
    TRACE_SCHEMA_VERSION,
    trace_schema_version_for_protocol,
)
from .runtime import RuntimeRunSpec, activation_order_checksum
from .resource_contract import ResourceContract
from .methods.ilp import cbc_seed_pair
from .methods import EXTENSION_METHOD_IDS
from .confirmatory_guard import DEFAULT_CONFIRMATORY_INDEX, assert_execution_allowed
from .execution_context import (
    ExecutionPlanSnapshot,
    VerifiedExecutionContext,
    canonical_worker_lock_identity,
    validate_runner_identity,
    verify_execution_boundary,
    verify_execution_cell,
)
from .provenance import CellKey
from .workload.placement import Placement
from ..runtime_environment import assert_runtime_python_identity

#: A factory, not a clock: every run needs its own clock state, and sharing one counter
#: across runs would make the second run's timestamps depend on the first.
ClockFactory = Callable[[], Callable[[], float]]

#: Kind -> canonical event type.  The runner owns this mapping so a method cannot
#: choose which event type its decision becomes.
_EVENT_TYPE = {
    DecisionKind.ACTIVATION: "activation_started",
    DecisionKind.CANDIDATE_SCORED: "candidate_scored",
    DecisionKind.COMMITTED: "placement_committed",
    DecisionKind.REJECTED: "placement_rejected",
}

_OPTIONAL_SELECTION_ENVIRONMENT_FIELDS = (
    "selection_identity_sha256",
    "selection_lock_checksum",
)


class TraceAlreadyExists(FileExistsError):
    """Raised when a run would land on top of existing canonical evidence."""


class TranscriptInconsistency(ValueError):
    """Raised when a transcript cannot be replayed into a canonical trace.

    Raised during preflight, before the trace file is created, so a method with a
    malformed trajectory leaves no partial evidence behind.
    """


@dataclass(frozen=True)
class ExtensionExecutionIdentity:
    """Observed execution provenance layered on a verified input release."""

    revision: str
    tree_sha256: str
    image_id: str
    package_lock_sha256: str
    package_set_sha256: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{40}", self.revision):
            raise ValueError("extension revision must be a commit SHA")
        for field in ("tree_sha256", "package_lock_sha256", "package_set_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", getattr(self, field)):
                raise ValueError(f"extension {field} must be a SHA-256")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.image_id):
            raise ValueError("extension image_id must be an immutable image ID")


@dataclass(frozen=True)
class RunOutcome:
    """Where the evidence landed, and the identity that names it."""

    trace_path: Path
    identity: RunIdentity
    decisions: int
    termination: str
    events_written: int
    transcript_length: int


class AllocationRunner:
    """Runs one method against one adapted episode and writes canonical JSONL."""

    def __init__(
        self,
        episode: AdaptedEpisode,
        *,
        run_id: str,
        runtime_spec: RuntimeRunSpec | None = None,
        allow_confirmatory: bool = False,
        confirmatory_index: str | Path = DEFAULT_CONFIRMATORY_INDEX,
        execution_context: VerifiedExecutionContext | None = None,
        execution_snapshot: ExecutionPlanSnapshot | None = None,
        clock_factory: ClockFactory = counting_clock,
        trace_schema_version: str | None = None,
        environment_identity: Mapping[str, str] | None = None,
        resource_contract: ResourceContract | None = None,
        extension_identity: ExtensionExecutionIdentity | None = None,
    ) -> None:
        if not callable(clock_factory):
            raise TypeError(
                "clock_factory must be a zero-argument callable returning a clock; "
                "pass `counting_clock`, not `counting_clock()`"
            )
        self.episode = episode
        self.run_id = run_id
        if runtime_spec is None:
            if episode.runtime_spec is None:
                raise TypeError(
                    "runtime_spec is required; use adapt_legacy explicitly for the "
                    "legacy compatibility path"
                )
            if episode.runtime_spec.protocol_version not in {
                "runtime-v1",
                "legacy-compatibility-v1",
            }:
                raise TypeError(
                    "production runs require an explicit RuntimeRunSpec; "
                    "pass runtime_spec explicitly"
                )
            selected_spec = episode.runtime_spec
        else:
            selected_spec = runtime_spec
            if (
                episode.runtime_spec is not None
                and selected_spec != episode.runtime_spec
            ):
                raise ValueError(
                    "runtime_spec does not match adapted episode runtime controls"
                )
        self.runtime_spec = selected_spec
        if not isinstance(self.runtime_spec, RuntimeRunSpec):
            raise TypeError(
                "runtime_spec is required; use adapt_legacy explicitly for the "
                "legacy compatibility path"
            )
        self._validate_protocol_boundary()
        if (
            self.runtime_spec.protocol_version == "runtime-confirmatory-v5"
            and not isinstance(execution_context, VerifiedExecutionContext)
            and not isinstance(execution_snapshot, ExecutionPlanSnapshot)
        ):
            raise ValueError(
                "runtime-confirmatory-v5 execution requires a verified execution "
                "context or snapshot"
            )
        self.execution_context = execution_context
        if execution_snapshot is not None and not isinstance(
            execution_snapshot, ExecutionPlanSnapshot
        ):
            raise TypeError("execution_snapshot must be a verified execution snapshot")
        self.execution_snapshot = execution_snapshot
        if extension_identity is not None:
            if not isinstance(extension_identity, ExtensionExecutionIdentity):
                raise TypeError("extension_identity must be ExtensionExecutionIdentity")
            if execution_snapshot is None:
                raise ValueError("extension identity requires a verified execution snapshot")
            if not allow_confirmatory:
                raise ValueError("extension identity requires explicit extension execution")
        self.extension_identity = extension_identity
        self.allow_confirmatory = allow_confirmatory
        self.confirmatory_index = Path(confirmatory_index)
        self._clock_factory = clock_factory
        self.trace_schema_version = (
            trace_schema_version
            or trace_schema_version_for_protocol(self.runtime_spec.protocol_version)
        )
        supplied_environment = dict(environment_identity or {})
        unknown_environment = set(supplied_environment) - set(
            ACTIVE_RUNTIME_ENVIRONMENT_FIELDS
        ) - {"resource_contract_identity"} - set(
            _OPTIONAL_SELECTION_ENVIRONMENT_FIELDS
        )
        if unknown_environment:
            raise ValueError(
                f'unknown trace environment fields: {sorted(unknown_environment)}'
            )
        if execution_snapshot is not None:
            expected_schema, expected_environment = validate_runner_identity(
                execution_snapshot,
                trace_schema_version
                or trace_schema_version_for_protocol(self.runtime_spec.protocol_version),
                supplied_environment,
            )
            self.trace_schema_version = expected_schema
            supplied_environment = {
                **expected_environment,
                **(
                    {"resource_contract_identity": supplied_environment["resource_contract_identity"]}
                    if "resource_contract_identity" in supplied_environment
                    else {}
                ),
            }
        if extension_identity is not None:
            observed = {
                "revision": os.environ.get("PACT_BUILD_REVISION"),
                "tree_sha256": os.environ.get("PACT_BUILD_TREE_SHA256"),
                "image_id": os.environ.get("PACT_EXECUTION_IMAGE"),
            }
            for field, value in observed.items():
                if value != getattr(extension_identity, field):
                    raise ValueError(f"extension {field} does not match runtime environment")
            supplied_environment.update({
                "execution_revision": extension_identity.revision,
                "repo_tree_checksum": extension_identity.tree_sha256,
                "execution_image": extension_identity.image_id,
                "package_lock_checksum": extension_identity.package_lock_sha256,
                "package_set_checksum": extension_identity.package_set_sha256,
            })
        self.environment_identity = supplied_environment
        if "python_version" in self.environment_identity or "python_implementation" in self.environment_identity:
            # The lock is authoritative about the required environment, but the
            # interpreter observation at this boundary is authoritative about what
            # actually runs.  Caller-supplied metadata cannot override it.
            assert_runtime_python_identity(
                {
                    "implementation": self.environment_identity.get(
                        "python_implementation"
                    ),
                    "version": self.environment_identity.get("python_version"),
                }
            )
        if resource_contract is not None and not isinstance(resource_contract, ResourceContract):
            raise TypeError("resource_contract must be a ResourceContract")
        if resource_contract is not None:
            resource_contract.validate_for_execution()
        self.resource_contract = resource_contract

    def _validate_protocol_boundary(self) -> None:
        """Reject production specs not created from a loaded protocol artifact."""

        if self.runtime_spec.protocol_version in {
            "runtime-v1",
            "legacy-compatibility-v1",
        }:
            return
        from .protocol import RuntimeProtocol, require_approved_runtime_protocol
        from .methods import validate_method_registry

        protocol = self.runtime_spec.loaded_protocol
        if not isinstance(protocol, RuntimeProtocol):
            raise ValueError(
                "production RuntimeRunSpec requires a loaded RuntimeProtocol"
            )
        require_approved_runtime_protocol(protocol)
        if protocol.protocol_version != self.runtime_spec.protocol_version:
            raise ValueError("runtime protocol version does not match loaded RuntimeProtocol")
        if protocol.checksum != self.runtime_spec.protocol_checksum:
            raise ValueError("runtime protocol checksum does not match loaded RuntimeProtocol")
        validate_method_registry(protocol)
        self.runtime_spec.validate_against_protocol(
            protocol,
            episode_id=self.episode.manifest.episode_id,
            task_ids=tuple(self.episode.manifest.demands()),
        )
        from .methods import EXTENSION_METHODS
        if self.runtime_spec.method_id not in EXTENSION_METHODS:
            protocol.validate_method(self.runtime_spec.method_id)
        protocol.validate_gamma(self.runtime_spec.gamma)
        protocol._validate_slot(self.runtime_spec.seed_slot)
        if self.runtime_spec.repetition_index not in range(protocol.repetitions):
            raise ValueError("runtime repetition_index is not registered by the protocol")

    def identity_for(self, method_name: str) -> RunIdentity:
        if (
            self.runtime_spec.method_id != "legacy"
            and self.runtime_spec.method_id != method_name
        ):
            raise ValueError(
                f"runtime spec method {self.runtime_spec.method_id!r} does not "
                f"match method {method_name!r}"
            )
        registry_checksum = ''
        loaded_protocol = self.runtime_spec.loaded_protocol
        if loaded_protocol is not None:
            from .methods import EXTENSION_METHODS
            from .protocol import extension_method_registry_checksum, method_registry_checksum

            if method_name in EXTENSION_METHODS:
                registry_checksum = extension_method_registry_checksum(
                    loaded_protocol,
                    bound_method_id=method_name,
                    method_config_hash=self.runtime_spec.solver_config.get(
                        "method_config_hash"
                    ),
                )
            else:
                registry_checksum = method_registry_checksum(loaded_protocol)

        environment_fields = (
            ACTIVE_RUNTIME_ENVIRONMENT_FIELDS
            if self.trace_schema_version == TRACE_SCHEMA_VERSION
            else TRACE_ENVIRONMENT_FIELDS
        )
        environment = {
            field_name: self.environment_identity.get(
                field_name,
                os.environ.get('PACT_' + field_name.upper(), ''),
            )
            for field_name in environment_fields
        }
        for field_name in _OPTIONAL_SELECTION_ENVIRONMENT_FIELDS:
            value = self.environment_identity.get(
                field_name,
                os.environ.get('PACT_' + field_name.upper(), ''),
            )
            if value:
                environment[field_name] = value
        if self.trace_schema_version != TRACE_SCHEMA_VERSION:
            environment = {
                field_name: '' for field_name in TRACE_ENVIRONMENT_FIELDS
            }

        snapshot_identity = {}
        if self.execution_snapshot is not None:
            snapshot_identity = canonical_worker_lock_identity(self.execution_snapshot)

        return RunIdentity(
            run_id=self.run_id,
            episode_id=self.episode.manifest.episode_id,
            method=method_name,
            seed=self.runtime_spec.effective_seed,
            manifest_checksum=self.episode.manifest.checksum(),
            parameters_checksum=self.episode.parameters.checksum,
            seed_namespace=self.runtime_spec.seed_namespace,
            seed_slot=self.runtime_spec.seed_slot,
            activation_order_checksum=self.runtime_spec.order_checksum,
            runtime_protocol_version=self.runtime_spec.protocol_version,
            protocol_checksum=self.runtime_spec.protocol_checksum,
            repetition_index=self.runtime_spec.repetition_index,
            construction_seed=self.episode.manifest.seed,
            construction_activation_order_checksum=activation_order_checksum(
                self.episode.manifest.activation_order
            ),
            trace_schema_version=self.trace_schema_version,
            method_registry_checksum=registry_checksum,
            resource_contract_identity=(
                '' if self.resource_contract is None else self.resource_contract.identity
            ),
            release_id=str(snapshot_identity.get('release_id', '')),
            release_checksum=str(snapshot_identity.get('release_checksum', '')),
            lock_checksum=str(snapshot_identity.get('lock_checksum', '')),
            lock_version=snapshot_identity.get('lock_version'),
            **environment,
        )

    def run(
        self,
        method: CoordinationMethod,
        trace_path: str | Path,
        *,
        max_decisions: int | None = None,
    ) -> RunOutcome:
        if self.execution_snapshot is not None:
            expected_cell = CellKey(
                self.episode.manifest.episode_id,
                self.runtime_spec.method_id,
                self.runtime_spec.gamma,
                self.runtime_spec.seed_slot,
                self.runtime_spec.repetition_index,
            )
            if (
                self.runtime_spec.method_id in EXTENSION_METHOD_IDS
                and expected_cell not in self.execution_snapshot.cell_set
            ):
                # Established-baseline extension cells are intentionally outside
                # the frozen primary/ablation cell lock.  They still consume the
                # release-verified manifest and parameters from the same snapshot;
                # only their method identity is additive.
                authorization = self.execution_snapshot.manifest_authorizations.get(
                    expected_cell.manifest_id
                )
                if authorization is None:
                    raise ValueError(
                        "extension execution manifest is absent from verified snapshot"
                    )
                if self.episode.manifest.checksum() != authorization.content_checksum:
                    raise ValueError("extension manifest checksum changed after preflight")
                if (
                    self.episode.manifest_file_checksum is not None
                    and self.episode.manifest_file_checksum != authorization.file_checksum
                ):
                    raise ValueError("extension manifest file checksum changed after preflight")
                if self.runtime_spec.protocol_version != self.execution_snapshot.protocol_version:
                    raise ValueError("extension execution protocol version mismatch")
                if self.runtime_spec.protocol_checksum != self.execution_snapshot.protocol_checksum:
                    raise ValueError("extension execution protocol checksum mismatch")
                parameter_authorization = self.execution_snapshot.parameter_authorizations.get(
                    float(expected_cell.gamma)
                )
                if parameter_authorization is None:
                    raise ValueError(
                        "extension execution lacks locked parameter authorization"
                    )
                if self.episode.parameters.file_checksum != parameter_authorization.file_checksum:
                    raise ValueError("extension parameter file checksum mismatch")
                if self.episode.parameters.checksum != parameter_authorization.effective_checksum:
                    raise ValueError("extension effective parameter checksum mismatch")
                canonical_manifest = authorization.manifest
            else:
                canonical_manifest = verify_execution_cell(
                    self.execution_snapshot,
                    expected_cell=expected_cell,
                    expected_manifest=self.episode.manifest,
                    runtime_spec=self.runtime_spec,
                    parameters=self.episode.parameters,
                    expected_manifest_file_checksum=self.episode.manifest_file_checksum,
                )
            self.episode = adapt(
                canonical_manifest,
                self.episode.parameters,
                runtime_spec=self.runtime_spec,
            )
        elif self.execution_context is not None:
            expected_cell = CellKey(
                self.episode.manifest.episode_id,
                self.runtime_spec.method_id,
                self.runtime_spec.gamma,
                self.runtime_spec.seed_slot,
                self.runtime_spec.repetition_index,
            )
            snapshot = verify_execution_boundary(
                self.execution_context,
                expected_cell=expected_cell,
                expected_manifest=self.episode.manifest,
                runtime_spec=self.runtime_spec,
                parameters=self.episode.parameters,
                expected_manifest_file_checksum=self.episode.manifest_file_checksum,
            )
            # The standalone evidence API is allowed to revalidate once. From
            # this point onward the runner uses the same snapshot-derived
            # provenance as the normal active-v5 path.
            self.execution_snapshot = snapshot
            canonical_manifest = next(
                manifest
                for manifest in snapshot.manifests
                if manifest.episode_id == expected_cell.manifest_id
            )
            self.episode = adapt(
                canonical_manifest,
                self.episode.parameters,
                runtime_spec=self.runtime_spec,
            )
        else:
            assert_execution_allowed(
                self.episode.manifest.episode_id,
                self.episode.manifest.checksum(),
                index_path=self.confirmatory_index,
                allow_confirmatory=self.allow_confirmatory,
            )
        destination = self.check_destination(trace_path)

        instance = self.episode.instance
        manifest = self.episode.manifest
        solver_config = dict(self.runtime_spec.solver_config)
        if method.name == "ilp" and solver_config.get("backend") == "cbc":
            logical_seed = int(solver_config["logical_solver_seed"])
            clp_seed, cbc_seed = cbc_seed_pair(
                logical_seed, manifest.episode_id, self.runtime_spec.seed_slot
            )
            solver_config.update({"clp_seed": clp_seed, "cbc_seed": cbc_seed})
        budget = RunBudget(
            seed=self.runtime_spec.effective_seed,
            solver_config=solver_config,
            max_decisions=(
                max_decisions if max_decisions is not None else 64 * len(manifest.tasks)
            ),
        )
        identity = self.identity_for(method.name)

        # Two different failures, two different dispositions, and the file is created
        # for neither of them.  A method that ran and crashed is evidence: a failure
        # trace records that it ran. A result that violates the contract is not a run
        # at all -- there is nothing faithful to write -- so it leaves no file.
        if not isinstance(method, CoordinationMethod):
            raise TypeError("method must implement CoordinationMethod")
        try:
            result = method.run(instance, budget)
        except Exception as error:
            self._write_failure_trace(destination, identity, error)
            raise

        if (
            result.termination is TerminationReason.UNAVAILABLE
            and method.name in EXTENSION_METHOD_IDS
        ):
            # A required extension backend must never become a successful trace
            # containing the initial allocation.  The batch journal records the
            # exception and downstream aggregation has no completed episode to
            # mistake for a baseline result.
            raise RuntimeError(
                f"required extension method {method.name!r} is unavailable: "
                f"{result.diagnostics.get('unavailable_reason', 'unknown reason')}"
            )

        validate_coordination_result(instance, budget, result)
        self._preflight_transcript(result)

        with JsonlTraceWriter(
            destination, identity=identity, clock=self._clock_factory()
        ) as sink:
            self._write_episode_started(sink, identity)
            self._replay_transcript(sink, result)
            self._write_settled_allocation(sink, result)

            terminated = result.termination.value
            sink.emit(
                "method_converged"
                if terminated in {"converged", "completed"}
                else "method_terminated",
                metadata={
                    "decisions": result.decisions,
                    "termination": terminated,
                    "transcript_length": len(result.transcript),
                    **dict(result.diagnostics),
                },
            )
            sink.emit(
                "episode_finished",
                metadata={
                    "status": "completed",
                    "committed_tasks": len(result.final_allocation.agents),
                    # Recorded for cross-checking only; the evaluator recomputes this
                    # from the settled placements and must agree.
                    "system_cost_reference": system_cost(
                        result.final_allocation,
                        instance.graph,
                        instance.delays,
                        instance.game_config.gamma,
                    ),
                },
            )
            written = sink.events_written

        return RunOutcome(
            trace_path=destination,
            identity=identity,
            decisions=result.decisions,
            termination=terminated,
            events_written=written,
            transcript_length=len(result.transcript),
        )

    def check_destination(self, trace_path: str | Path) -> Path:
        """Refuse to land on existing evidence.  Callers may batch this up front."""

        destination = Path(trace_path)
        if destination.exists():
            raise TraceAlreadyExists(
                f"{destination} already holds canonical evidence. Raw traces are "
                "append-only: use a new run_id rather than overwriting a run."
            )
        return destination

    # -- preflight -------------------------------------------------------------

    def _preflight_transcript(self, result: CoordinationResult) -> None:
        """Resolve every transcript record against the episode frozen placements.

        ``validate_transcript`` already checked what the instance alone can decide.
        This adds the checks that need the manifest placement table: that a record
        resources correspond to a known placement, and that the action identifier the
        method reported is the one those resources imply.  A mismatch would write one
        ``w<k>/v<v>`` into the trace while the resources said another, and the two would
        disagree forever after.
        """

        for record in result.transcript:
            if not record.resources:
                continue
            try:
                placement = self._placement_for(record.task_id, record.resources)
            except KeyError as error:
                raise TranscriptInconsistency(
                    f"transcript entry {record.index} for task {record.task_id} names "
                    "resources that match no frozen placement"
                ) from error
            expected = action_id(placement)
            if record.action_id != expected:
                raise TranscriptInconsistency(
                    f"transcript entry {record.index} reports action "
                    f"{record.action_id!r} but its resources are placement "
                    f"{expected!r}; the action identifier and the resources must agree"
                )

    # -- trace writing ---------------------------------------------------------

    def _write_episode_started(
        self, sink: JsonlTraceWriter, identity: RunIdentity
    ) -> None:
        manifest = self.episode.manifest
        identity_metadata = {}
        if identity.trace_schema_version == TRACE_SCHEMA_VERSION:
            identity_metadata = {
                'trace_schema_version': identity.trace_schema_version,
                'method_registry_checksum': identity.method_registry_checksum,
                'resource_contract_identity': identity.resource_contract_identity,
                **{
                    field_name: getattr(identity, field_name)
                    for field_name in TRACE_ENVIRONMENT_FIELDS
                },
            }
        sink.emit(
            "episode_started",
            metadata={
                "task_count": manifest.task_count,
                "manifest_checksum": identity.manifest_checksum,
                "parameters_checksum": identity.parameters_checksum,
                "gamma": self.episode.parameters.gamma,
                "runtime_protocol_version": self.runtime_spec.protocol_version,
                "protocol_checksum": self.runtime_spec.protocol_checksum,
                "seed_namespace": self.runtime_spec.seed_namespace,
                "seed_slot": self.runtime_spec.seed_slot,
                "repetition_index": self.runtime_spec.repetition_index,
                "runtime_seed": self.runtime_spec.effective_seed,
                "activation_order_checksum": self.runtime_spec.order_checksum,
                "construction_seed": manifest.seed,
                "construction_activation_order_checksum": activation_order_checksum(
                    manifest.activation_order
                ),
                "solver_backend": self.runtime_spec.solver_config.get("backend", ""),
                "solver_logical_seed": self.runtime_spec.solver_config.get("logical_solver_seed", ""),
                "solver_threads": self.runtime_spec.solver_config.get("threads", ""),
                "solver_time_limit_seconds": self.runtime_spec.solver_config.get("solver_time_limit_seconds", ""),
                "solver_process_time_limit_seconds": self.runtime_spec.solver_config.get("process_time_limit_seconds", ""),
                "solver_relative_gap": self.runtime_spec.solver_config.get("relative_gap", ""),
                "repository": manifest.repository,
                "revision": manifest.revision,
                "routable_conflict_share": manifest.routable.share,
                "x_max": manifest.routable.x_max,
                **identity_metadata,
            },
        )

    def _write_failure_trace(
        self, destination: Path, identity: RunIdentity, error: Exception
    ) -> None:
        """Record a method failure, but never a preflight failure.

        A method that raised did run, and that is evidence worth keeping.  Contract
        violations never reach this method: they are raised after the method returned
        and before any file is opened.
        """

        with JsonlTraceWriter(
            destination, identity=identity, clock=self._clock_factory()
        ) as sink:
            self._write_episode_started(sink, identity)
            sink.emit(
                "failure",
                outcome="failed",
                failure_code="internal_error",
                metadata={"stage": "method", "error": type(error).__name__},
            )
            sink.emit(
                "episode_finished",
                outcome="failed",
                failure_code="internal_error",
                metadata={"status": "failed", "committed_tasks": 0},
            )

    def _replay_transcript(
        self, sink: JsonlTraceWriter, result: CoordinationResult
    ) -> None:
        """Turn method-authored decisions into canonical events, in order."""

        for record in result.transcript:
            metadata: dict = {"decision_index": record.index, **dict(record.detail)}
            if record.cost is not None:
                metadata["candidate_cost"] = record.cost
            if record.kind is DecisionKind.COMMITTED:
                placement = self._placement_for(record.task_id, record.resources)
                metadata["workspace_id"] = placement.workspace_id
                metadata["worker_id"] = placement.worker_id
                metadata["final"] = False
            sink.emit(
                _EVENT_TYPE[record.kind],
                outcome="rejected" if record.kind is DecisionKind.REJECTED else "ok",
                failure_code=record.failure_code,
                task_id=record.task_id,
                action_id=record.action_id,
                resources=record.resources,
                metadata=metadata,
            )

    def _write_settled_allocation(
        self, sink: JsonlTraceWriter, result: CoordinationResult
    ) -> None:
        """Exactly one ``final`` commit per task; this is what the evaluator reads."""

        offset = len(result.transcript)
        for index, (agent, bundle) in enumerate(result.final_allocation.items()):
            task_id = agent.value
            placement = self.episode.placement_of[(task_id, bundle_key(bundle))]
            sink.emit(
                "placement_committed",
                task_id=task_id,
                action_id=action_id(placement),
                resources=tuple(resource.value for resource in bundle),
                metadata={
                    "decision_index": offset + index,
                    "workspace_id": placement.workspace_id,
                    "worker_id": placement.worker_id,
                    "final": True,
                },
            )

    def _placement_for(self, task_id: str, resources: tuple[str, ...]) -> Placement:
        from ..game import Bundle, ResourceId

        bundle = Bundle(ResourceId(value) for value in resources)
        return self.episode.placement_of[(task_id, bundle_key(bundle))]
