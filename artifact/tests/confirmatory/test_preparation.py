from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from pact_artifact.data.confirmatory.preparation import (
    CANDIDATE_STATUS,
    expand_episodes,
    largest_remainder_quotas,
    overlap_metrics,
    prepare,
    repository_split,
    sampled_episode,
    sampled_episodes,
    select_episode_candidates,
    stratified_select,
)


def _write_parquet(path: Path, rows: list[dict]) -> Path:
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def _write_json(path: Path, value: dict) -> Path:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    return path


def test_stratified_repository_split_is_exact_disjoint_and_order_invariant():
    repositories = [
        {
            "repository_id": f"owner/repo-{index:02d}",
            "base_commit_full": f"{index + 1:040x}",
            "repository_size_stratum": ("SMALL", "MEDIUM", "LARGE")[index % 3],
            "cache_path": f"repos/{index}",
        }
        for index in range(30)
    ]
    counts = {row["repository_id"]: 40 for row in repositories}
    edges = {row["repository_id"]: 3 for row in repositories}
    first = repository_split(
        repositories,
        counts,
        edges,
        maximum_n=32,
        pilot_size=5,
        confirmatory_size=20,
        maximum_confirmatory_size=24,
        seed=17,
        namespace="fixture",
    )
    second = repository_split(
        list(reversed(repositories)),
        counts,
        edges,
        maximum_n=32,
        pilot_size=5,
        confirmatory_size=20,
        maximum_confirmatory_size=24,
        seed=17,
        namespace="fixture",
    )
    membership = lambda rows: {
        row["repository_id"]: row["partition"] for row in rows
    }
    assert membership(first) == membership(second)
    assert sum(row["partition"] == "pilot" for row in first) == 5
    assert sum(row["partition"] == "confirmatory_initial" for row in first) == 20
    assert sum(row["partition"] == "confirmatory_expansion" for row in first) == 4
    assert sum(row["partition"] == "reserve" for row in first) == 1
    expansion_ranks = sorted(
        row["reserve_rank"]
        for row in first
        if row["partition"] == "confirmatory_expansion"
    )
    assert expansion_ranks == [1, 2, 3, 4]
    assert sorted(
        row["candidate_rank"]
        for row in first
        if row["partition"] in {"confirmatory_initial", "confirmatory_expansion"}
    ) == list(range(1, 25))
    assert sum(largest_remainder_quotas({str(i): str(i % 3) for i in range(30)}, 5).values()) == 5
    assert len(stratified_select({str(i): str(i % 3) for i in range(30)}, 5, seed=1, namespace="x")) == 5


def test_continuous_episode_search_and_expansion_are_deterministic():
    task_ids = [f"t{index}" for index in range(8)]
    adjacency = {task: set() for task in task_ids}
    for left, right in (("t0", "t1"), ("t1", "t2"), ("t2", "t0"), ("t6", "t7")):
        adjacency[left].add(right)
        adjacency[right].add(left)
    chosen_a, metrics_a = sampled_episode(
        task_ids, adjacency, 4, target_fraction=0.75, samples=32, seed=9
    )
    chosen_b, metrics_b = sampled_episode(
        list(reversed(task_ids)), adjacency, 4, target_fraction=0.75, samples=32, seed=9
    )
    assert chosen_a == chosen_b
    assert metrics_a == metrics_b
    assert overlap_metrics(chosen_a, adjacency)["delta"] == metrics_a["delta"]

    workload = {
        "workload_id": "wl-1",
        "repository_id": "owner/repo",
        "base_commit_full": "a" * 40,
        "partition": "confirmatory_initial",
        "task_ids": chosen_a,
        "N": 4,
        "delta": metrics_a["delta"],
        "rho": metrics_a["rho"],
    }
    episodes = expand_episodes(
        [workload],
        workspace_replicas=2,
        worker_multipliers=[0.5, 1.0, 2.0],
        activation_seeds=[1, 2],
    )
    assert len(episodes) == 6
    assert {row["validation_workers"] for row in episodes} == {2, 4, 8}
    assert len({row["episode_id"] for row in episodes}) == 6


