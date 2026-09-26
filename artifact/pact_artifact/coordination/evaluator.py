"""Common evaluator: canonical JSONL -> one episode row.

The evaluator **recomputes** every headline value from ``manifest + parameters +
events.jsonl``.  It never trusts a number a method wrote into the trace: the runner does
record ``system_cost_reference`` on ``episode_finished``, and this module recomputes the
same quantity independently and reports the discrepancy, so a method that miscomputes
its own cost is caught rather than believed.

Outcome definitions follow ``docs/PLAN.md`` section 6.4.  Primary is modeled social
cost.  Exposure is reported as **normalized realized exposure** ``X(a) / X_max`` — the
share of the episode's maximum pairwise conflict mass that the produced allocation
actually incurs — because the frozen pairwise ``routable_conflict_share`` collapses to
1.0 for every episode carrying any interaction under a two-workspace topology and so
cannot rank allocations.  That frozen quantity is still carried through, labelled as the
feasibility diagnostic it is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..game import Allocation, Bundle, ResourceId, system_cost
from .adapter import AdaptedEpisode
from .protocol import EXACT_REFERENCE_MAX_TASKS
from .trace import CanonicalEvent, read_trace

#: Column order for `episode.csv`; frozen so paired analysis can rely on it.
EPISODE_COLUMNS = (
    "run_id",
    "episode_id",
    "method",
    "seed",
    "repository",
    "revision",
    "manifest_checksum",
    "parameters_checksum",
    "method_registry_checksum",
    "cell_plan_id",
    "cell_plan_family",
    "cell_plan_checksum",
    "inference_class",
    "selection_identity_sha256",
    "selection_lock_checksum",
    "bundle_checksum",
    "manifest_list_checksum",
    "bundle_generation_revision",
    "execution_revision",
    "repo_tree_checksum",
    "analysis_revision",
    "execution_image",
    "package_lock_checksum",
    "package_set_checksum",
    "python_version",
    "parameters_file_checksum",
    "gamma",
    "task_count",
    "interaction_density",
    "validation_capacity",
    "modeled_social_cost",
    "congestion_cost",
    "conflict_cost",
    "realized_exposure",
    "max_exposure",
    "normalized_realized_exposure",
    "routable_conflict_share_diagnostic",
    "interaction_free_co_allocation",
    "peak_worker_occupancy",
    "mean_worker_occupancy",
    "peak_resource_occupancy",
    "decisions",
    "activation_count",
    "trajectory_commit_count",
    "cas_abort_count",
    "ticket_fallback_count",
    "termination",
    "status",
    "solver_status",
    "solver_status_canonical",
    "solver_raw_status",
    "solver_termination_source",
    "solver_backend",
    "solver_backend_version",
    "solver_pulp_version",
    "solver_highspy_distribution_version",
    "solver_highs_library_version",
    "solver_highspy_native_path",
    "solver_highspy_native_sha256",
    "solver_process_gone",
    "solver_solution_status",
    "solver_identity_status",
    "solver_identity_error",
    "solver_identity_checksum",
    "solver_cbc_path",
    "solver_cbc_sha256",
    "solver_pulp_distribution_version",
    "solver_pulp_module_version",
    "solver_cbc_executable_version",
    "solver_cbc_executable_path",
    "solver_cbc_executable_sha256",
    "solver_objective",
    "solver_best_bound",
    "solver_gap",
    "solver_runtime_seconds",
    "solver_process_wall_clock_seconds",
    "solver_logical_seed",
    "solver_clp_seed",
    "solver_cbc_seed",
    "solver_threads",
    "solver_time_limit_seconds",
    "solver_process_time_limit_seconds",
    "solver_relative_gap",
    "solver_is_exact",
    "solver_allocation_is_reportable",
    "solver_solution_verified",
    "solver_optimality_proven",
    "exact_reference_exclusion_reason",
    "runtime_protocol_version",
    "protocol_checksum",
    "seed_namespace",
    "seed_slot",
    "activation_order_checksum",
    "repetition_index",
    "construction_seed",
    "construction_activation_order_checksum",
    "cost_reference_discrepancy",
    "evidence_class",
)


@dataclass(frozen=True)
class EpisodeRow:
    run_id: str
    episode_id: str
    method: str
    seed: int
    repository: str
    revision: str
    manifest_checksum: str
    parameters_checksum: str
    method_registry_checksum: str | None
    cell_plan_id: str | None
    cell_plan_family: str | None
    cell_plan_checksum: str | None
    inference_class: str | None
    selection_identity_sha256: str | None
    selection_lock_checksum: str | None
    bundle_checksum: str | None
    manifest_list_checksum: str | None
    bundle_generation_revision: str | None
    execution_revision: str | None
    repo_tree_checksum: str | None
    analysis_revision: str | None
    execution_image: str | None
    package_lock_checksum: str | None
    package_set_checksum: str | None
    python_version: str | None
    parameters_file_checksum: str
    gamma: float
    task_count: int
    interaction_density: float
    validation_capacity: float
    modeled_social_cost: float
    congestion_cost: float
    conflict_cost: float
    realized_exposure: float
    max_exposure: float
    normalized_realized_exposure: float
    routable_conflict_share_diagnostic: float
    interaction_free_co_allocation: int
    peak_worker_occupancy: int
    mean_worker_occupancy: float
    peak_resource_occupancy: int
    decisions: int
    activation_count: int
    trajectory_commit_count: int
    cas_abort_count: int
    ticket_fallback_count: int
    termination: str
    status: str
    #: Present only for solver-backed methods.  An empty string means "this method has
    #: no solver", never "the solver said nothing".
    solver_status: str | None
    solver_status_canonical: str | None
    solver_raw_status: str | None
    solver_termination_source: str | None
    solver_backend: str | None
    solver_backend_version: str | None
    solver_pulp_version: str | None
    solver_highspy_distribution_version: str | None
    solver_highs_library_version: str | None
    solver_highspy_native_path: str | None
    solver_highspy_native_sha256: str | None
    solver_process_gone: bool | None
    solver_solution_status: int | str | None
    solver_identity_status: str | None
    solver_identity_error: str | None
    solver_identity_checksum: str | None
    solver_cbc_path: str | None
    solver_cbc_sha256: str | None
    solver_pulp_distribution_version: str | None
    solver_pulp_module_version: str | None
    solver_cbc_executable_version: str | None
    solver_cbc_executable_path: str | None
    solver_cbc_executable_sha256: str | None
    solver_objective: float | str | None
    solver_best_bound: float | str | None
    solver_gap: float | str | None
    solver_runtime_seconds: float | str | None
    solver_process_wall_clock_seconds: float | str | None
    solver_logical_seed: int | str | None
    solver_clp_seed: int | str | None
    solver_cbc_seed: int | str | None
    solver_threads: int | str | None
    solver_time_limit_seconds: float | str | None
    solver_process_time_limit_seconds: float | str | None
    solver_relative_gap: float | str | None
    solver_is_exact: bool | None
    solver_allocation_is_reportable: bool | None
    solver_solution_verified: bool | None
    solver_optimality_proven: bool | None
    exact_reference_exclusion_reason: str | None
    runtime_protocol_version: str | None
    protocol_checksum: str | None
    seed_namespace: str | None
    seed_slot: int | None
    activation_order_checksum: str | None
    repetition_index: int | None
    construction_seed: int | None
    construction_activation_order_checksum: str | None
    cost_reference_discrepancy: float
    evidence_class: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# Keep this list synchronized with the keys emitted by SolverReport.diagnostics().
# The common evaluator must preserve raw solver provenance even when a field is only
# populated for CBC or only present on an identity failure.
_SOLVER_METADATA_COLUMNS = (
    "solver_status",
    "solver_status_canonical",
    "solver_backend",
    "solver_backend_version",
    "solver_pulp_version",
    "solver_highspy_distribution_version",
    "solver_highs_library_version",
    "solver_highspy_native_path",
    "solver_highspy_native_sha256",
    "solver_pulp_distribution_version",
    "solver_pulp_module_version",
    "solver_cbc_path",
    "solver_cbc_sha256",
    "solver_cbc_executable_version",
    "solver_cbc_executable_path",
    "solver_cbc_executable_sha256",
    "solver_identity_checksum",
    "solver_identity_status",
    "solver_identity_error",
    "solver_runtime_seconds",
    "solver_process_wall_clock_seconds",
    "solver_process_gone",
    "solver_termination_source",
    "solver_raw_status",
    "solver_solution_status",
    "solver_is_exact",
    "solver_allocation_is_reportable",
    "solver_solution_verified",
    "solver_optimality_proven",
    "solver_logical_seed",
    "solver_clp_seed",
    "solver_cbc_seed",
    "solver_threads",
    "solver_time_limit_seconds",
    "solver_process_time_limit_seconds",
    "solver_relative_gap",
    "solver_objective",
    "solver_best_bound",
    "solver_gap",
)


def _solver_metadata_fields(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Copy every known SolverReport metadata field without renaming or imputing."""

    # CSV uses an empty string for an inapplicable solver field.  This is an
    # explicit absence marker, not an imputed numeric value; it preserves the
    # historical evaluator contract while retaining every emitted provenance field.
    return {
        column: (metadata[column] if column in metadata else "")
        for column in _SOLVER_METADATA_COLUMNS
    }


