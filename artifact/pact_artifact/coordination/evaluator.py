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
    "solver_objective",
    "solver_best_bound",
    "solver_gap",
    "solver_runtime_seconds",
    "solver_is_exact",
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
    solver_status: str
    solver_objective: float | str
    solver_best_bound: float | str
    solver_gap: float | str
    solver_runtime_seconds: float | str
    solver_is_exact: bool | str
    cost_reference_discrepancy: float
    evidence_class: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class TraceInconsistency(ValueError):
    """Raised when a trace cannot be reconciled with its declared inputs."""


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

    return EpisodeRow(
        run_id=first.run_id,
        episode_id=first.episode_id,
        method=first.method,
        seed=first.seed,
        repository=episode.manifest.repository,
        revision=episode.manifest.revision,
        manifest_checksum=first.manifest_checksum,
        parameters_checksum=first.parameters_checksum,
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
        solver_status=str(termination_event.metadata.get("solver_status", "")),
        solver_objective=termination_event.metadata.get("solver_objective", ""),
        solver_best_bound=termination_event.metadata.get("solver_best_bound", ""),
        solver_gap=termination_event.metadata.get("solver_gap", ""),
        solver_runtime_seconds=termination_event.metadata.get(
            "solver_runtime_seconds", ""
        ),
        solver_is_exact=termination_event.metadata.get("solver_is_exact", ""),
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
