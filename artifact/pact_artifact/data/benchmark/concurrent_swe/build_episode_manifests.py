"""Join H episodes, immutable demands, and candidate placements into manifests."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

from pact_artifact.coordination.workload.demand import TaskDemand
from pact_artifact.coordination.workload.manifest import (
    MANIFEST_SCHEMA_VERSION,
    EpisodeManifest,
    TaskEntry,
)
from pact_artifact.coordination.workload.placement import (
    CandidateGeneration,
    Placement,
    ReplicaTopology,
)
from pact_artifact.coordination.workload.routable import AbstractInteraction, RoutableConflictReport

from .workload_revision.core import read_rows, sha256, write_json, write_rows


SCHEMA = "pact.swesmith-episode-manifest-candidate/v1"
CAPACITY_LEVELS = (
    "sensitivity_w1_v0.5x", "sensitivity_w1_v1x", "sensitivity_w1_v2x",
    "sensitivity_w2_v0.5x", "primary", "sensitivity_w2_v2x",
    "sensitivity_w4_v0.5x", "sensitivity_w4_v1x", "sensitivity_w4_v2x",
)


def _topologies_by_episode_capacity(
    candidate_rows: Sequence[dict[str, Any]],
) -> dict[tuple[str, str], ReplicaTopology]:
    """Bind authoritative candidate topology to one episode/capacity identity.

    Candidate rows are the source of truth for ``A_i``.  A topology may not be
    inferred from row order or shared only by its capacity label because the
    validation-worker count is episode-size dependent.
    """

    topologies: dict[tuple[str, str], ReplicaTopology] = {}
    seen_tasks: set[tuple[str, str, str]] = set()
    for row in candidate_rows:
        episode_id = str(row["episode_id"])
        level = str(row["capacity_level"])
        key = (episode_id, level)
        topology = ReplicaTopology(
            int(row["workspace_replicas"]), int(row["validation_workers"])
        )
        embedded = row.get("candidate_generation", {}).get("topology", {})
        embedded_topology = ReplicaTopology(
            int(embedded["workspace_replicas"]), int(embedded["validation_workers"])
        )
        if embedded_topology != topology:
            raise ValueError(
                f"candidate row {episode_id}/{level} has inconsistent topology metadata"
            )
        previous = topologies.get(key)
        if previous is not None and previous != topology:
            raise ValueError(
                f"candidate rows for {episode_id}/{level} disagree on topology: "
                f"{previous.to_json()} vs {topology.to_json()}"
            )
        topologies[key] = topology
        task_key = (episode_id, level, str(row["task_id"]))
        if task_key in seen_tasks:
            raise ValueError(f"duplicate candidate row for {task_key}")
        seen_tasks.add(task_key)
        for placement in row["placements"]:
            if (
                int(placement["workspace_id"]) >= topology.workspace_replicas
                or int(placement["worker_id"]) >= topology.validation_workers
            ):
                raise ValueError(
                    f"candidate placement for {episode_id}/{level}/{row['task_id']} "
                    "is outside authoritative topology"
                )
    return topologies


def _repo_relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _routable_report(demands: dict[str, TaskDemand], candidates: dict[str, tuple[Placement, ...]], interaction: AbstractInteraction, workspaces: int) -> RoutableConflictReport:
    task_ids = sorted(demands)
    pair_count = len(task_ids) * (len(task_ids) - 1) // 2
    total = 0.0
    nonzero = 0
    for index, left_id in enumerate(task_ids):
        for right_id in task_ids[index + 1:]:
            weight = interaction.pair_weight(demands[left_id], demands[right_id])
            total += weight
            if weight > 0:
                nonzero += 1
    if workspaces >= 2:
        return RoutableConflictReport(0.0, total, 0.0 if total == 0 else 1.0, pair_count, nonzero, pair_count - nonzero)
    return RoutableConflictReport(total, total, 0.0, pair_count, 0, pair_count)


def build_episode_manifests(*, episodes: Path, demands: Path, candidates: Path, graph_edges: Path, graph_report: Path, parameters: Path, output_root: Path, root: Path | None = None, supersedes: str | None = None) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    episodes, demands, candidates, graph_edges, graph_report, parameters, output_root = tuple(
        path.resolve() for path in (episodes, demands, candidates, graph_edges, graph_report, parameters, output_root)
    )
    for path in (episodes, demands, candidates, graph_edges, graph_report, parameters):
        if not path.exists():
            raise FileNotFoundError(path)
    if output_root.exists() and any(output_root.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty {output_root}")
    output_root.mkdir(parents=True, exist_ok=True)

    episode_rows = read_rows(episodes)
    demand_rows = read_rows(demands)
    candidate_rows = read_rows(candidates)
    edge_rows = read_rows(graph_edges)
    graph_metadata = _load_json(graph_report)
    demand_by_id = {
        row["task_id"]: TaskDemand(row["task_id"], row["granularity"], row["repo_resources"], row["required_tests"])
        for row in demand_rows
    }
    candidates_by_key: dict[tuple[str, str], dict[str, list[Placement]]] = defaultdict(dict)
    topology_by_episode_capacity = _topologies_by_episode_capacity(candidate_rows)
    for row in candidate_rows:
        key = (row["episode_id"], row["capacity_level"])
        placements = tuple(Placement(item["workspace_id"], item["worker_id"]) for item in row["placements"])
        candidates_by_key[key][row["task_id"]] = list(placements)

    edges_by_repo: dict[str, dict[tuple[str, str], float]] = defaultdict(dict)
    for row in edge_rows:
        edges_by_repo[row["repository_id"]][(row["resource_a"], row["resource_b"])] = float(row["weight_candidate"])
    manifest_index = []
    pilot_checked: set[str] = set()
    manifest_count = 0
    for episode in sorted(episode_rows, key=lambda row: row["episode_id"]):
        task_ids = tuple(episode["task_ids"])
        for level in CAPACITY_LEVELS:
            try:
                topology = topology_by_episode_capacity[(episode["episode_id"], level)]
            except KeyError as error:
                raise ValueError(
                    f"missing authoritative topology for {episode['episode_id']}/{level}"
                ) from error
            generation = CandidateGeneration("uniform_workspace_worker_product", 1, topology)
            episode_candidates = candidates_by_key[(episode["episode_id"], level)]
            if set(episode_candidates) != set(task_ids):
                raise ValueError(f"candidate/task mismatch for {episode['episode_id']} {level}")
            episode_demands = {task_id: demand_by_id[task_id] for task_id in task_ids}
            interaction = AbstractInteraction(edges=edges_by_repo[episode["repository_id"]], default_collision=1.0)
            entries = tuple(TaskEntry(episode_demands[task_id], tuple(episode_candidates[task_id])) for task_id in sorted(task_ids))
            for entry in entries:
                entry.validate()
            routable = _routable_report(episode_demands, {entry.demand.task_id: entry.placements for entry in entries}, interaction, generation.topology.workspace_replicas)
            manifest_id = f"{episode['episode_id']}__{level}"
            manifest = EpisodeManifest(
                schema_version=MANIFEST_SCHEMA_VERSION,
                episode_id=manifest_id,
                repository=episode["repository_id"],
                revision=episode["base_commit_full"],
                tasks=entries,
                candidate_generation=generation,
                interaction=interaction,
                interaction_provenance=(
                    f"COCHANGE candidate graph; edges={graph_metadata['outputs']['edges']['sha256']}; "
                    f"graph_report={sha256(graph_report)}; default_collision=1.0"
                ),
                seed=int(episode["construction_seed"]),
                activation_order=tuple(sorted(task_ids)),
                routable=routable,
                parameters_file_checksum=sha256(parameters),
                notes={
                    "evidence_class": "candidate",
                    "capacity_level": level,
                    "activation_order_rule": "lexicographic_task_id",
                    "density_target_quantile": episode["density_target_quantile"],
                    "density_target_delta": episode["density_target_delta"],
                    "actual_delta": episode["actual_delta"],
                    "rho": episode["rho"],
                    "h_edges": episode["h_edges"],
                    "h_input_sha256": graph_metadata["inputs"]["h_nodes"]["sha256"],
                    "g_scope": "COCHANGE-only; temporal v2; ancestry-bounded",
                    "g_weight_status": "FROZEN_COCHANGE_JACCARD_V1",
                    "task_count": episode["N"],
                },
            )
            # Full candidate closure is checked above. Run the more expensive full
            # manifest validator on one episode per topology as a construction gate.
            if level not in pilot_checked:
                manifest.validate()
                pilot_checked.add(level)
            directory = output_root / level
            directory.mkdir(exist_ok=True)
            path = directory / f"{manifest_id}.json"
            path.write_text(manifest.serialize(), encoding="utf-8")
            manifest_index.append({"manifest_id": manifest_id, "episode_id": episode["episode_id"], "capacity_level": level, "path": _repo_relative(path, root), "sha256": hashlib.sha256(manifest.serialize().encode()).hexdigest(), "task_count": manifest.task_count, "routable_conflict_share": routable.share})
            manifest_count += 1
    index_path = output_root / "manifest_index.parquet"
    report_path = output_root / "episode_manifest_build_report.json"
    write_rows(index_path, manifest_index)
    report = {
        "schema": SCHEMA,
        "status": "PASS",
        "evidence_class": "candidate",
        "episodes": len(episode_rows),
        "capacity_levels": list(CAPACITY_LEVELS),
        "manifests": manifest_count,
        "primary_manifests": len(episode_rows),
        "sensitivity_manifests": manifest_count - len(episode_rows),
        "validated_topologies": sorted(pilot_checked),
        "validation_scope": "all TaskEntry candidate closures; one full EpisodeManifest.validate pilot per topology",
        "parameters_file_sha256": sha256(parameters),
        "inputs": {name: {"path": _repo_relative(path, root), "sha256": sha256(path)} for name, path in (("episodes", episodes), ("demands", demands), ("candidates", candidates), ("graph_edges", graph_edges), ("graph_report", graph_report), ("parameters", parameters))},
        "outputs": {"manifest_index": {"path": _repo_relative(index_path, root), "sha256": sha256(index_path)}, "manifest_root": _repo_relative(output_root, root)},
    }
    if supersedes:
        report["supersedes"] = supersedes
    report["report_payload_sha256"] = hashlib.sha256((json.dumps(report, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()).hexdigest()
    write_json(report_path, report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--demands", type=Path, required=True)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--graph-edges", type=Path, required=True)
    parser.add_argument("--graph-report", type=Path, required=True)
    parser.add_argument("--parameters", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--supersedes")
    print(json.dumps(build_episode_manifests(**vars(parser.parse_args(argv))), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