class TraceInconsistency(ValueError):
    """Raised when a trace cannot be reconciled with its declared inputs."""


def _row_bool(row: Mapping[str, Any], key: str) -> bool:
    value = row.get(key)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    return isinstance(value, str) and value.strip().lower() in {"true", "1", "yes"}


def exact_reference_exclusion_reason(
    row: Mapping[str, Any],
    *,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
) -> str | None:
    """Explain why a row cannot serve as the exact ILP reference.

    A verified timeout incumbent remains a valid allocation observation, but it is
    never evidence of optimality.  The distinction is kept here, at the common
    evaluator boundary, so analysis code cannot accidentally use solver status alone.
    """

    if (
        isinstance(exact_reference_max_tasks, bool)
        or not isinstance(exact_reference_max_tasks, int)
        or exact_reference_max_tasks < 1
    ):
        raise ValueError("exact_reference_max_tasks must be a positive integer")
    status = str(row.get("solver_status", "")).strip().lower()
    if not status:
        return "not_solver_reference"
    if status in {"unavailable", "none"}:
        return "solver_unavailable"
    if status in {"error", "failed"}:
        source = str(row.get("solver_termination_source", "")).strip().lower()
        if source in {"process_supervisor", "supervisor", "process_hard"} or row.get(
            "solver_process_gone"
        ) is False:
            return "solver_supervisor_error"
        return "solver_error"
    if status in {"timed_out", "timeout", "feasible_timeout"}:
        if not _row_bool(row, "solver_solution_verified"):
            return "timeout_without_verified_incumbent"
        return "timeout_incumbent_not_exact"
    if status != "optimal":
        return "solver_status_not_optimal"
    if str(row.get("runtime_protocol_version", "")).strip() == "runtime-confirmatory-v5":
        try:
            task_count = int(str(row.get("task_count", "")))
        except (TypeError, ValueError):
            return "task_count_not_verified"
        if task_count > exact_reference_max_tasks:
            return "budgeted_n_gt_16_not_exact"
        if task_count < 1:
            return "task_count_not_verified"
    if not _row_bool(row, "solver_solution_verified"):
        return "optimality_proof_not_verified"
    if not _row_bool(row, "solver_optimality_proven"):
        return "optimality_proof_not_verified"
    if not _row_bool(row, "solver_allocation_is_reportable"):
        return "allocation_not_reportable"
    if not _row_bool(row, "solver_process_gone"):
        return "solver_process_not_gone"
    return None