def test_repository_split_preserves_frozen64_ineligible_rows_with_null_ranks():
    repositories = [
        {
            "repository_id": f"owner/repo-{index:02d}",
            "base_commit_full": f"{index + 1:040x}",
            "repository_size_stratum": ("SMALL", "MEDIUM", "LARGE")[index % 3],
            "cache_path": f"repos/{index}",
        }
        for index in range(64)
    ]
    counts = {row["repository_id"]: 32 for row in repositories}
    for index, count in ((0, 8), (1, 29), (2, 11), (3, 17)):
        counts[f"owner/repo-{index:02d}"] = count

    rows = repository_split(
        repositories,
        counts,
        {},
        maximum_n=32,
        pilot_size=5,
        confirmatory_size=20,
        maximum_confirmatory_size=40,
        seed=17,
        namespace="fixture",
    )

    ineligible = [row for row in rows if row["partition"] == "ineligible"]
    assert len(rows) == 64
    assert len(ineligible) == 4
    assert {row["eligible_h_tasks"] for row in ineligible} == {8, 11, 17, 29}
    assert all(row["candidate_rank"] is None for row in ineligible)
    assert all(row["reserve_rank"] is None for row in ineligible)
    assert all(
        row["exclusion_reason"] == "ELIGIBLE_H_TASKS_LT_MAX_PRIMARY_N"
        for row in ineligible
    )
    assert sum(row["partition"] == "pilot" for row in rows) == 5
    assert sum(row["partition"] == "confirmatory_initial" for row in rows) == 20
    assert sum(row["partition"] == "confirmatory_expansion" for row in rows) == 20
    assert sum(row["partition"] == "reserve" for row in rows) == 15


def test_rho_is_diagnostic_and_does_not_break_delta_ties():
    candidates = {
        ("a", "b", "c"): {"delta": 1.0, "rho": 1.0},
        ("d", "e", "f"): {"delta": 1.0, "rho": 1.0 / 3.0},
    }

    selected = select_episode_candidates(candidates, [0.5])

    assert selected[0][0] == ["a", "b", "c"]
    assert selected[0][1]["rho"] == 1.0
    assert selected[0][1]["rho_selection_role"] == "diagnostic_only"
    assert selected[0][1]["selection_tie_break"] == "canonical_task_tuple_v1"


def test_multiple_workloads_are_distinct_and_report_collapsed_delta_support():
    task_ids = [f"t{index}" for index in range(6)]
    adjacency = {task: set() for task in task_ids}

    selected = sampled_episodes(
        task_ids,
        adjacency,
        4,
        target_fractions=[0.2, 0.5, 0.8],
        samples=16,
        seed=7,
    )

    assert len(selected) == 1
    assert len({tuple(task_ids) for task_ids, _ in selected}) == 1
    assert {metrics["delta"] for _, metrics in selected} == {0.0}
    assert {
        metrics["density_support_status"] for _, metrics in selected
    } == {"DENSITY_SUPPORT_COLLAPSED"}


