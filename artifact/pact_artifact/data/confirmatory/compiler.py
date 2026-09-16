"""Fail-closed compiler for the current confirmatory workload.

This module is the boundary between exploratory data artifacts and reportable
static-allocation inputs. It consumes strict SWE-Smith task rows, a frozen episode
plan, Task-Overlap Graph H edges, and an independently frozen Interaction Graph G
weight specification. It recomputes overlap, validates provenance and future-leakage
gates, binds the frozen parameter file, and emits ``EpisodeManifest`` objects plus
disjoint run shards.

It deliberately does not infer G weights from H or select a co-change normalization.
Those are protocol decisions. An input G specification must already declare and freeze
its weight construction; otherwise compilation stops before creating output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from ...coordination.parameters import load_parameters
from ...coordination.workload import (
    GENERATOR_NAME,
    GENERATOR_VERSION,
    AbstractInteraction,
    CandidateGeneration,
    ReplicaTopology,
    TaskDemand,
    build_manifest,
)
from ..common import sha256_file, utc_now, write_json

CONFIRMATORY_INTERACTION_SCHEMA = "pact.confirmatory-interaction/v1"
FREEZE_REPORT_SCHEMA = "pact.confirmatory-data-freeze/v1"
PILOT_REPORT_SCHEMA = "pact.pilot-data-compile/v1"
PILOT_LOCK_SCHEMA = "pact.pilot-data-lock/v1"
ALLOWED_EDGE_TYPES = frozenset({"IMPORT", "CALL", "COCHANGE", "COVERAGE"})
PRIMARY_N = frozenset({4, 8, 16, 32})
FULL_COMMIT = re.compile(r"^[0-9a-f]{40}$")
SAFE_EPISODE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")


class ConfirmatoryDataError(ValueError):
    """An input violates a confirmatory-data gate."""


def _canonical_pair(left: Any, right: Any) -> tuple[str, str]:
    if not isinstance(left, str) or not left.strip() or left != left.strip():
        raise ConfirmatoryDataError(
            "interaction endpoints must be non-empty trimmed strings"
        )
    if not isinstance(right, str) or not right.strip() or right != right.strip():
        raise ConfirmatoryDataError(
            "interaction endpoints must be non-empty trimmed strings"
        )
    if left == right:
        raise ConfirmatoryDataError("off-diagonal interaction edge cannot be a self edge")
    return (left, right) if left < right else (right, left)


def _as_list(value: Any, field: str) -> list[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ConfirmatoryDataError(f"{field} is not a valid JSON list") from exc
    if not isinstance(value, (list, tuple)):
        raise ConfirmatoryDataError(f"{field} must be a list")
    return list(value)


def _ordered_strings(
    value: Any, field: str, *, nonempty: bool = True
) -> tuple[str, ...]:
    items = _as_list(value, field)
    if any(not isinstance(item, str) or not item.strip() for item in items):
        raise ConfirmatoryDataError(f"{field} must contain only non-empty strings")
    normalized = tuple(item.strip() for item in items)
    if nonempty and not normalized:
        raise ConfirmatoryDataError(f"{field} must not be empty")
    return normalized


def _strings(value: Any, field: str, *, nonempty: bool = True) -> tuple[str, ...]:
    return tuple(sorted(set(_ordered_strings(value, field, nonempty=nonempty))))


def _repository_resource(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ConfirmatoryDataError(f"{label} must be a non-empty trimmed string")
    path = PurePosixPath(value)
    if (
        "\\" in value
        or path.is_absolute()
        or value != path.as_posix()
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        raise ConfirmatoryDataError(
            f"{label} must be a normalized repository-relative POSIX path"
        )
    return value


def _resources(value: Any, field: str) -> tuple[str, ...]:
    return tuple(
        _repository_resource(resource, field) for resource in _strings(value, field)
    )


def _read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ConfirmatoryDataError(f"input does not exist: {path}")
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        rows = []
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8-sig").splitlines(), 1
        ):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ConfirmatoryDataError(
                    f"invalid JSON at {path}:{line_number}"
                ) from exc
            if not isinstance(value, dict):
                raise ConfirmatoryDataError(f"{path}:{line_number} must be an object")
            rows.append(value)
        return rows
    if suffix == ".json":
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(value, dict) and isinstance(value.get("rows"), list):
            value = value["rows"]
        if not isinstance(value, list) or any(
            not isinstance(row, dict) for row in value
        ):
            raise ConfirmatoryDataError(
                f"{path} must be a JSON list or an object with a rows list"
            )
        return value
    if suffix == ".parquet":
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:  # pragma: no cover - depends on local data setup
            raise ConfirmatoryDataError(
                "reading Parquet requires the project data extra"
            ) from exc
        return [
            row
            for batch in pq.ParquetFile(path).iter_batches(batch_size=2048)
            for row in batch.to_pylist()
        ]
    raise ConfirmatoryDataError(
        f"unsupported input format for {path}; use JSON, JSONL or Parquet"
    )


def _write_text_atomic(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        newline="\n",
        dir=path.parent,
        delete=False,
        suffix=".tmp",
    ) as stream:
        stream.write(value)
        temporary = Path(stream.name)
    os.replace(temporary, path)


def _commit(value: Any, label: str) -> str:
    if not isinstance(value, str) or FULL_COMMIT.fullmatch(value.lower()) is None:
        raise ConfirmatoryDataError(
            f"{label} must be a full 40-character Git commit"
        )
    return value.lower()


def _task_index(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, source in enumerate(rows, 1):
        task_id = source.get("instance_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ConfirmatoryDataError(f"task row {row_number} has no instance_id")
        if task_id in indexed:
            raise ConfirmatoryDataError(f"duplicate task instance_id {task_id!r}")
        repository = source.get("repository_id")
        if not isinstance(repository, str) or "/" not in repository:
            raise ConfirmatoryDataError(f"task {task_id} has invalid repository_id")
        if source.get("eligible") is not True:
            raise ConfirmatoryDataError(f"task {task_id} is not explicitly eligible=true")
        revision = _commit(
            source.get("base_commit_full") or source.get("base_commit"),
            f"task {task_id} base commit",
        )
        targets = _resources(
            source.get("target_files"), f"task {task_id} target_files"
        )
        fail_to_pass = _strings(
            source.get("fail_to_pass"), f"task {task_id} fail_to_pass"
        )
        pass_to_pass = _strings(
            source.get("pass_to_pass") or [],
            f"task {task_id} pass_to_pass",
            nonempty=False,
        )
        indexed[task_id] = {
            **dict(source),
            "instance_id": task_id,
            "repository_id": repository,
            "base_commit_full": revision,
            "target_files": targets,
            "required_tests": tuple(sorted(set(fail_to_pass) | set(pass_to_pass))),
        }
    return indexed


def _h_index(
    rows: Sequence[Mapping[str, Any]],
) -> dict[tuple[str, str, str], tuple[str, ...]]:
    indexed: dict[tuple[str, str, str], tuple[str, ...]] = {}
    for row_number, row in enumerate(rows, 1):
        repository = row.get("repository_id")
        left, right = row.get("task_i"), row.get("task_j")
        if (
            not isinstance(repository, str)
            or not isinstance(left, str)
            or not isinstance(right, str)
        ):
            raise ConfirmatoryDataError(
                f"H edge row {row_number} lacks repository/task IDs"
            )
        if left == right:
            raise ConfirmatoryDataError(f"H edge row {row_number} is a self edge")
        a, b = (left, right) if left < right else (right, left)
        key = (repository, a, b)
        if key in indexed:
            raise ConfirmatoryDataError(f"duplicate H edge {key}")
        indexed[key] = _resources(
            row.get("shared_target_files"),
            f"H edge {key} shared_target_files",
        )
    return indexed


def _overlap(
    repository: str,
    task_ids: Sequence[str],
    tasks: Mapping[str, Mapping[str, Any]],
    h_edges: Mapping[tuple[str, str, str], tuple[str, ...]],
) -> dict[str, Any]:
    degree = {task_id: 0 for task_id in task_ids}
    edge_count = 0
    for left_index, left in enumerate(task_ids):
        left_files = set(tasks[left]["target_files"])
        for right in task_ids[left_index + 1 :]:
            shared = tuple(sorted(left_files & set(tasks[right]["target_files"])))
            a, b = (left, right) if left < right else (right, left)
            key = (repository, a, b)
            persisted = h_edges.get(key)
            if shared and persisted is None:
                raise ConfirmatoryDataError(f"H is missing selected-task edge {key}")
            if not shared and persisted is not None:
                raise ConfirmatoryDataError(f"H has stale selected-task edge {key}")
            if shared and persisted != shared:
                raise ConfirmatoryDataError(
                    f"H edge {key} shared files {persisted} != recomputed {shared}"
                )
            if shared:
                edge_count += 1
                degree[left] += 1
                degree[right] += 1
    n = len(task_ids)
    m = sum(value > 0 for value in degree.values())
    return {
        "N": n,
        "m": m,
        "overlap_edges": edge_count,
        "delta": m / n,
        "rho": 2 * edge_count / (n * (n - 1)) if n > 1 else 0.0,
        "degree_min": min(degree.values()),
        "degree_max": max(degree.values()),
    }


def _close(left: Any, right: float) -> bool:
    return (
        isinstance(left, (int, float))
        and not isinstance(left, bool)
        and math.isclose(float(left), right, rel_tol=1e-10, abs_tol=1e-12)
    )


def _timestamp(value: Any, label: str) -> datetime:
    if not isinstance(value, str):
        raise ConfirmatoryDataError(f"{label} must be an ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ConfirmatoryDataError(f"{label} must be an ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise ConfirmatoryDataError(f"{label} must carry an explicit timezone")
    return parsed


def _load_interaction_spec(
    path: Path,
    forbidden_hashes: set[str],
    *,
    required_status: str,
) -> dict[str, Any]:
    if not path.is_file():
        raise ConfirmatoryDataError(
            f"interaction specification does not exist: {path}"
        )
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ConfirmatoryDataError("interaction specification must be an object")
    if payload.get("schema") != CONFIRMATORY_INTERACTION_SCHEMA:
        raise ConfirmatoryDataError(
            f"interaction schema must be {CONFIRMATORY_INTERACTION_SCHEMA}"
        )
    if payload.get("status") != required_status:
        raise ConfirmatoryDataError(
            f"interaction specification status must be {required_status}"
        )

    policy = payload.get("weight_policy")
    if not isinstance(policy, dict):
        raise ConfirmatoryDataError("interaction specification needs weight_policy")
    required_policy = (
        "name",
        "version",
        "normalization",
        "truncation",
        "collision_policy",
    )
    for field in required_policy:
        if policy.get(field) in (None, ""):
            raise ConfirmatoryDataError(f"interaction weight_policy lacks {field}")
    if policy.get("independent_of_h") is not True:
        raise ConfirmatoryDataError(
            "interaction weight_policy must declare independent_of_h=true"
        )
    control_policy = policy.get("zero_independent_edge_policy", "reject")
    if control_policy not in {"reject", "retain_as_declared_control"}:
        raise ConfirmatoryDataError(
            "interaction weight_policy has invalid zero_independent_edge_policy"
        )

    artifacts = payload.get("source_artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ConfirmatoryDataError(
            "interaction specification needs source_artifacts"
        )
    verified_artifacts: list[dict[str, str]] = []
    seen_artifact_paths: set[Path] = set()
    for entry in artifacts:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ConfirmatoryDataError("invalid interaction source_artifact")
        source_path = Path(entry["path"])
        if not source_path.is_absolute():
            source_path = path.parent / source_path
        source_path = source_path.resolve()
        if source_path in seen_artifact_paths:
            raise ConfirmatoryDataError(
                f"duplicate interaction source artifact: {source_path}"
            )
        seen_artifact_paths.add(source_path)
        if not source_path.is_file():
            raise ConfirmatoryDataError(
                f"interaction source artifact is missing: {source_path}"
            )
        actual = sha256_file(source_path)
        if entry.get("sha256") != actual:
            raise ConfirmatoryDataError(
                f"interaction source checksum mismatch: {source_path}"
            )
        if actual in forbidden_hashes:
            raise ConfirmatoryDataError(
                "interaction evidence reuses the task/H artifact; G must be independent of H"
            )
        verified_artifacts.append(
            {"path": source_path.as_posix(), "sha256": actual}
        )
    payload["source_artifacts"] = verified_artifacts

    repositories = payload.get("repositories")
    if not isinstance(repositories, list) or not repositories:
        raise ConfirmatoryDataError("interaction specification needs repositories")
    seen: set[str] = set()
    for entry in repositories:
        if not isinstance(entry, dict) or not isinstance(
            entry.get("repository_id"), str
        ):
            raise ConfirmatoryDataError("invalid interaction repository entry")
        repository = entry["repository_id"]
        if repository in seen:
            raise ConfirmatoryDataError(
                f"duplicate interaction repository {repository}"
            )
        seen.add(repository)
        entry["revision"] = _commit(
            entry.get("revision"), f"G revision for {repository}"
        )
        default_collision = entry.get("default_collision")
        if (
            isinstance(default_collision, bool)
            or not isinstance(default_collision, (int, float))
            or not math.isfinite(default_collision)
            or default_collision < 0
        ):
            raise ConfirmatoryDataError(
                f"G {repository} has invalid default_collision"
            )
        collision = entry.get("collision", {})
        if not isinstance(collision, dict):
            raise ConfirmatoryDataError(
                f"G {repository} collision must be an object"
            )
        for resource, weight in collision.items():
            _repository_resource(resource, f"G {repository} collision resource")
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or weight < 0
            ):
                raise ConfirmatoryDataError(
                    f"G {repository} has invalid collision weight"
                )

        edges = entry.get("edges")
        if not isinstance(edges, list):
            raise ConfirmatoryDataError(f"G {repository} edges must be a list")
        pairs: set[tuple[str, str]] = set()
        has_cochange = False
        for edge_number, edge in enumerate(edges, 1):
            if not isinstance(edge, dict):
                raise ConfirmatoryDataError(
                    f"G {repository} edge {edge_number} is invalid"
                )
            left = _repository_resource(
                edge.get("left"), f"G {repository} edge {edge_number} left"
            )
            right = _repository_resource(
                edge.get("right"), f"G {repository} edge {edge_number} right"
            )
            pair = _canonical_pair(left, right)
            if pair in pairs:
                raise ConfirmatoryDataError(
                    f"G {repository} has duplicate edge {pair}"
                )
            pairs.add(pair)
            weight = edge.get("weight")
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or weight < 0
            ):
                raise ConfirmatoryDataError(
                    f"G {repository} edge {pair} has invalid weight"
                )
            evidence_types = set(
                _strings(edge.get("evidence_types"), "evidence_types")
            )
            unknown = evidence_types - ALLOWED_EDGE_TYPES
            if unknown:
                raise ConfirmatoryDataError(
                    f"G {repository} edge {pair} has unknown evidence {unknown}"
                )
            has_cochange = has_cochange or "COCHANGE" in evidence_types
            _strings(edge.get("evidence_refs"), "evidence_refs")
            evidence_time = _timestamp(
                edge.get("evidence_timestamp"), "evidence_timestamp"
            )
            cutoff_time = _timestamp(
                edge.get("cutoff_timestamp"), "cutoff_timestamp"
            )
            if evidence_time >= cutoff_time or edge.get("future_leakage") is True:
                raise ConfirmatoryDataError(
                    f"G {repository} edge {pair} has future leakage"
                )
        if has_cochange and entry.get("windows_disjoint") is not True:
            raise ConfirmatoryDataError(
                f"G {repository} uses COCHANGE but does not declare windows_disjoint=true"
            )
    return payload


def _parameter_capacity(path: Path) -> dict[str, set[float | int]]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    capacity = payload.get("capacity") if isinstance(payload, dict) else None
    if not isinstance(capacity, dict):
        raise ConfirmatoryDataError("parameters.yaml lacks capacity")
    primary = capacity.get("workspace_replicas_primary")
    sensitivity = capacity.get("workspace_replicas_sensitivity")
    multipliers = capacity.get("validation_worker_multipliers")
    if not isinstance(primary, int) or isinstance(primary, bool):
        raise ConfirmatoryDataError("invalid primary workspace capacity")
    if not isinstance(sensitivity, list) or not isinstance(multipliers, list):
        raise ConfirmatoryDataError("invalid capacity sensitivity grid")
    return {
        "workspace_replicas": {primary, *sensitivity},
        "validation_worker_multipliers": {float(value) for value in multipliers},
    }


def _activation_order(task_ids: Sequence[str], seed: int) -> tuple[str, ...]:
    result = sorted(task_ids)
    random.Random(seed).shuffle(result)
    return tuple(result)


def _interaction_for_episode(
    repository_spec: Mapping[str, Any], resources: set[str]
) -> tuple[AbstractInteraction, tuple[str, ...], int]:
    edges: dict[tuple[str, str], float] = {}
    evidence_types: set[str] = set()
    for edge in repository_spec["edges"]:
        pair = _canonical_pair(edge["left"], edge["right"])
        if pair[0] in resources and pair[1] in resources:
            edges[pair] = float(edge["weight"])
            evidence_types.update(edge["evidence_types"])
    collision = {
        resource: float(weight)
        for resource, weight in repository_spec.get("collision", {}).items()
        if resource in resources
    }
    return (
        AbstractInteraction(
            edges=edges,
            collision=collision,
            default_collision=float(repository_spec["default_collision"]),
        ),
        tuple(sorted(evidence_types)),
        len(edges),
    )


def _require_empty_output(path: Path) -> None:
    if path.exists():
        if not path.is_dir():
            raise ConfirmatoryDataError(
                f"output root exists and is not a directory: {path}"
            )
        if any(path.iterdir()):
            raise ConfirmatoryDataError(
                f"output root is not empty: {path}; frozen evidence is never overwritten"
            )


def _shard_rows(
    rows: Sequence[dict[str, Any]], count: int
) -> list[list[dict[str, Any]]]:
    if count < 1:
        raise ConfirmatoryDataError("shard count must be positive")
    shards: list[list[dict[str, Any]]] = [[] for _ in range(count)]
    loads = [0] * count
    ordered = sorted(
        rows,
        key=lambda row: (
            -int(row["N"]),
            -int(row["validation_workers"]),
            float(row["delta"]),
            str(row["repository_id"]),
            str(row["episode_id"]),
        ),
    )
    for row in ordered:
        destination = min(
            range(count),
            key=lambda index: (loads[index], len(shards[index]), index),
        )
        shards[destination].append(row)
        loads[destination] += int(row["N"])
    for shard in shards:
        shard.sort(key=lambda row: str(row["manifest_path"]))
    return shards


def _compile_manifests(
    *,
    tasks_path: str | Path,
    episodes_path: str | Path,
    h_edges_path: str | Path,
    interaction_path: str | Path,
    parameters_path: str | Path,
    protocol_path: str | Path,
    code_revision: str,
    output_root: str | Path,
    shards: int = 4,
    allow_scaling_n64: bool = False,
    evidence_class: str,
    required_interaction_status: str,
    required_partition: str | None,
    report_schema: str,
    report_filename: str,
    lock_schema: str,
    lock_filename: str,
    compress_manifests: bool,
) -> dict[str, Any]:
    """Validate all inputs and emit provenance-bound episode manifests.

    No output directory is created until every input episode passes every gate.
    Existing non-empty output directories are refused to preserve prior evidence.
    """

    tasks_path = Path(tasks_path).resolve()
    episodes_path = Path(episodes_path).resolve()
    h_edges_path = Path(h_edges_path).resolve()
    interaction_path = Path(interaction_path).resolve()
    parameters_path = Path(parameters_path).resolve()
    protocol_path = Path(protocol_path).resolve()
    output_root = Path(output_root).resolve()
    _require_empty_output(output_root)
    revision = _commit(code_revision, "code_revision")

    for path in (
        tasks_path,
        episodes_path,
        h_edges_path,
        parameters_path,
        protocol_path,
    ):
        if not path.is_file():
            raise ConfirmatoryDataError(f"input does not exist: {path}")

    inputs = {
        "tasks": {
            "path": tasks_path.as_posix(),
            "sha256": sha256_file(tasks_path),
        },
        "episodes": {
            "path": episodes_path.as_posix(),
            "sha256": sha256_file(episodes_path),
        },
        "h_edges": {
            "path": h_edges_path.as_posix(),
            "sha256": sha256_file(h_edges_path),
        },
        "interaction": {
            "path": interaction_path.as_posix(),
            "sha256": sha256_file(interaction_path),
        },
        "parameters": {
            "path": parameters_path.as_posix(),
            "sha256": sha256_file(parameters_path),
        },
        "protocol": {
            "path": protocol_path.as_posix(),
            "sha256": sha256_file(protocol_path),
        },
    }
    forbidden_g_hashes = {
        inputs["tasks"]["sha256"],
        inputs["h_edges"]["sha256"],
    }
    interaction_spec = _load_interaction_spec(
        interaction_path,
        forbidden_g_hashes,
        required_status=required_interaction_status,
    )
    repository_g = {
        entry["repository_id"]: entry
        for entry in interaction_spec["repositories"]
    }
    interaction_checksum = inputs["interaction"]["sha256"]

    parameters = load_parameters(parameters_path)
    if parameters.file_checksum != inputs["parameters"]["sha256"]:
        raise ConfirmatoryDataError(
            "parameter loader and input checksum disagree"
        )
    capacity_grid = _parameter_capacity(parameters_path)
    tasks = _task_index(_read_rows(tasks_path))
    h_edges = _h_index(_read_rows(h_edges_path))
    episode_rows = _read_rows(episodes_path)
    if not episode_rows:
        raise ConfirmatoryDataError("episode plan is empty")

    compiled: list[tuple[Any, dict[str, Any]]] = []
    seen_episode_ids: set[str] = set()
    declared_control_count = 0
    collision_only_control_count = 0
    zero_interaction_control_count = 0
    allowed_n = set(PRIMARY_N)
    if allow_scaling_n64:
        allowed_n.add(64)

    for row_number, row in enumerate(episode_rows, 1):
        if (
            required_partition is not None
            and row.get("partition") != required_partition
        ):
            raise ConfirmatoryDataError(
                f"episode row {row_number} partition must be {required_partition!r}"
            )
        raw_task_ids = _ordered_strings(
            row.get("task_ids"), f"episode row {row_number} task_ids"
        )
        if len(raw_task_ids) != len(set(raw_task_ids)):
            raise ConfirmatoryDataError(
                f"episode row {row_number} repeats task IDs"
            )
        task_ids = tuple(sorted(raw_task_ids))
        n = row.get("N")
        if not isinstance(n, int) or isinstance(n, bool) or n != len(task_ids):
            raise ConfirmatoryDataError(
                f"episode row {row_number} N differs from task count"
            )
        if n not in allowed_n:
            raise ConfirmatoryDataError(
                f"episode row {row_number} N={n} is outside the frozen primary "
                f"grid {sorted(PRIMARY_N)}"
            )
        repository = row.get("repository_id")
        if not isinstance(repository, str) or repository not in repository_g:
            raise ConfirmatoryDataError(
                f"episode row {row_number} lacks required G for repository"
            )
        episode_revision = _commit(
            row.get("base_commit_full") or row.get("revision"),
            f"episode row {row_number} revision",
        )
        missing_tasks = [task_id for task_id in task_ids if task_id not in tasks]
        if missing_tasks:
            raise ConfirmatoryDataError(
                f"episode row {row_number} has unknown tasks {missing_tasks}"
            )
        for task_id in task_ids:
            task = tasks[task_id]
            if (task["repository_id"], task["base_commit_full"]) != (
                repository,
                episode_revision,
            ):
                raise ConfirmatoryDataError(
                    f"episode row {row_number} task {task_id} "
                    "repository/revision mismatch"
                )
        if repository_g[repository]["revision"] != episode_revision:
            raise ConfirmatoryDataError(
                f"episode row {row_number} revision differs from required G"
            )

        overlap = _overlap(repository, task_ids, tasks, h_edges)
        for field in ("delta", "rho"):
            if (
                field in row
                and row[field] is not None
                and not _close(row[field], overlap[field])
            ):
                raise ConfirmatoryDataError(
                    f"episode row {row_number} has stale {field}: "
                    f"{row[field]} != {overlap[field]}"
                )

        workspace_replicas = row.get("workspace_replicas")
        multiplier = row.get("validation_worker_multiplier")
        if (
            not isinstance(workspace_replicas, int)
            or isinstance(workspace_replicas, bool)
            or workspace_replicas not in capacity_grid["workspace_replicas"]
        ):
            raise ConfirmatoryDataError(
                f"episode row {row_number} workspace_replicas is outside "
                "parameters.yaml"
            )
        if (
            isinstance(multiplier, bool)
            or not isinstance(multiplier, (int, float))
            or float(multiplier)
            not in capacity_grid["validation_worker_multipliers"]
        ):
            raise ConfirmatoryDataError(
                f"episode row {row_number} validation_worker_multiplier is "
                "outside parameters.yaml"
            )
        worker_count = max(1, math.floor(n * float(multiplier) + 0.5))
        if row.get("validation_workers") not in (None, worker_count):
            raise ConfirmatoryDataError(
                f"episode row {row_number} validation_workers does not match "
                "N * multiplier"
            )
        seed = row.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise ConfirmatoryDataError(
                f"episode row {row_number} needs a non-negative seed"
            )
        order = (
            _ordered_strings(row["activation_order"], "activation_order")
            if row.get("activation_order") is not None
            else _activation_order(task_ids, seed)
        )
        if len(order) != len(task_ids) or sorted(order) != sorted(task_ids):
            raise ConfirmatoryDataError(
                f"episode row {row_number} activation_order is not a permutation"
            )

        episode_id = row.get("episode_id")
        if not isinstance(episode_id, str) or not episode_id.strip():
            identity = json.dumps(
                [
                    repository,
                    episode_revision,
                    list(task_ids),
                    workspace_replicas,
                    multiplier,
                    seed,
                ],
                separators=(",", ":"),
            )
            episode_id = (
                "ep-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
            )
        if SAFE_EPISODE_ID.fullmatch(episode_id) is None:
            raise ConfirmatoryDataError(
                f"episode row {row_number} episode_id is not a safe file identifier"
            )
        if episode_id in seen_episode_ids:
            raise ConfirmatoryDataError(f"duplicate episode_id {episode_id}")
        seen_episode_ids.add(episode_id)
        source_refs = _strings(
            row.get("source_refs"), f"episode {episode_id} source_refs"
        )

        demands = [
            TaskDemand(
                task_id=task_id,
                granularity="file",
                repo_resources=tasks[task_id]["target_files"],
                required_tests=tasks[task_id]["required_tests"],
            )
            for task_id in task_ids
        ]
        resources = {
            resource for demand in demands for resource in demand.repo_resources
        }
        interaction, evidence_types, g_edge_count = _interaction_for_episode(
            repository_g[repository], resources
        )
        # Same-file collision is structural bookkeeping, not independent G
        # evidence.  The default is fail-closed.  A frozen protocol may instead
        # retain no-independent-edge episodes as explicitly labelled controls;
        # this prevents post-hoc replacement while keeping them out of claims
        # that require an independently evidenced interaction edge.
        no_independent_edge = not evidence_types or g_edge_count == 0
        direct_collision_resources = sorted(
            resource
            for resource in resources
            if sum(resource in demand.repo_resources for demand in demands) > 1
            and interaction.collision(resource) > 0
        )
        control_policy = interaction_spec["weight_policy"].get(
            "zero_independent_edge_policy", "reject"
        )
        if no_independent_edge and control_policy != "retain_as_declared_control":
            raise ConfirmatoryDataError(
                f"episode {episode_id} has no independently evidenced G edge"
            )
        if no_independent_edge and direct_collision_resources:
            interaction_control_class = "collision_only_no_independent_g_evidence"
            collision_only_control_count += 1
        elif no_independent_edge:
            interaction_control_class = "zero_interaction_control"
            zero_interaction_control_count += 1
        else:
            interaction_control_class = "interaction_evidenced"
        declared_control_count += int(no_independent_edge)

        generation = CandidateGeneration(
            generator=GENERATOR_NAME,
            generator_version=GENERATOR_VERSION,
            topology=ReplicaTopology(
                workspace_replicas=workspace_replicas,
                validation_workers=worker_count,
            ),
        )
        manifest = build_manifest(
            episode_id=episode_id,
            repository=repository,
            revision=episode_revision,
            demands=demands,
            generation=generation,
            interaction=interaction,
            interaction_provenance=(
                f"{CONFIRMATORY_INTERACTION_SCHEMA}:sha256="
                f"{interaction_checksum}"
            ),
            seed=seed,
            activation_order=order,
            parameters_file_checksum=parameters.file_checksum,
            notes={
                "evidence_class": evidence_class,
                "code_revision": revision,
                "protocol_sha256": inputs["protocol"]["sha256"],
                "tasks_sha256": inputs["tasks"]["sha256"],
                "h_edges_sha256": inputs["h_edges"]["sha256"],
                "interaction_sha256": interaction_checksum,
                "interaction_weight_policy": interaction_spec["weight_policy"],
                "interaction_evidence_types": list(evidence_types),
                "interaction_edges_in_episode": g_edge_count,
                "interaction_control_class": interaction_control_class,
                "direct_collision_resources": direct_collision_resources,
                "overlap": overlap,
                "source_refs": list(source_refs),
                "activation_order_policy": "explicit-or-python-random-v1",
                "validation_worker_multiplier": float(multiplier),
            },
        )
        manifest.require_parameters_binding(parameters.file_checksum)
        compiled.append(
            (
                manifest,
                {
                    "episode_id": episode_id,
                    "repository_id": repository,
                    "revision": episode_revision,
                    "N": n,
                    "delta": overlap["delta"],
                    "rho": overlap["rho"],
                    "workspace_replicas": workspace_replicas,
                    "validation_worker_multiplier": float(multiplier),
                    "validation_workers": worker_count,
                    "seed": seed,
                    "interaction_evidence_types": list(evidence_types),
                    "interaction_edges_in_episode": g_edge_count,
                    "interaction_control_class": interaction_control_class,
                    "direct_collision_resource_count": len(direct_collision_resources),
                },
            )
        )

    output_root.mkdir(parents=True, exist_ok=True)
    manifests_dir = output_root / "manifests"
    manifests_dir.mkdir()
    manifest_suffix = ".json.gz" if compress_manifests else ".json"
    index_rows: list[dict[str, Any]] = []
    for manifest, metadata in sorted(
        compiled, key=lambda item: item[0].episode_id
    ):
        path = manifest.to_path(
            manifests_dir / f"{manifest.episode_id}{manifest_suffix}"
        )
        relative = path.relative_to(output_root).as_posix()
        index_rows.append(
            {
                **metadata,
                "manifest_path": relative,
                "manifest_checksum": manifest.checksum(),
                "parameters_file_checksum": parameters.file_checksum,
                "evidence_class": manifest.evidence_class,
            }
        )

    index_path = output_root / "manifest_index.jsonl"
    _write_text_atomic(
        index_path,
        "".join(
            json.dumps(row, sort_keys=True) + "\n" for row in index_rows
        ),
    )
    shard_dir = output_root / "shards"
    shard_dir.mkdir()
    shard_rows = _shard_rows(index_rows, shards)
    shard_files = []
    for index, rows in enumerate(shard_rows, 1):
        shard_path = shard_dir / f"shard-{index:02d}.txt"
        _write_text_atomic(
            shard_path,
            "".join(
                f"{os.path.relpath(output_root / row['manifest_path'], shard_dir).replace(os.sep, '/')}\n"
                for row in rows
            ),
        )
        shard_files.append(shard_path)

    report = {
        "schema": report_schema,
        "status": "PASS",
        "created_at": utc_now(),
        "evidence_class": evidence_class,
        "required_partition": required_partition,
        "interaction_status": required_interaction_status,
        "code_revision": revision,
        "inputs": inputs,
        "parameter_identity": parameters.to_json(),
        "interaction_weight_policy": interaction_spec["weight_policy"],
        "interaction_source_artifacts": interaction_spec["source_artifacts"],
        "gates": {
            "strict_task_eligibility": "PASS",
            "full_repository_revision_identity": "PASS",
            "h_recomputed_and_cross_checked": "PASS",
            "continuous_delta_primary": "PASS",
            "n_conditioned_primary_grid": "PASS",
            "g_required_status_and_independent_of_h": "PASS",
            "g_source_checksums": "PASS",
            "future_leakage": "PASS",
            "capacity_from_parameters": "PASS",
            "demand_candidate_equivalence": "PASS",
            "parameter_binding": "PASS",
            f"{evidence_class}_evidence_class": "PASS",
            "disjoint_shards": "PASS",
        },
        "episodes": len(index_rows),
        "declared_no_independent_g_edge_controls": declared_control_count,
        "collision_only_no_independent_g_evidence": collision_only_control_count,
        "zero_interaction_controls": zero_interaction_control_count,
        "repositories": len(
            {row["repository_id"] for row in index_rows}
        ),
        "task_memberships": sum(int(row["N"]) for row in index_rows),
        "N_levels": sorted({int(row["N"]) for row in index_rows}),
        "delta_min": min(float(row["delta"]) for row in index_rows),
        "delta_max": max(float(row["delta"]) for row in index_rows),
        "shards": [
            {
                "path": path.relative_to(output_root).as_posix(),
                "manifests": len(rows),
                "task_memberships": sum(int(row["N"]) for row in rows),
            }
            for path, rows in zip(shard_files, shard_rows, strict=True)
        ],
    }
    report_path = output_root / report_filename
    write_json(report_path, report)

    lock_artifacts = [
        index_path,
        report_path,
        *shard_files,
        *sorted(manifests_dir.iterdir()),
    ]
    lock = {
        "schema": lock_schema,
        "evidence_class": evidence_class,
        "interaction_status": required_interaction_status,
        "code_revision": revision,
        "input_checksums": {
            name: value["sha256"] for name, value in inputs.items()
        },
        "interaction_source_checksums": {
            entry["path"]: entry["sha256"]
            for entry in interaction_spec["source_artifacts"]
        },
        "outputs": {
            path.relative_to(output_root).as_posix(): sha256_file(path)
            for path in lock_artifacts
        },
    }
    write_json(output_root / lock_filename, lock)
    return report


def compile_confirmatory(
    *,
    tasks_path: str | Path,
    episodes_path: str | Path,
    h_edges_path: str | Path,
    interaction_path: str | Path,
    parameters_path: str | Path,
    protocol_path: str | Path,
    code_revision: str,
    output_root: str | Path,
    shards: int = 4,
    allow_scaling_n64: bool = False,
) -> dict[str, Any]:
    """Validate frozen inputs and emit confirmatory manifests plus a freeze lock."""

    return _compile_manifests(
        tasks_path=tasks_path,
        episodes_path=episodes_path,
        h_edges_path=h_edges_path,
        interaction_path=interaction_path,
        parameters_path=parameters_path,
        protocol_path=protocol_path,
        code_revision=code_revision,
        output_root=output_root,
        shards=shards,
        allow_scaling_n64=allow_scaling_n64,
        evidence_class="confirmatory",
        required_interaction_status="FROZEN",
        required_partition=None,
        report_schema=FREEZE_REPORT_SCHEMA,
        report_filename="freeze_report.json",
        lock_schema="pact.confirmatory-data-lock/v1",
        lock_filename="freeze_lock.json",
        compress_manifests=False,
    )


def compile_pilot(
    *,
    tasks_path: str | Path,
    episodes_path: str | Path,
    h_edges_path: str | Path,
    interaction_path: str | Path,
    parameters_path: str | Path,
    protocol_path: str | Path,
    code_revision: str,
    output_root: str | Path,
    shards: int = 4,
    allow_scaling_n64: bool = False,
) -> dict[str, Any]:
    """Compile pilot-only manifests from candidate G without creating a freeze lock.

    Every episode must explicitly carry ``partition=pilot``.  This path accepts only
    an interaction specification with ``status=CANDIDATE`` and labels every manifest
    ``evidence_class=pilot`` so its traces cannot be mistaken for confirmatory data.
    """

    return _compile_manifests(
        tasks_path=tasks_path,
        episodes_path=episodes_path,
        h_edges_path=h_edges_path,
        interaction_path=interaction_path,
        parameters_path=parameters_path,
        protocol_path=protocol_path,
        code_revision=code_revision,
        output_root=output_root,
        shards=shards,
        allow_scaling_n64=allow_scaling_n64,
        evidence_class="pilot",
        required_interaction_status="CANDIDATE",
        required_partition="pilot",
        report_schema=PILOT_REPORT_SCHEMA,
        report_filename="pilot_compile_report.json",
        lock_schema=PILOT_LOCK_SCHEMA,
        lock_filename="pilot_lock.json",
        compress_manifests=True,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-edges", type=Path, required=True)
    parser.add_argument("--interaction", type=Path, required=True)
    parser.add_argument(
        "--parameters",
        type=Path,
        default=Path("artifact/configs/parameters.yaml"),
    )
    parser.add_argument(
        "--protocol", type=Path, default=Path("docs/DATA_FLOW_FINAL.md")
    )
    parser.add_argument("--code-revision", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--shards", type=int, default=4)
    parser.add_argument("--allow-scaling-n64", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = compile_confirmatory(
            tasks_path=args.tasks,
            episodes_path=args.episodes,
            h_edges_path=args.h_edges,
            interaction_path=args.interaction,
            parameters_path=args.parameters,
            protocol_path=args.protocol,
            code_revision=args.code_revision,
            output_root=args.output_root,
            shards=args.shards,
            allow_scaling_n64=args.allow_scaling_n64,
        )
    except (
        ValueError,
        TypeError,
        OSError,
        json.JSONDecodeError,
    ) as exc:
        print(f"CONFIRMATORY DATA GATE: FAIL: {exc}")
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0