def is_exact_reference_eligible(
    row: Mapping[str, Any],
    *,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
) -> bool:
    """Return whether a solver row has a verified, proven optimum."""

    return (
        exact_reference_exclusion_reason(
            row, exact_reference_max_tasks=exact_reference_max_tasks
        )
        is None
    )


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TraceInconsistency(message)


def reconstruct_allocation(
    events: Iterable[CanonicalEvent], episode: AdaptedEpisode
) -> tuple[Allocation, dict[str, CanonicalEvent]]:
    """Rebuild the allocation from the settled ``placement_committed`` events.

    A method with a trajectory (PACT) commits a task several times; exactly one commit
    per task carries ``final: true`` and is the allocation under evaluation.  Earlier
    commits are audit history for the convergence claims and are deliberately not
    summed into any metric here.
    """

    committed: dict[str, CanonicalEvent] = {}
    for event in events:
        if event.event_type != "placement_committed" or event.outcome != "ok":
            continue
        if not event.metadata.get("final", False):
            continue
        _require(
            event.task_id not in committed,
            f"task {event.task_id} has more than one final commit in one trace",
        )
        committed[str(event.task_id)] = event

    expected = set(episode.manifest.demands())
    _require(
        set(committed) == expected,
        f"trace commits {sorted(set(committed))} but the manifest declares "
        f"{sorted(expected)}",
    )

    bundles = {}
    for task_id, event in committed.items():
        bundle = Bundle(ResourceId(value) for value in event.resources)
        agent = next(
            agent
            for agent in episode.instance.initial_allocation.agents
            if agent.value == task_id
        )
        _require(
            bundle in episode.instance.candidates[agent],
            f"task {task_id} committed a bundle outside its frozen candidate set",
        )
        bundles[agent] = bundle
    return Allocation(bundles), committed


