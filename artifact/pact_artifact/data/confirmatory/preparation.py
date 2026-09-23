"""Prepare candidate repository splits and episode inputs for static allocation.

This stage is deliberately pre-confirmatory.  It consumes the strict SWE-Smith
population and Task-Overlap Graph H, creates a deterministic repository-level split,
selects multiple workload episodes across each repository/N continuous-delta range,
records blinded search-stability evidence, and projects the resource universe needed by
the independent Git co-change extractor.  It never promotes its own outputs: the
protocol record and G policy must be explicitly frozen first.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from .decision_identity import decision_semantic_sha256

CONFIG_SCHEMA = "pact.confirmatory-preparation-config/v1"
DECISION_SCHEMA = "pact.static-allocation-data-protocol/v1"
REPORT_SCHEMA = "pact.confirmatory-preparation-report/v1"
CANDIDATE_STATUS = "CANDIDATE_NOT_FROZEN"


class PreparationError(ValueError):
    """An input or generated candidate violates the preparation contract."""


def _digest(*parts: object) -> str:
    payload = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _seed(*parts: object) -> int:
    return int(_digest(*parts)[:16], 16) % (2**63 - 1)


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _portable_repository_path(value: object) -> str:
    """Keep a repository-relative cache reference instead of a workstation path."""

    normalized = str(value or "").replace("\\", "/")
    marker = "artifact/data/repos/"
    position = normalized.lower().find(marker)
    return normalized[position:] if position >= 0 else normalized


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise PreparationError(f"{path} must contain a JSON object")
    return value


def _read_parquet(path: Path, columns: Sequence[str]) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PreparationError(f"input does not exist: {path}")
    available = set(pq.read_schema(path).names)
    missing = set(columns) - available
    if missing:
        raise PreparationError(f"{path} is missing columns: {sorted(missing)}")
    return [
        row
        for batch in pq.ParquetFile(path).iter_batches(columns=list(columns), batch_size=4096)
        for row in batch.to_pylist()
    ]


def _write_parquet(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise PreparationError(f"refusing to write an empty table: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def largest_remainder_quotas(strata: dict[str, str], size: int) -> dict[str, int]:
    """Allocate an exact sample size proportionally across declared strata."""

    counts = Counter(strata.values())
    if not counts or size < 0 or size > len(strata):
        raise PreparationError("invalid stratified sample size")
    if size == 0:
        return {key: 0 for key in sorted(counts)}
    quotas = {key: size * count // len(strata) for key, count in counts.items()}
    order = sorted(
        counts,
        key=lambda key: (-(size * counts[key] % len(strata)), key),
    )
    for key in order[: size - sum(quotas.values())]:
        quotas[key] += 1
    return quotas


def stratified_select(
    strata: dict[str, str], size: int, *, seed: int, namespace: str
) -> set[str]:
    quotas = largest_remainder_quotas(strata, size)
    selected: set[str] = set()
    for stratum in sorted(quotas):
        members = sorted(
            (repo for repo, value in strata.items() if value == stratum),
            key=lambda repo: (_digest(namespace, seed, stratum, repo), repo),
        )
        selected.update(members[: quotas[stratum]])
    if len(selected) != size:
        raise PreparationError("stratified selection did not produce the requested size")
    return selected


def repository_split(
    repositories: list[dict[str, Any]],
    node_counts: dict[str, int],
    edge_counts: dict[str, int],
    *,
    maximum_n: int,
    pilot_size: int,
    confirmatory_size: int,
    maximum_confirmatory_size: int | None = None,
    seed: int,
    namespace: str,
) -> list[dict[str, Any]]:
    """Create disjoint, deterministic pilot/confirmatory/reserve partitions.

    The expansion cohort is selected before outcomes are available.  It is the
    only reserve subset that the registered 20-to-40 pilot gate may activate;
    repositories left in ``reserve`` require a new protocol version.
    """

    maximum_confirmatory_size = (
        confirmatory_size
        if maximum_confirmatory_size is None
        else int(maximum_confirmatory_size)
    )
    if maximum_confirmatory_size < confirmatory_size:
        raise PreparationError(
            "maximum confirmatory size cannot be smaller than the initial size"
        )

    eligible = {
        str(row["repository_id"]): row
        for row in repositories
        if node_counts.get(str(row["repository_id"]), 0) >= maximum_n
    }
    ineligible = {
        str(row["repository_id"]): row
        for row in repositories
        if str(row["repository_id"]) not in eligible
    }
    if len(eligible) < pilot_size + maximum_confirmatory_size:
        raise PreparationError(
            "not enough repositories support the maximum primary N for the "
            "pilot and maximum confirmatory cohort"
        )
    strata = {
        repo: str(row["repository_size_stratum"])
        for repo, row in eligible.items()
    }
    pilot = stratified_select(
        strata, pilot_size, seed=seed, namespace=f"{namespace}:pilot"
    )
    remaining_strata = {repo: value for repo, value in strata.items() if repo not in pilot}
    confirmatory = stratified_select(
        remaining_strata,
        confirmatory_size,
        seed=seed,
        namespace=f"{namespace}:confirmatory",
    )
    if pilot & confirmatory:
        raise PreparationError("repository split is not disjoint")

    expansion_size = maximum_confirmatory_size - confirmatory_size
    reserve_strata = {
        repo: value
        for repo, value in remaining_strata.items()
        if repo not in confirmatory
    }
    expansion = (
        set()
        if expansion_size == 0
        else stratified_select(
            reserve_strata,
            expansion_size,
            seed=seed,
            namespace=f"{namespace}:confirmatory-expansion",
        )
    )
    ordered_expansion = sorted(
        expansion,
        key=lambda repo: (_digest(namespace, seed, "reserve-order", repo), repo),
    )
    ordered_unused = sorted(
        (repo for repo in reserve_strata if repo not in expansion),
        key=lambda repo: (_digest(namespace, seed, "reserve-order", repo), repo),
    )
    reserve_rank = {
        repo: rank
        for rank, repo in enumerate(ordered_expansion + ordered_unused, start=1)
    }
    candidate_rank = {
        repo: rank for rank, repo in enumerate(sorted(confirmatory), start=1)
    }
    candidate_rank.update(
        {
            repo: rank
            for rank, repo in enumerate(
                ordered_expansion, start=len(candidate_rank) + 1
            )
        }
    )

    result = []
    for repo, row in sorted(eligible.items()):
        partition = (
            "pilot"
            if repo in pilot
            else "confirmatory_initial"
            if repo in confirmatory
            else "confirmatory_expansion"
            if repo in expansion
            else "reserve"
        )
        node_count = node_counts[repo]
        edge_count = edge_counts.get(repo, 0)
        full_density = (
            2 * edge_count / (node_count * (node_count - 1)) if node_count > 1 else 0.0
        )
        result.append(
            {
                "repository_id": repo,
                "base_commit_full": str(row["base_commit_full"]),
                "repository_size_stratum": str(row["repository_size_stratum"]),
                "repository_local_path": _portable_repository_path(row.get("cache_path")),
                "eligible_h_tasks": node_count,
                "h_edges": edge_count,
                "full_h_rho_diagnostic": full_density,
                "eligibility_status": "ELIGIBLE_FROZEN_PRE_PILOT",
                "exclusion_reason": None,
                "partition": partition,
                "candidate_rank": candidate_rank.get(repo),
                "reserve_rank": reserve_rank.get(repo),
                "split_seed": seed,
                "split_namespace": namespace,
                "status": CANDIDATE_STATUS,
            }
        )
    for repo, row in sorted(ineligible.items()):
        result.append(
            {
                "repository_id": repo,
                "base_commit_full": str(row["base_commit_full"]),
                "repository_size_stratum": str(row["repository_size_stratum"]),
                "repository_local_path": _portable_repository_path(row.get("cache_path")),
                "eligible_h_tasks": node_counts.get(repo, 0),
                "h_edges": edge_counts.get(repo, 0),
                "full_h_rho_diagnostic": 0.0,
                "eligibility_status": "INELIGIBLE_COMMON_SUPPORT",
                "exclusion_reason": "ELIGIBLE_H_TASKS_LT_MAX_PRIMARY_N",
                "partition": "ineligible",
                "candidate_rank": None,
                "reserve_rank": None,
                "split_seed": seed,
                "split_namespace": namespace,
                "status": CANDIDATE_STATUS,
            }
        )
    return result


def overlap_metrics(task_ids: Sequence[str], adjacency: dict[str, set[str]]) -> dict[str, Any]:
    chosen = set(task_ids)
    if not task_ids or len(chosen) != len(task_ids):
        raise PreparationError("episode task IDs must be non-empty and unique")
    degrees = {task: len(adjacency[task] & chosen) for task in task_ids}
    edge_count = sum(degrees.values()) // 2
    unseen = set(task_ids)
    components: list[int] = []
    while unseen:
        stack = [min(unseen)]
        unseen.remove(stack[0])
        size = 0
        while stack:
            task = stack.pop()
            size += 1
            neighbors = adjacency[task] & unseen
            unseen -= neighbors
            stack.extend(sorted(neighbors))
        components.append(size)
    n = len(task_ids)
    return {
        "delta": sum(value > 0 for value in degrees.values()) / n,
        "rho": 2 * edge_count / (n * (n - 1)) if n > 1 else 0.0,
        "induced_edge_count": edge_count,
        "degree_min": min(degrees.values()),
        "degree_max": max(degrees.values()),
        "connected_component_count": len(components),
        "lcc_fraction": max(components) / n,
    }


def sampled_episode(
    task_ids: Sequence[str],
    adjacency: dict[str, set[str]],
    n: int,
    *,
    target_fraction: float,
    samples: int,
    seed: int,
) -> tuple[list[str], dict[str, Any]]:
    """Choose one candidate over the observed continuous-delta candidate range.

    ``rho`` is computed and returned as a structural diagnostic, but deliberately does
    not participate in selection.  Ties on distance to the target delta use the
    canonical task tuple only.
    """

    selected = sampled_episodes(
        task_ids,
        adjacency,
        n,
        target_fractions=[target_fraction],
        samples=samples,
        seed=seed,
    )
    task_set, metrics = selected[0]
    return task_set, metrics


def _candidate_pool(
    task_ids: Sequence[str],
    adjacency: dict[str, set[str]],
    n: int,
    *,
    samples: int,
    seed: int,
) -> tuple[dict[tuple[str, ...], dict[str, Any]], int]:
    """Build a deterministic candidate pool and report duplicate random draws."""

    universe = sorted(task_ids)
    if len(universe) < n:
        raise PreparationError(f"repository has {len(universe)} tasks but N={n}")
    if samples < 2:
        raise PreparationError("candidate sample budget must be at least two")
    rng = random.Random(seed)
    candidates: dict[tuple[str, ...], dict[str, Any]] = {}
    deterministic = [
        tuple(universe[:n]),
        tuple(sorted(universe, key=lambda task: (len(adjacency[task]), task))[:n]),
        tuple(sorted(universe, key=lambda task: (-len(adjacency[task]), task))[:n]),
    ]
    for candidate in deterministic:
        chosen = tuple(sorted(candidate))
        candidates[chosen] = overlap_metrics(chosen, adjacency)
    duplicate_draws = 0
    for _ in range(samples):
        chosen = tuple(sorted(rng.sample(universe, n)))
        if chosen in candidates:
            duplicate_draws += 1
        else:
            candidates[chosen] = overlap_metrics(chosen, adjacency)
    return candidates, duplicate_draws


def select_episode_candidates(
    candidates: dict[tuple[str, ...], dict[str, Any]],
    target_fractions: Sequence[float],
    *,
    duplicate_draws: int = 0,
) -> list[tuple[list[str], dict[str, Any]]]:
    """Select distinct candidates across within-repository delta targets.

    Selection is based only on distance to ``delta`` and canonical task identity.
    ``rho`` remains in the returned diagnostics and never breaks a selection tie.
    """

    fractions = [float(value) for value in target_fractions]
    if not candidates:
        raise PreparationError("candidate pool is empty")
    if not fractions or any(not 0 < value < 1 for value in fractions):
        raise PreparationError("target fractions must lie strictly between zero and one")
    if len(fractions) != len(set(fractions)):
        raise PreparationError("target fractions must be unique")
    values = [float(metrics["delta"]) for metrics in candidates.values()]
    observed_min, observed_max = min(values), max(values)
    available = dict(candidates)
    selected: list[tuple[list[str], dict[str, Any]]] = []
    for target_index, target_fraction in enumerate(fractions):
        if not available:
            break
        target_delta = observed_min + target_fraction * (observed_max - observed_min)
        chosen, metrics = min(
            available.items(),
            key=lambda item: (
                abs(float(item[1]["delta"]) - target_delta),
                item[0],
            ),
        )
        # One row per distinct observed delta is enough for the planned
        # within-repository density support.  Keeping another task set with the
        # same delta would inflate the workload count without adding support for
        # the primary method-by-density analysis.
        chosen_delta = float(metrics["delta"])
        available = {
            task_tuple: candidate_metrics
            for task_tuple, candidate_metrics in available.items()
            if float(candidate_metrics["delta"]) != chosen_delta
        }
        selected.append(
            (
                list(chosen),
                {
                    **metrics,
                    "target_index": target_index,
                    "target_fraction": target_fraction,
                    "target_delta_within_observed_range": target_delta,
                    "observed_candidate_delta_min": observed_min,
                    "observed_candidate_delta_max": observed_max,
                    "candidate_count": len(candidates),
                    "duplicate_random_draws": duplicate_draws,
                    "selection_tie_break": "canonical_task_tuple_v1",
                    "rho_selection_role": "diagnostic_only",
                },
            )
        )
    distinct_delta = len({float(metrics["delta"]) for _, metrics in selected})
    support_status = (
        "DISTINCT_DELTA_SUPPORT"
        if distinct_delta == len(selected) and len(selected) == len(fractions)
        else "DENSITY_SUPPORT_COLLAPSED"
    )
    for _, metrics in selected:
        metrics["requested_workloads"] = len(fractions)
        metrics["selected_workloads"] = len(selected)
        metrics["selected_distinct_delta_count"] = distinct_delta
        metrics["density_support_status"] = support_status
    return selected


def sampled_episodes(
    task_ids: Sequence[str],
    adjacency: dict[str, set[str]],
    n: int,
    *,
    target_fractions: Sequence[float],
    samples: int,
    seed: int,
) -> list[tuple[list[str], dict[str, Any]]]:
    candidates, duplicate_draws = _candidate_pool(
        task_ids, adjacency, n, samples=samples, seed=seed
    )
    return select_episode_candidates(
        candidates, target_fractions, duplicate_draws=duplicate_draws
    )


def build_workloads(
    split_rows: list[dict[str, Any]],
    nodes_by_repo: dict[str, list[dict[str, Any]]],
    adjacency_by_repo: dict[str, dict[str, set[str]]],
    *,
    n_levels: Sequence[int],
    target_fractions: Sequence[float],
    samples: int,
    seed: int,
    namespace: str,
    h_node_ref: str,
    h_edge_ref: str,
) -> list[dict[str, Any]]:
    """Build density candidates for every outcome-independent authorized cohort."""

    active = [
        row
        for row in split_rows
        if row["partition"]
        in {"pilot", "confirmatory_initial", "confirmatory_expansion"}
    ]
    result: list[dict[str, Any]] = []
    for partition in ("pilot", "confirmatory_initial", "confirmatory_expansion"):
        repos = [row for row in active if row["partition"] == partition]
        for n in n_levels:
            for row in repos:
                repo = row["repository_id"]
                construction_seed = _seed(namespace, seed, partition, repo, n)
                selections = sampled_episodes(
                    [node["instance_id"] for node in nodes_by_repo[repo]],
                    adjacency_by_repo[repo],
                    n,
                    target_fractions=target_fractions,
                    samples=samples,
                    seed=construction_seed,
                )
                for task_ids, metrics in selections:
                    workload_id = "wl-" + _digest(
                        repo, row["base_commit_full"], n, task_ids
                    )[:24]
                    result.append(
                        {
                            "workload_id": workload_id,
                            "repository_id": repo,
                            "base_commit_full": row["base_commit_full"],
                            "partition": partition,
                            "task_ids": task_ids,
                            "N": n,
                            **metrics,
                            "construction_seed": construction_seed,
                            "construction_method": "within_repository_delta_support_v2",
                            "source_refs": [h_node_ref, h_edge_ref],
                            "status": CANDIDATE_STATUS,
                        }
                    )
    return sorted(
        result,
        key=lambda row: (
            row["partition"], row["repository_id"], row["N"], row["target_index"]
        ),
    )


def search_stability_rows(
    split_rows: list[dict[str, Any]],
    nodes_by_repo: dict[str, list[dict[str, Any]]],
    adjacency_by_repo: dict[str, dict[str, set[str]]],
    *,
    n_levels: Sequence[int],
    target_fractions: Sequence[float],
    budgets: Sequence[int],
    audit_seeds: Sequence[int],
    namespace: str,
) -> list[dict[str, Any]]:
    """Create method-blind evidence for choosing a final candidate-search budget."""

    normalized_budgets = sorted({int(value) for value in budgets})
    normalized_seeds = sorted({int(value) for value in audit_seeds})
    if not normalized_budgets or normalized_budgets[0] < 2 or not normalized_seeds:
        raise PreparationError("search-stability budgets and seeds must be non-empty")
    rows: list[dict[str, Any]] = []
    active = (
        row
        for row in split_rows
        if row["partition"]
        in {"pilot", "confirmatory_initial", "confirmatory_expansion"}
    )
    for split in sorted(active, key=lambda row: row["repository_id"]):
        repo = split["repository_id"]
        task_ids = [row["instance_id"] for row in nodes_by_repo[repo]]
        for n in n_levels:
            for budget in normalized_budgets:
                for audit_seed in normalized_seeds:
                    seed = _seed(namespace, "search-stability", audit_seed, repo, n)
                    selections = sampled_episodes(
                        task_ids,
                        adjacency_by_repo[repo],
                        n,
                        target_fractions=target_fractions,
                        samples=budget,
                        seed=seed,
                    )
                    first = selections[0][1]
                    selected_deltas = [float(metrics["delta"]) for _, metrics in selections]
                    selected_ids = [task_ids for task_ids, _ in selections]
                    rows.append(
                        {
                            "repository_id": repo,
                            "repository_size_stratum": split["repository_size_stratum"],
                            "partition": split["partition"],
                            "N": n,
                            "budget": budget,
                            "audit_seed": audit_seed,
                            "candidate_count": int(first["candidate_count"]),
                            "duplicate_random_draws": int(first["duplicate_random_draws"]),
                            "duplicate_rate": float(first["duplicate_random_draws"]) / budget,
                            "observed_delta_min": float(first["observed_candidate_delta_min"]),
                            "observed_delta_max": float(first["observed_candidate_delta_max"]),
                            "selected_deltas": selected_deltas,
                            "selected_distinct_delta_count": len(set(selected_deltas)),
                            "selected_support_digest": _digest(selected_ids),
                            "density_support_status": first["density_support_status"],
                            "rho_selection_role": "diagnostic_only",
                            "status": "BLINDED_STRUCTURAL_EVIDENCE_ONLY",
                        }
                    )
    return rows


def expand_episodes(
    workloads: Iterable[dict[str, Any]],
    *,
    workspace_replicas: int,
    worker_multipliers: Sequence[float],
    activation_seeds: Sequence[int],
) -> list[dict[str, Any]]:
    result = []
    for workload in workloads:
        for multiplier in worker_multipliers:
            workers = max(1, math.floor(int(workload["N"]) * float(multiplier) + 0.5))
            for activation_seed in activation_seeds:
                episode_id = (
                    "ep-"
                    + _digest(
                        workload["workload_id"], workspace_replicas, multiplier, activation_seed
                    )[:24]
                )
                result.append(
                    {
                        "episode_id": episode_id,
                        "workload_id": workload["workload_id"],
                        "repository_id": workload["repository_id"],
                        "base_commit_full": workload["base_commit_full"],
                        "partition": workload["partition"],
                        "task_ids": workload["task_ids"],
                        "N": workload["N"],
                        "delta": workload["delta"],
                        "rho": workload["rho"],
                        "workspace_replicas": workspace_replicas,
                        "validation_worker_multiplier": float(multiplier),
                        "validation_workers": workers,
                        "seed": int(activation_seed),
                        "source_refs": [f"workloads.parquet#{workload['workload_id']}"],
                        "status": CANDIDATE_STATUS,
                    }
                )
    ids = [row["episode_id"] for row in result]
    if len(ids) != len(set(ids)):
        raise PreparationError("episode identity collision")
    return result


def resource_projection(
    workloads: Iterable[dict[str, Any]], node_lookup: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    tasks_by_resource: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    workloads_by_resource: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    partitions_by_resource: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for workload in workloads:
        for task_id in workload["task_ids"]:
            node = node_lookup[task_id]
            for resource in sorted(set(node["target_files"] or [])):
                key = (workload["repository_id"], workload["base_commit_full"], resource)
                tasks_by_resource[key].add(task_id)
                workloads_by_resource[key].add(workload["workload_id"])
                partitions_by_resource[key].add(workload["partition"])
    return [
        {
            "repository_id": repo,
            "base_commit_full": revision,
            "resource": resource,
            "selected_task_count": len(tasks_by_resource[key]),
            "selected_workload_count": len(workloads_by_resource[key]),
            "partitions": sorted(partitions_by_resource[key]),
            "status": CANDIDATE_STATUS,
        }
        for key in sorted(tasks_by_resource)
        for repo, revision, resource in [key]
    ]


def _validate_parameters(path: Path, decision: dict[str, Any]) -> None:
    parameters = yaml.safe_load(path.read_text(encoding="utf-8"))
    capacity = parameters.get("capacity", {})
    episode = decision["episode_protocol"]
    if capacity.get("workspace_replicas_primary") != episode["workspace_replicas"]:
        raise PreparationError("workspace replica policy differs from parameters.yaml")
    if [float(value) for value in capacity.get("validation_worker_multipliers", [])] != [
        float(value) for value in episode["validation_worker_multipliers"]
    ]:
        raise PreparationError("validation capacity grid differs from parameters.yaml")


def prepare(config_path: str | Path) -> dict[str, Any]:
    config_path = Path(config_path)
    config = _read_json(config_path)
    if config.get("schema") != CONFIG_SCHEMA or config.get("status") != "CANDIDATE_ONLY":
        raise PreparationError("preparation config must be CANDIDATE_ONLY v1")
    paths = {
        key: Path(config[key])
        for key in ("decision_record", "tasks", "h_nodes", "h_edges", "repositories", "parameters")
    }
    decision = _read_json(paths["decision_record"])
    if decision.get("schema") != DECISION_SCHEMA:
        raise PreparationError("unexpected decision-record schema")
    if decision.get("status") not in {"PROPOSED_FOR_TEAM_FREEZE", "FROZEN"}:
        raise PreparationError("decision record is not an approved preparation input")
    scope = decision["scope"]
    n_levels = tuple(int(value) for value in scope["primary_n"])
    if n_levels != (4, 8, 16, 32) or 64 in n_levels or scope["absolute_overlap_tiers"]:
        raise PreparationError("scope must use primary N={4,8,16,32} and continuous overlap")
    _validate_parameters(paths["parameters"], decision)

    strict_ids = {
        str(row["instance_id"])
        for row in _read_parquet(paths["tasks"], ["instance_id", "eligible"])
        if row["eligible"] is True
    }
    node_columns = [
        "source_dataset", "source_version", "source_record_id", "instance_id",
        "repository_id", "base_commit_full", "target_files", "fail_to_pass",
        "pass_to_pass", "eligible", "repository_size_stratum",
    ]
    nodes = _read_parquet(paths["h_nodes"], node_columns)
    if any(row["eligible"] is not True for row in nodes):
        raise PreparationError("H contains an ineligible task")
    node_ids = [str(row["instance_id"]) for row in nodes]
    if len(node_ids) != len(set(node_ids)) or not set(node_ids) <= strict_ids:
        raise PreparationError("H nodes are not a unique subset of the strict task population")
    node_lookup = {str(row["instance_id"]): row for row in nodes}
    nodes_by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in nodes:
        nodes_by_repo[str(row["repository_id"])].append(row)

    adjacency_by_repo = {
        repo: {str(row["instance_id"]): set() for row in rows}
        for repo, rows in nodes_by_repo.items()
    }
    edge_counts: Counter[str] = Counter()
    for batch in pq.ParquetFile(paths["h_edges"]).iter_batches(
        columns=["repository_id", "task_i", "task_j", "shared_target_files"],
        batch_size=8192,
    ):
        for edge in batch.to_pylist():
            repo = str(edge["repository_id"])
            left, right = str(edge["task_i"]), str(edge["task_j"])
            if repo not in adjacency_by_repo:
                continue
            if left not in adjacency_by_repo[repo] or right not in adjacency_by_repo[repo]:
                raise PreparationError("H edge has a dangling or cross-repository endpoint")
            expected = sorted(
                set(node_lookup[left]["target_files"] or [])
                & set(node_lookup[right]["target_files"] or [])
            )
            if expected != sorted(set(edge["shared_target_files"] or [])) or not expected:
                raise PreparationError("H edge evidence differs from target-file intersection")
            adjacency_by_repo[repo][left].add(right)
            adjacency_by_repo[repo][right].add(left)
            edge_counts[repo] += 1

    repositories = _read_parquet(
        paths["repositories"],
        ["repository_id", "base_commit_full", "repository_size_stratum", "cache_path"],
    )
    repository_policy = decision["repository_protocol"]
    expected_frame_size = repository_policy.get("sampling_frame_population")
    expected_frame_hash = repository_policy.get("current_selected_repositories_sha256")
    expected_strata = repository_policy.get("sampling_frame_strata")
    repository_ids = [str(row["repository_id"]) for row in repositories]
    if expected_frame_size is not None and (
        len(repositories) != int(expected_frame_size)
        or len(repository_ids) != len(set(repository_ids))
    ):
        raise PreparationError("Frozen64 sampling-frame size or identity is invalid")
    if expected_frame_hash is not None and _sha256(paths["repositories"]) != str(
        expected_frame_hash
    ):
        raise PreparationError("Frozen64 selected-repository checksum differs from protocol")
    if expected_strata is not None and dict(
        Counter(str(row["repository_size_stratum"]) for row in repositories)
    ) != {str(key): int(value) for key, value in expected_strata.items()}:
        raise PreparationError("Frozen64 repository-size strata differ from protocol")
    node_counts = {repo: len(rows) for repo, rows in nodes_by_repo.items()}
    split_rows = repository_split(
        repositories,
        node_counts,
        dict(edge_counts),
        maximum_n=max(n_levels),
        pilot_size=int(repository_policy["pilot_repositories"]),
        confirmatory_size=int(repository_policy["initial_confirmatory_repositories"]),
        maximum_confirmatory_size=int(
            repository_policy["maximum_confirmatory_repositories"]
        ),
        seed=int(repository_policy["split_seed"]),
        namespace=str(repository_policy["split_namespace"]),
    )
    expected_eligible = int(repository_policy.get("eligible_repositories", len(split_rows)))
    expected_ineligible = int(repository_policy.get("ineligible_repositories", 0))
    observed_eligible = [
        row
        for row in split_rows
        if row["eligibility_status"] == "ELIGIBLE_FROZEN_PRE_PILOT"
    ]
    observed_ineligible = [
        row
        for row in split_rows
        if row["eligibility_status"] == "INELIGIBLE_COMMON_SUPPORT"
    ]
    if (
        len(observed_eligible) != expected_eligible
        or len(observed_ineligible) != expected_ineligible
    ):
        raise PreparationError("Frozen64 eligibility counts differ from the decision record")
    expected_ineligible_records = {
        str(row["repository_id"]): int(row["eligible_h_tasks"])
        for row in repository_policy.get("ineligible_repository_records", [])
    }
    observed_ineligible_records = {
        str(row["repository_id"]): int(row["eligible_h_tasks"])
        for row in observed_ineligible
    }
    if expected_ineligible_records and (
        observed_ineligible_records != expected_ineligible_records
    ):
        raise PreparationError(
            "Frozen64 ineligible repositories differ from the decision record"
        )
    active_repos = {
        row["repository_id"]
        for row in split_rows
        if row["partition"]
        in {"pilot", "confirmatory_initial", "confirmatory_expansion"}
    }
    for repo in active_repos:
        revisions = {str(row["base_commit_full"]) for row in nodes_by_repo[repo]}
        split_revision = next(row["base_commit_full"] for row in split_rows if row["repository_id"] == repo)
        if revisions != {split_revision}:
            raise PreparationError(f"repository {repo} does not have one pinned revision")

    episode_policy = decision["episode_protocol"]
    final_budget = int(episode_policy["search_stability_final_budget"])
    candidate_budget = int(episode_policy["candidate_samples_per_repository_n"])
    stability_budgets = [
        int(value) for value in episode_policy["search_stability_budgets"]
    ]
    if candidate_budget != final_budget or final_budget not in stability_budgets:
        raise PreparationError(
            "production candidate budget must equal the registered final stability budget"
        )
    workloads = build_workloads(
        split_rows,
        nodes_by_repo,
        adjacency_by_repo,
        n_levels=n_levels,
        target_fractions=[
            float(value) for value in episode_policy["candidate_target_fractions"]
        ],
        samples=candidate_budget,
        seed=int(repository_policy["split_seed"]),
        namespace=str(repository_policy["split_namespace"]),
        h_node_ref=str(paths["h_nodes"]),
        h_edge_ref=str(paths["h_edges"]),
    )
    stability = search_stability_rows(
        split_rows,
        nodes_by_repo,
        adjacency_by_repo,
        n_levels=n_levels,
        target_fractions=[
            float(value) for value in episode_policy["candidate_target_fractions"]
        ],
        budgets=stability_budgets,
        audit_seeds=[int(value) for value in episode_policy["search_stability_seeds"]],
        namespace=str(repository_policy["split_namespace"]),
    )
    episodes = expand_episodes(
        workloads,
        workspace_replicas=int(episode_policy["workspace_replicas"]),
        worker_multipliers=[float(value) for value in episode_policy["validation_worker_multipliers"]],
        activation_seeds=[int(value) for value in episode_policy["activation_seeds"]],
    )
    projection = resource_projection(workloads, node_lookup)
    selected_ids = {task for workload in workloads for task in workload["task_ids"]}
    selected_tasks = [row for row in nodes if row["instance_id"] in selected_ids]
    support_by_repository_n: dict[tuple[str, int], str] = {}
    for workload in workloads:
        key = (str(workload["repository_id"]), int(workload["N"]))
        status = str(workload["density_support_status"])
        previous = support_by_repository_n.setdefault(key, status)
        if previous != status:
            raise PreparationError("density support status drift within repository/N")

    output = Path(config["output_root"])
    if output.exists():
        raise FileExistsError(f"refusing to overwrite candidate output: {output}")
    output.mkdir(parents=True)
    _write_parquet(output / "repository_split.parquet", split_rows)
    _write_parquet(output / "workloads.parquet", workloads)
    _write_parquet(output / "selected_tasks.parquet", selected_tasks)
    _write_parquet(output / "resource_projection.parquet", projection)
    _write_parquet(output / "search_stability.parquet", stability)
    _write_parquet(output / "episodes_all_candidate.parquet", episodes)
    pilot_episodes = [row for row in episodes if row["partition"] == "pilot"]
    confirmatory_episodes = [row for row in episodes if row["partition"] == "confirmatory_initial"]
    expansion_episodes = [
        row for row in episodes if row["partition"] == "confirmatory_expansion"
    ]
    maximum_confirmatory_episodes = confirmatory_episodes + expansion_episodes
    _write_parquet(output / "episodes_pilot_candidate.parquet", pilot_episodes)
    _write_parquet(output / "episodes_confirmatory_candidate.parquet", confirmatory_episodes)
    if expansion_episodes:
        _write_parquet(
            output / "episodes_confirmatory_expansion_candidate.parquet",
            expansion_episodes,
        )
    _write_parquet(
        output / "episodes_confirmatory_maximum_candidate.parquet",
        maximum_confirmatory_episodes,
    )
    candidate_g40_rows = sorted(
        (
            {
                "candidate_rank": int(row["candidate_rank"]),
                "repository_id": str(row["repository_id"]),
                "base_commit_full": str(row["base_commit_full"]),
                "source_partition": str(row["partition"]),
                "reserve_rank": row["reserve_rank"],
            }
            for row in split_rows
            if row["partition"]
            in {"confirmatory_initial", "confirmatory_expansion"}
        ),
        key=lambda row: row["candidate_rank"],
    )
    maximum_confirmatory = int(repository_policy["maximum_confirmatory_repositories"])
    initial_confirmatory = int(repository_policy["initial_confirmatory_repositories"])
    if [row["candidate_rank"] for row in candidate_g40_rows] != list(
        range(1, maximum_confirmatory + 1)
    ):
        raise PreparationError("Candidate-G40 ranks are not contiguous")
    if any(
        row["source_partition"] != "confirmatory_initial"
        for row in candidate_g40_rows[:initial_confirmatory]
    ) or any(
        row["source_partition"] != "confirmatory_expansion"
        for row in candidate_g40_rows[initial_confirmatory:]
    ):
        raise PreparationError("Candidate-G40 partition ordering differs from policy")
    _write_json(
        output / "confirmatory_40_manifest.json",
        {
            "schema": "pact.confirmatory-g40-manifest/v1",
            "status": CANDIDATE_STATUS,
            "decision_semantic_sha256": decision_semantic_sha256(decision),
            "repositories": candidate_g40_rows,
        },
    )

    inputs = {key: {"path": str(path), "sha256": _sha256(path)} for key, path in paths.items()}
    outputs = {
        path.name: _sha256(path)
        for path in sorted(output.iterdir())
        if path.suffix in {".parquet", ".json"}
    }
    report = {
        "schema": REPORT_SCHEMA,
        "status": CANDIDATE_STATUS,
        "promotion_allowed": False,
        "promotion_blocker": "Candidate-G40 graph package is absent",
        "primary_n": list(n_levels),
        "n64_included": False,
        "repositories": {
            **dict(Counter(row["partition"] for row in split_rows)),
            "eligible": len(observed_eligible),
            "ineligible": len(observed_ineligible),
        },
        "workloads": dict(Counter(row["partition"] for row in workloads)),
        "workloads_per_repository_n": {
            "requested": len(episode_policy["candidate_target_fractions"]),
            "observed_min": min(
                Counter((row["repository_id"], row["N"]) for row in workloads).values()
            ),
            "observed_max": max(
                Counter((row["repository_id"], row["N"]) for row in workloads).values()
            ),
        },
        "density_support_workload_rows": dict(
            Counter(row["density_support_status"] for row in workloads)
        ),
        "density_support_repository_n": dict(Counter(support_by_repository_n.values())),
        "search_stability": {
            "status": "BLINDED_AUDIT_WITH_PREDECLARED_HARD_CAP",
            "budgets": sorted({row["budget"] for row in stability}),
            "audit_seeds": sorted({row["audit_seed"] for row in stability}),
            "rows": len(stability),
            "rho_selection_role": "diagnostic_only",
            "final_budget": final_budget,
            "selection_rule": "fixed_hard_cap_independent_of_method_outcomes",
        },
        "episode_rows": dict(Counter(row["partition"] for row in episodes)),
        "unique_selected_tasks": len(selected_ids),
        "projected_resources": len(projection),
        "delta_by_n": {
            str(n): {
                "min": min(row["delta"] for row in workloads if row["N"] == n),
                "max": max(row["delta"] for row in workloads if row["N"] == n),
            }
            for n in n_levels
        },
        "inputs": inputs,
        "outputs": outputs,
    }
    _write_json(output / "preparation_report.json", report)
    _write_json(
        output / "candidate_lock.json",
        {
            "schema": "pact.confirmatory-preparation-candidate-lock/v1",
            "status": CANDIDATE_STATUS,
            "decision_record_sha256": inputs["decision_record"]["sha256"],
            "artifacts": {**outputs, "preparation_report.json": _sha256(output / "preparation_report.json")},
        },
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="artifact/configs/confirmatory_data_v1.json")
    args = parser.parse_args(argv)
    print(json.dumps(prepare(args.config), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