def test_prepare_emits_candidate_only_inputs_without_n64(tmp_path):
    revision = "a" * 40
    repositories = []
    nodes = []
    edges = []
    strict = []
    for repo_index in range(3):
        repository_id = f"owner/repo-{repo_index}"
        repositories.append(
            {
                "repository_id": repository_id,
                "base_commit_full": revision,
                "repository_size_stratum": ("SMALL", "MEDIUM", "LARGE")[repo_index],
                "cache_path": str(tmp_path / f"repo-{repo_index}"),
            }
        )
        for task_index in range(32):
            task_id = f"r{repo_index}-t{task_index}"
            target_files = (
                ["shared.py"] if task_index < 2 else [f"src/file_{task_index}.py"]
            )
            strict.append({"instance_id": task_id, "eligible": True})
            nodes.append(
                {
                    "source_dataset": "fixture",
                    "source_version": "v1",
                    "source_record_id": task_id,
                    "instance_id": task_id,
                    "repository_id": repository_id,
                    "base_commit_full": revision,
                    "target_files": target_files,
                    "fail_to_pass": [f"tests/test_{task_index}.py::test_case"],
                    "pass_to_pass": [],
                    "eligible": True,
                    "repository_size_stratum": repositories[-1]["repository_size_stratum"],
                }
            )
        edges.append(
            {
                "repository_id": repository_id,
                "task_i": f"r{repo_index}-t0",
                "task_j": f"r{repo_index}-t1",
                "shared_target_files": ["shared.py"],
            }
        )

    tasks_path = _write_parquet(tmp_path / "tasks.parquet", strict)
    nodes_path = _write_parquet(tmp_path / "nodes.parquet", nodes)
    edges_path = _write_parquet(tmp_path / "edges.parquet", edges)
    repositories_path = _write_parquet(tmp_path / "repositories.parquet", repositories)
    parameters_path = tmp_path / "parameters.yaml"
    parameters_path.write_text(
        """capacity:
  workspace_replicas_primary: 2
  workspace_replicas_sensitivity: [1, 4]
  validation_worker_multipliers: [0.5, 1.0, 2.0]
""",
        encoding="utf-8",
    )
    decision = {
        "schema": "pact.static-allocation-data-protocol/v1",
        "status": "PROPOSED_FOR_TEAM_FREEZE",
        "scope": {
            "primary_n": [4, 8, 16, 32],
            "absolute_overlap_tiers": False,
        },
        "repository_protocol": {
            "pilot_repositories": 1,
            "initial_confirmatory_repositories": 2,
            "maximum_confirmatory_repositories": 2,
            "split_seed": 11,
            "split_namespace": "fixture",
        },
        "episode_protocol": {
            "candidate_samples_per_repository_n": 8,
            "candidate_target_fractions": [0.2, 0.5, 0.8],
            "search_stability_budgets": [4, 8],
            "search_stability_final_budget": 8,
            "search_stability_seeds": [201, 202],
            "activation_seeds": [101, 102],
            "workspace_replicas": 2,
            "validation_worker_multipliers": [0.5, 1.0, 2.0],
        },
    }
    decision_path = _write_json(tmp_path / "decision.json", decision)
    output = tmp_path / "out"
    config = {
        "schema": "pact.confirmatory-preparation-config/v1",
        "status": "CANDIDATE_ONLY",
        "decision_record": str(decision_path),
        "tasks": str(tasks_path),
        "h_nodes": str(nodes_path),
        "h_edges": str(edges_path),
        "repositories": str(repositories_path),
        "parameters": str(parameters_path),
        "output_root": str(output),
    }
    config_path = _write_json(tmp_path / "config.json", config)

    report = prepare(config_path)

    assert report["status"] == CANDIDATE_STATUS
    assert report["promotion_allowed"] is False
    assert report["n64_included"] is False
    assert report["repositories"] == {
        "pilot": 1,
        "confirmatory_initial": 2,
        "eligible": 3,
        "ineligible": 0,
    }
    assert report["workloads"]["pilot"] <= 12
    assert report["workloads"]["confirmatory_initial"] <= 24
    assert report["episode_rows"]["pilot"] == report["workloads"]["pilot"] * 6
    assert report["episode_rows"]["confirmatory_initial"] == (
        report["workloads"]["confirmatory_initial"] * 6
    )
    assert report["workloads_per_repository_n"]["requested"] == 3
    assert report["workloads_per_repository_n"]["observed_min"] >= 1
    assert report["workloads_per_repository_n"]["observed_max"] <= 3
    assert report["search_stability"]["final_budget"] == 8
    assert set(pq.read_table(output / "workloads.parquet", columns=["N"])["N"].to_pylist()) == {4, 8, 16, 32}
    assert (output / "search_stability.parquet").is_file()
    assert (output / "confirmatory_40_manifest.json").is_file()
    assert (output / "candidate_lock.json").is_file()
