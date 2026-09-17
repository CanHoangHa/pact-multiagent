"""Read-only integrity validation for the frozen primary manifest set."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from pact_artifact.coordination.workload.manifest import EpisodeManifest
from .workload_revision.core import read_rows


@dataclass(frozen=True)
class ConfirmatoryValidationConfig:
    index_path: Path | None
    manifest_root: Path | None
    task_pool_path: Path | None
    h_nodes_path: Path | None
    h_edges_path: Path | None
    graph_edges_path: Path | None
    demands_path: Path | None
    candidates_path: Path | None
    parameters_path: Path | None
    temporal_report_path: Path | None
    execution_roots: tuple[Path, ...] = (
        Path("artifact/runs"),
        Path("artifact/results"),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rows(path: Path) -> list[dict[str, Any]]:
    return read_rows(path)


def _require_paths(config: ConfirmatoryValidationConfig) -> None:
    for name, path in config.__dict__.items():
        if name == "execution_roots":
            continue
        if path is None:
            raise ValueError(f"{name} is required for confirmatory validation")
        if not path.exists():
            raise FileNotFoundError(path)


def _record(failures: list[dict[str, str]], check: str, message: str) -> None:
    failures.append({"check": check, "message": message})


def _embedded_h_pairs(manifest: Mapping[str, Any]) -> set[tuple[str, str]]:
    pairs = set()
    for pair in manifest.get("notes", {}).get("h_edges", []):
        if len(pair) != 2:
            continue
        pairs.add(tuple(sorted((str(pair[0]), str(pair[1])))))
    return pairs


def validate_confirmatory_manifests(
    config: ConfirmatoryValidationConfig,
) -> dict[str, Any]:
    """Validate all inputs without importing or invoking an allocation method."""

    _require_paths(config)
    assert config.index_path and config.manifest_root
    assert config.task_pool_path and config.h_nodes_path and config.h_edges_path
    assert config.graph_edges_path and config.demands_path and config.candidates_path
    assert config.parameters_path and config.temporal_report_path

    failures: list[dict[str, str]] = []
    index_rows = _rows(config.index_path)
    ids = [str(row["manifest_id"]) for row in index_rows]
    if len(index_rows) != 1029:
        _record(failures, "manifest_count", f"expected 1029, found {len(index_rows)}")
    if len(ids) != len(set(ids)):
        _record(failures, "manifest_ids", "manifest IDs are not unique")
    shards = [str(row.get("shard", "")) for row in index_rows]
    if len(set(shards)) != 8 or any(not shard.startswith("shard-") for shard in shards):
        _record(failures, "shards", "index does not describe eight named shards")

    pool_rows = _rows(config.task_pool_path)
    pool = {str(row["task_id"]): (row["repository_id"], row["base_commit_full"]) for row in pool_rows}
    nodes = {str(row["instance_id"]): row for row in _rows(config.h_nodes_path)}
    h_pairs = {
        (row["repository_id"], tuple(sorted((str(row["task_i"]), str(row["task_j"]))))): row
        for row in _rows(config.h_edges_path)
    }
    g_rows = _rows(config.graph_edges_path)
    g_pairs = {
        (row["repository_id"], tuple(sorted((str(row["resource_a"]), str(row["resource_b"]))))): row
        for row in g_rows
    }
    demands = {str(row["task_id"]): row for row in _rows(config.demands_path)}
    candidates = {
        (str(row["episode_id"]), str(row["task_id"])): row
        for row in _rows(config.candidates_path)
        if row["capacity_level"] == "primary"
    }
    parameter_sha = _sha256(config.parameters_path)
    temporal = json.loads(config.temporal_report_path.read_text(encoding="utf-8"))
    if temporal.get("future_ancestry_events") != 0:
        _record(failures, "future_ancestry", "temporal report has future ancestry events")

    for row in index_rows:
        manifest_path = config.manifest_root.parent.parent.parent.parent / Path(row["path"])
        # The committed index stores repository-relative paths.  For callers using a
        # different root, also accept a path relative to the supplied manifest root.
        if not manifest_path.exists():
            manifest_path = config.manifest_root / Path(row["path"]).name
        try:
            raw = manifest_path.read_bytes()
            normalized_sha = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
            if normalized_sha != row["sha256"]:
                _record(failures, "manifest_checksum", f"checksum mismatch: {row['manifest_id']}")
            payload = json.loads(raw.decode("utf-8"))
            try:
                manifest = EpisodeManifest.from_json(payload)
            except Exception as error:
                _record(failures, "manifest_semantic_validation", f"{row['manifest_id']}: {error}")
                continue
            if manifest.checksum() != row["sha256"]:
                _record(failures, "manifest_serialization", f"canonical mismatch: {row['manifest_id']}")
            if manifest.evidence_class != "confirmatory" or payload.get("notes", {}).get("freeze_status") != "FROZEN":
                _record(failures, "evidence_class", f"not frozen confirmatory: {row['manifest_id']}")
            if manifest.parameters_file_checksum != parameter_sha:
                _record(failures, "parameters", f"parameter binding mismatch: {row['manifest_id']}")

            task_ids = {entry.demand.task_id for entry in manifest.tasks}
            for entry in manifest.tasks:
                task_id = entry.demand.task_id
                if task_id not in pool or task_id not in nodes or task_id not in demands:
                    _record(failures, "task_identity", f"missing task source: {task_id}")
                    continue
                node = nodes[task_id]
                if (manifest.repository, manifest.revision) != (node["repository_id"], node["base_commit_full"]):
                    _record(failures, "revision", f"revision mismatch: {task_id}")
                expected_files = tuple(sorted(str(value).replace("\\", "/") for value in node["target_files"]))
                if tuple(entry.demand.repo_resources) != expected_files:
                    _record(failures, "demand", f"D_i file mismatch: {task_id}")
                source_demand = demands[task_id]
                if tuple(entry.demand.repo_resources) != tuple(source_demand["repo_resources"]):
                    _record(failures, "demand", f"D_i artifact mismatch: {task_id}")
                if tuple(entry.demand.required_tests) != tuple(source_demand["required_tests"]):
                    _record(failures, "demand", f"D_i test mismatch: {task_id}")
                candidate = candidates.get((manifest.episode_id.split("__", 1)[0], task_id))
                if candidate is None:
                    _record(failures, "candidates", f"missing A_i row: {task_id}")
                else:
                    actual = [placement.to_json() for placement in entry.placements]
                    if actual != candidate["placements"]:
                        _record(failures, "candidates", f"A_i mismatch: {task_id}")
            if not _embedded_h_pairs(payload).issubset(
                {(repo, pair)[1] for (repo, pair) in h_pairs if repo == manifest.repository}
            ):
                _record(failures, "h_edges", f"embedded H edge is absent from source: {manifest.episode_id}")
            for edge in payload.get("interaction", {}).get("edges", []):
                pair = tuple(sorted((str(edge["left"]), str(edge["right"]))))
                if (manifest.repository, pair) not in g_pairs:
                    _record(failures, "g_edges", f"G edge is absent from source: {pair}")
            if manifest.candidate_generation.topology.workspace_replicas != 2:
                _record(failures, "topology", f"non-primary workspace topology: {manifest.episode_id}")
            if manifest.candidate_generation.topology.validation_workers != len(manifest.tasks):
                _record(failures, "topology", f"primary worker topology is not N: {manifest.episode_id}")
        except (UnicodeDecodeError, json.JSONDecodeError, OSError) as error:
            _record(failures, "json_deserialization", f"{row['manifest_id']}: {error}")
        except Exception as error:
            _record(failures, "manifest_gate", f"{row['manifest_id']}: {error}")

    protected = set(ids) | {str(row["sha256"]) for row in index_rows}
    execution_hits: list[str] = []
    for root in config.execution_roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.stat().st_size > 20_000_000:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if any(value in text for value in protected):
                execution_hits.append(str(path))
    if execution_hits:
        _record(failures, "execution_contamination", f"current confirmatory identity found in {execution_hits[:5]}")

    return {
        "schema": "pact.swesmith-confirmatory-manifest-validation/v1",
        "status": "PASS" if not failures else "FAIL",
        "manifests": len(index_rows),
        "shards": len(set(shards)),
        "failures": failures,
        "execution_identity_hits": execution_hits,
        "inputs": {
            "index_sha256": _sha256(config.index_path),
            "parameters_sha256": parameter_sha,
            "temporal_future_ancestry_events": temporal.get("future_ancestry_events"),
        },
    }


def write_validation_report(report: Mapping[str, Any], destination: str | Path) -> Path:
    """Write a new report; never writes to any validation input."""

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(report), sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path