def _exposure(allocation: Allocation, episode: AdaptedEpisode) -> tuple[float, float, int]:
    """Realized exposure ``X(a)``, its maximum, and interaction-free co-allocation."""

    interaction = episode.manifest.interaction
    demands = episode.manifest.demands()
    placements = {
        agent.value: episode.placement_of[(agent.value, "|".join(r.value for r in bundle))]
        for agent, bundle in allocation.items()
    }

    realized = 0.0
    maximum = 0.0
    conflicted: set[str] = set()
    for left, right in combinations(sorted(demands), 2):
        weight = interaction.pair_weight(demands[left], demands[right])
        maximum += weight
        if placements[left].workspace_id == placements[right].workspace_id:
            realized += weight
            if weight > 0:
                conflicted.update((left, right))
    free = len(demands) - len(conflicted)
    return realized, maximum, free


def _occupancy(allocation: Allocation) -> tuple[int, float, int]:
    counts: dict[str, int] = {}
    for _, bundle in allocation.items():
        for resource in bundle:
            counts[resource.value] = counts.get(resource.value, 0) + 1
    workers = [
        count for name, count in counts.items() if name.startswith("validation_worker[")
    ]
    peak_worker = max(workers) if workers else 0
    mean_worker = math.fsum(workers) / len(workers) if workers else 0.0
    peak_resource = max(counts.values()) if counts else 0
    return peak_worker, mean_worker, peak_resource


def evaluate_trace(path: str | Path, episode: AdaptedEpisode) -> EpisodeRow:
    """Produce one episode row from one canonical trace."""

    events = list(read_trace(path))
    _require(bool(events), f"{path} is empty")

    first, last = events[0], events[-1]
    _require(
        first.event_type == "episode_started",
        f"{path} does not begin with episode_started",
    )
    _require(
        last.event_type == "episode_finished",
        f"{path} does not end with episode_finished",
    )
    _require(
        first.manifest_checksum == episode.manifest.checksum(),
        "trace manifest checksum does not match the manifest supplied to the evaluator",
    )
    _require(
        first.parameters_checksum == episode.parameters.checksum,
        "trace parameters checksum does not match the parameters supplied",
    )

    status = str(last.metadata.get("status", "unknown"))
    allocation, _ = reconstruct_allocation(events, episode)

    instance = episode.instance
    gamma = episode.parameters.gamma
    total = system_cost(allocation, instance.graph, instance.delays, gamma)

    realized, maximum, free = _exposure(allocation, episode)
    conflict_cost = 2.0 * gamma * realized
    congestion_cost = total - conflict_cost

    # A solver that never ran produced no allocation of its own: the trace carries the
    # frozen starting allocation so the contract holds, and the row must not present its
    # cost as a result.  `solver_status` is what a table filters on.
    reference = last.metadata.get("system_cost_reference")
    discrepancy = (
        abs(float(reference) - total) if isinstance(reference, (int, float)) else 0.0
    )

    termination_events = [
        event
        for event in events
        if event.event_type in {"method_converged", "method_terminated"}
    ]
    _require(
        len(termination_events) == 1,
        f"{path} must contain exactly one termination event",
    )
    termination_event = termination_events[0]
    activation_count = sum(event.event_type == "activation_started" for event in events)
    trajectory_commits = [
        event
        for event in events
        if event.event_type == "placement_committed"
        and not event.metadata.get("final", False)
    ]
    cas_abort_count = sum(
        event.event_type == "placement_rejected"
        and event.failure_code == "cas_version_conflict"
        for event in events
    )
    ticket_fallback_count = sum(
        event.metadata.get("commit_mode") == "ticket"
        for event in trajectory_commits
    )

    peak_worker, mean_worker, peak_resource = _occupancy(allocation)
    pair_count = episode.manifest.task_count * (episode.manifest.task_count - 1) // 2
    positive_pairs = sum(
        weight > 0 for weight in episode.instance.task_interactions.values()
    )
    interaction_density = positive_pairs / pair_count if pair_count else 0.0
    validation_capacity = (
        episode.manifest.candidate_generation.topology.validation_workers
        / episode.manifest.task_count
    )
    solver_fields = _solver_metadata_fields(termination_event.metadata)
    if (
        not solver_fields.get('solver_identity_checksum')
        and getattr(first, 'solver_identity_checksum', '')
    ):
        solver_fields['solver_identity_checksum'] = first.solver_identity_checksum

    return EpisodeRow(
        run_id=first.run_id,
        episode_id=first.episode_id,
        method=first.method,
        seed=first.seed,
        repository=episode.manifest.repository,
        revision=episode.manifest.revision,
        manifest_checksum=first.manifest_checksum,
        parameters_checksum=first.parameters_checksum,
        method_registry_checksum=getattr(first, 'method_registry_checksum', None),
        cell_plan_id=getattr(first, 'cell_plan_id', None),
        cell_plan_family=getattr(first, 'cell_plan_family', None),
        cell_plan_checksum=getattr(first, 'cell_plan_checksum', None),
        inference_class=getattr(first, 'inference_class', None),
        selection_identity_sha256=getattr(
            first, 'selection_identity_sha256', None
        ),
        selection_lock_checksum=getattr(first, 'selection_lock_checksum', None),
        bundle_checksum=getattr(first, 'bundle_checksum', None),
        manifest_list_checksum=getattr(first, 'manifest_list_checksum', None),
        bundle_generation_revision=getattr(
            first, 'bundle_generation_revision', None
        ),
        execution_revision=getattr(first, 'execution_revision', None),
        repo_tree_checksum=getattr(first, 'repo_tree_checksum', None),
        analysis_revision=getattr(first, 'analysis_revision', None),
        execution_image=getattr(first, 'execution_image', None),
        package_lock_checksum=getattr(first, 'package_lock_checksum', None),
        package_set_checksum=getattr(first, 'package_set_checksum', None),
        python_version=getattr(first, 'python_version', None),
        parameters_file_checksum=episode.parameters.file_checksum,
        gamma=gamma,
        task_count=episode.manifest.task_count,
        interaction_density=interaction_density,
        validation_capacity=validation_capacity,
        modeled_social_cost=total,
        congestion_cost=congestion_cost,
        conflict_cost=conflict_cost,
        realized_exposure=realized,
        max_exposure=maximum,
        normalized_realized_exposure=(realized / maximum) if maximum > 0 else 0.0,
        routable_conflict_share_diagnostic=episode.manifest.routable.share,
        interaction_free_co_allocation=free,
        peak_worker_occupancy=peak_worker,
        mean_worker_occupancy=mean_worker,
        peak_resource_occupancy=peak_resource,
        decisions=int(termination_event.metadata["decisions"]),
        activation_count=activation_count,
        trajectory_commit_count=len(trajectory_commits),
        cas_abort_count=cas_abort_count,
        ticket_fallback_count=ticket_fallback_count,
        termination=str(termination_event.metadata["termination"]),
        status=status,
        **solver_fields,
        exact_reference_exclusion_reason=exact_reference_exclusion_reason(
            {
                **solver_fields,
                "runtime_protocol_version": getattr(
                    first, "runtime_protocol_version", None
                ),
                "task_count": episode.manifest.task_count,
            }
        ),
        runtime_protocol_version=getattr(first, "runtime_protocol_version", None),
        protocol_checksum=getattr(first, "protocol_checksum", None),
        seed_namespace=getattr(first, "seed_namespace", None),
        seed_slot=getattr(first, "seed_slot", None),
        activation_order_checksum=getattr(first, "activation_order_checksum", None),
        repetition_index=getattr(first, "repetition_index", None),
        construction_seed=getattr(first, "construction_seed", None),
        construction_activation_order_checksum=getattr(
            first, "construction_activation_order_checksum", None
        ),
        cost_reference_discrepancy=discrepancy,
        evidence_class=episode.manifest.evidence_class,
    )


def rows_to_csv(rows: Iterable[Mapping[str, Any]], path: str | Path) -> Path:
    """Write episode rows with the frozen column order."""

    import csv

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(EPISODE_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row[column] for column in EPISODE_COLUMNS})
    return destination


def append_episode_row(row: Mapping[str, Any], path: str | Path) -> Path:
    """Append one evaluated row and flush it as a resumable checkpoint."""

    import csv
    import os

    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not destination.exists() or destination.stat().st_size == 0
    with destination.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(EPISODE_COLUMNS))
        if needs_header:
            writer.writeheader()
        writer.writerow({column: row[column] for column in EPISODE_COLUMNS})
        stream.flush()
        os.fsync(stream.fileno())
    return destination
