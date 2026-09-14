"""Resumable, resource-guarded batch orchestration for Git replay."""
from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

from .replay_runner import ReplayConfig, replay_repository, write_replay_result
from .resource_guard import GuardAction, ResourceGuard
from .provenance_pipeline import SourceLedger
from .runtime import canonical_remote_identity, git_remote_identity, repository_snapshot_identity, repository_uid
from .runtime import effective_config_hash, manifest_hash
from . import PIPELINE_VERSION, SCHEMA_VERSION
from .partition_engine import ExecutionMode, PartitionCheckpoint, PartitionScheduler, PartitionSpec, ToolingAdapter
from .supervisor import SupervisorConfig


MANIFEST_SCHEMA = "pact.mergebench-v2-git-replay-manifest/1"
BATCH_SCHEMA = "pact.mergebench-v2-git-replay-batch/3"
_SAFE_COMPONENT = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class BatchReplayConfig:
    output_root: Path
    max_merges: int = 100
    timeout_seconds: int = 300
    resume: bool = True
    allow_unfiltered_fallback: bool = False
    fetch_pr_refs: bool = False
    git_root: Path | None = None
    worktree_root: Path | None = None
    supervisor: SupervisorConfig | None = None
    reuse_source_batch_result: Path | None = None
    reuse_source_checkpoint: Path | None = None
    reuse_source_effective_config_hash: str | None = None
    reuse_source_semantic_config_hash: str | None = None

    def __post_init__(self) -> None:
        if self.max_merges <= 0 or self.timeout_seconds <= 0:
            raise ValueError("batch replay limits must be positive")


CHECKPOINT_SCHEMA = "pact.mergebench-v2-git-replay-checkpoint/1"
_VALID_ARTIFACT_STATUSES = frozenset({"REPLAY_COMPLETE", "REPLAY_PARTIAL", "NO_MERGES_FOUND"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_name(repository: str, index: int) -> str:
    return f"{index:04d}_{_SAFE_COMPONENT.sub('_', repository)}"


def _write_json(path: Path, value: Mapping) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(dict(value), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def load_replay_manifest(path: Path) -> dict:
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"unsupported replay manifest schema: {manifest.get('schema')!r}")
    repositories = manifest.get("repositories")
    if not isinstance(repositories, list) or not repositories:
        raise ValueError("replay manifest must contain a non-empty repositories list")
    seen = set()
    seen_paths: dict[str, str] = {}
    seen_remotes: dict[str, str] = {}
    normalized = []
    for item in repositories:
        if not isinstance(item, Mapping):
            raise ValueError("each replay manifest repository must be an object")
        repository = str(item.get("repository") or "").strip()
        language = str(item.get("language") or "").strip()
        repo_path = Path(str(item.get("repo_path") or "")).expanduser().resolve()
        if not repository or not language or not str(item.get("repo_path") or ""):
            raise ValueError("manifest repository requires repository, language and repo_path")
        if not (repo_path / ".git").exists() and not (repo_path / "git").exists():
            raise ValueError(f"manifest repository is not a Git checkout: {repo_path}")
        remote_identity = git_remote_identity(repo_path, 30)
        identity = canonical_remote_identity(remote_identity or repository)
        declared_path = canonical_remote_identity(repository).split("/", 1)[1]
        if remote_identity and remote_identity.split("/", 1)[1] != declared_path:
            raise ValueError(
                f"manifest repository/remote identity mismatch: {repository!r} vs {remote_identity!r}"
            )
        uid = repository_uid(repository, remote_identity)
        if identity in seen:
            raise ValueError(f"duplicate canonical repository identity in replay manifest: {identity}")
        path_key = str(repo_path.resolve())
        if path_key in seen_paths:
            raise ValueError(f"duplicate resolved repository path in replay manifest: {path_key}")
        if remote_identity and remote_identity in seen_remotes:
            raise ValueError(f"duplicate canonical Git remote in replay manifest: {remote_identity}")
        seen.add(identity)
        seen_paths[path_key] = identity
        if remote_identity:
            seen_remotes[remote_identity] = identity
        try:
            snapshot_identity = repository_snapshot_identity(repo_path, 30)
        except ValueError as exc:
            raise ValueError(f"manifest repository Git snapshot validation failed: {repo_path}") from exc
        normalized.append(
            {
                "repository": repository,
                "canonical_repository": identity,
                "repository_uid": uid,
                "remote_identity": remote_identity,
                "language": language,
                "repo_path": str(repo_path),
                "snapshot_identity": snapshot_identity,
                "max_merges": int(item.get("max_merges", 0) or 0),
            }
        )
    return {"schema": manifest["schema"], "batch_id": str(manifest.get("batch_id") or "unnamed"), "repositories": normalized}


def _load_existing(path: Path, repository: str) -> dict | None:
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("repository") != repository:
        raise ValueError(f"existing replay result repository mismatch: {path}")
    return value


def _file_identity(path: Path | None) -> str | None:
    if path is None:
        return None
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_identity(manifest: Mapping, config: BatchReplayConfig, source_parquet: Path | None, profile: SupervisorConfig) -> dict:
    effective = {
        "max_merges": config.max_merges,
        "timeout_seconds": config.timeout_seconds,
        "allow_unfiltered_fallback": config.allow_unfiltered_fallback,
        "fetch_pr_refs": config.fetch_pr_refs,
        "source_identity": _file_identity(source_parquet),
        "git_root_enabled": config.git_root is not None,
        "worktree_root_enabled": config.worktree_root is not None,
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "supervisor": profile.as_dict(),
    }
    semantic = semantic_config(effective)
    return {
        "manifest_hash": manifest_hash(manifest),
        "effective_config_hash": effective_config_hash(effective),
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "repository_snapshots": {
            item["repository_uid"]: item["snapshot_identity"] for item in manifest["repositories"]
        },
        "effective_config": effective,
        "semantic_config": semantic,
        "semantic_config_hash": effective_config_hash(semantic),
    }


def semantic_config(effective: Mapping) -> dict:
    """Return only fields that can change replay/provenance semantics."""
    return {
        "max_merges": effective["max_merges"],
        "timeout_seconds": effective["timeout_seconds"],
        "allow_unfiltered_fallback": effective["allow_unfiltered_fallback"],
        "fetch_pr_refs": effective["fetch_pr_refs"],
        "source_identity": effective["source_identity"],
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
    }


def _checkpoint_path(output_root: Path) -> Path:
    return output_root / "batch_checkpoint.json"


def _save_checkpoint(path: Path, run_identity: Mapping, checkpoint: PartitionCheckpoint, entries: Mapping[int, dict], status: str) -> dict:
    value = {
        "schema": CHECKPOINT_SCHEMA,
        "manifest_hash": run_identity["manifest_hash"],
        "effective_config_hash": run_identity["effective_config_hash"],
        "semantic_config_hash": run_identity["semantic_config_hash"],
        "pipeline_version": run_identity["pipeline_version"],
        "schema_version": run_identity["schema_version"],
        "repository_snapshots": run_identity["repository_snapshots"],
        "next_repository_index": checkpoint.next_repository_index,
        "completed_repository_indices": sorted(checkpoint.completed_repository_indices),
        "completed_artifacts": {
            str(index): {
                "repository_uid": entry.get("repository_uid"),
                "result_path": entry.get("result_path"),
                "status": entry.get("status"),
            }
            for index, entry in sorted(entries.items())
            if entry.get("artifact_valid")
        },
        "state": checkpoint.state.value,
        "pause_reason": checkpoint.pause_reason,
        "pause_rss_bytes": checkpoint.pause_rss_bytes,
        "pause_disk_free_bytes": checkpoint.pause_disk_free_bytes,
        "status": status,
    }
    _write_json(path, value)
    return value


def _load_checkpoint(path: Path, run_identity: Mapping) -> dict | None:
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != CHECKPOINT_SCHEMA:
        raise ValueError(f"unsupported batch checkpoint schema: {value.get('schema')!r}")
    for key in ("manifest_hash", "effective_config_hash", "semantic_config_hash", "pipeline_version", "schema_version", "repository_snapshots"):
        if value.get(key) != run_identity[key]:
            raise ValueError(f"batch checkpoint identity mismatch: {key}")
    return value


def _artifact_compatible(value: Mapping, item: Mapping, run_identity: Mapping) -> bool:
    return (
        value.get("repository_uid") == item["repository_uid"]
        and value.get("status") in _VALID_ARTIFACT_STATUSES
        and value.get("run_identity", {}).get("manifest_hash") == run_identity["manifest_hash"]
        and value.get("run_identity", {}).get("semantic_config_hash") == run_identity["semantic_config_hash"]
        and value.get("run_identity", {}).get("pipeline_version") == run_identity["pipeline_version"]
        and value.get("run_identity", {}).get("schema_version") == run_identity["schema_version"]
        and value.get("runtime_metadata", {}).get("snapshot_identity") == item["snapshot_identity"]
    )


def _source_artifact_path(raw_path: str) -> Path:
    candidate = Path(raw_path)
    if candidate.exists():
        return candidate
    candidate = Path(__file__).resolve().parents[3] / raw_path
    if candidate.exists():
        return candidate
    raise ValueError(f"reuse source artifact is missing: {raw_path}")


def _seed_reusable_artifacts(
    config: BatchReplayConfig,
    manifest: Mapping,
    run_identity: Mapping,
    repository_output: Path,
) -> dict[int, dict]:
    """Import validated cumulative-target artifacts without replaying Git."""
    if config.reuse_source_batch_result is None:
        return {}
    source_result_path = Path(config.reuse_source_batch_result)
    source = json.loads(source_result_path.read_text(encoding="utf-8"))
    source_identity = source.get("run_identity") or {}
    if source_identity.get("effective_config_hash") != config.reuse_source_effective_config_hash:
        raise ValueError("reuse source effective_config_hash mismatch")
    if config.reuse_source_semantic_config_hash != run_identity["semantic_config_hash"]:
        raise ValueError("reuse source semantic_config_hash mismatch")
    if config.reuse_source_checkpoint is not None:
        source_checkpoint = json.loads(Path(config.reuse_source_checkpoint).read_text(encoding="utf-8"))
        for key in ("manifest_hash", "effective_config_hash", "pipeline_version", "schema_version"):
            if source_checkpoint.get(key) != source_identity.get(key):
                raise ValueError(f"reuse source checkpoint/result mismatch: {key}")
        if source_checkpoint.get("state") == "PAUSED":
            raise ValueError("cannot reuse artifacts from a paused source checkpoint")
    by_uid = {item["repository_uid"]: item for item in manifest["repositories"]}
    seeded: dict[int, dict] = {}
    for source_entry in source.get("repositories", []):
        uid = source_entry.get("repository_uid")
        item = by_uid.get(uid)
        if item is None or source_entry.get("status") not in _VALID_ARTIFACT_STATUSES:
            continue
        source_path = _source_artifact_path(source_entry["result_path"])
        value = json.loads(source_path.read_text(encoding="utf-8"))
        if value.get("repository_uid") != uid or value.get("status") not in _VALID_ARTIFACT_STATUSES:
            raise ValueError(f"invalid reuse artifact: {source_path}")
        if value.get("runtime_metadata", {}).get("snapshot_identity") != item["snapshot_identity"]:
            raise ValueError(f"reuse snapshot mismatch for {uid}")
        if value.get("run_identity", {}).get("effective_config_hash") != source_identity.get("effective_config_hash"):
            raise ValueError(f"reuse artifact identity mismatch for {uid}")
        index = next(index for index, candidate in enumerate(manifest["repositories"]) if candidate["repository_uid"] == uid)
        destination = repository_output / f"{_safe_name(item['repository'], index)}.json"
        if destination.exists():
            backup = repository_output.parent / "redundant_target200_replays"
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup / destination.name)
        value["run_identity"] = {
            key: run_identity[key]
            for key in ("manifest_hash", "effective_config_hash", "semantic_config_hash", "pipeline_version", "schema_version")
        }
        value.setdefault("runtime_metadata", {})["snapshot_identity"] = item["snapshot_identity"]
        value["reuse_metadata"] = {
            "reused": True,
            "source_batch_result": str(source_result_path),
            "source_effective_config_hash": source_identity.get("effective_config_hash"),
            "source_manifest_hash": source_identity.get("manifest_hash"),
        }
        write_replay_result(destination, value)
        seeded[index] = {
            "index": index,
            "repository": item["repository"],
            "repository_uid": uid,
            "language": item["language"],
            "repo_path": item["repo_path"],
            "status": value["status"],
            "result_path": str(destination),
            "artifact_valid": True,
            "resumed": True,
            "reused": True,
        }
    return seeded


def _migrate_existing_artifacts(repository_output: Path, manifest: Mapping, run_identity: Mapping) -> dict[int, dict]:
    """Upgrade artifacts from the immediately preceding target200 execution."""
    by_uid = {item["repository_uid"]: (index, item) for index, item in enumerate(manifest["repositories"])}
    migrated: dict[int, dict] = {}
    for path in repository_output.glob("*.json"):
        value = json.loads(path.read_text(encoding="utf-8"))
        uid = value.get("repository_uid")
        if uid not in by_uid or value.get("status") not in _VALID_ARTIFACT_STATUSES:
            continue
        old_identity = value.get("run_identity", {})
        if old_identity.get("effective_config_hash") != run_identity["effective_config_hash"]:
            continue
        index, item = by_uid[uid]
        if value.get("runtime_metadata", {}).get("snapshot_identity") != item["snapshot_identity"]:
            raise ValueError(f"existing target200 artifact snapshot mismatch for {uid}")
        value["run_identity"] = {
            key: run_identity[key]
            for key in ("manifest_hash", "effective_config_hash", "semantic_config_hash", "pipeline_version", "schema_version")
        }
        write_replay_result(path, value)
        migrated[index] = {
            "index": index, "repository": item["repository"], "repository_uid": uid,
            "language": item["language"], "repo_path": item["repo_path"],
            "status": value["status"], "result_path": str(path),
            "artifact_valid": True, "resumed": True,
        }
    return migrated


def _summary_counts(entries: Iterable[dict]) -> dict:
    counts = {"total": 0, "completed": 0, "replay_complete": 0, "no_merges_found": 0, "partial": 0, "errors": 0, "resumed": 0}
    for entry in entries:
        counts["total"] += 1
        if entry.get("resumed"):
            counts["resumed"] += 1
        status = entry.get("status")
        if status in {"REPLAY_COMPLETE", "NO_MERGES_FOUND", "REPLAY_PARTIAL"}:
            counts["completed"] += 1
        if status == "REPLAY_COMPLETE":
            counts["replay_complete"] += 1
        elif status == "NO_MERGES_FOUND":
            counts["no_merges_found"] += 1
        elif status == "REPLAY_PARTIAL":
            counts["partial"] += 1
        elif status == "BATCH_ERROR":
            counts["errors"] += 1
    return counts


def _aggregate_slot_telemetry(entries: Iterable[dict]) -> dict:
    aggregate: dict[str, dict[str, float | int]] = {}
    for entry in entries:
        for name, values in entry.get("slot_telemetry", {}).items():
            current = aggregate.setdefault(name, {"wait_seconds": 0.0, "hold_seconds": 0.0, "acquisition_count": 0})
            current["wait_seconds"] += float(values.get("wait_seconds", 0.0))
            current["hold_seconds"] += float(values.get("hold_seconds", 0.0))
            current["acquisition_count"] += int(values.get("acquisition_count", 0))
    return aggregate


def run_replay_batch(
    manifest_path: Path,
    config: BatchReplayConfig,
    *,
    source_parquet: Path | None = None,
    resource_guard: ResourceGuard | None = None,
) -> dict:
    manifest = load_replay_manifest(manifest_path)
    config.output_root.mkdir(parents=True, exist_ok=True)
    repository_output = config.output_root / "repositories"
    repository_output.mkdir(parents=True, exist_ok=True)
    profile = config.supervisor or SupervisorConfig.provenance_pass(config.output_root)
    guard = resource_guard or ResourceGuard(profile, path=config.output_root)
    official_rows = None
    if source_parquet is not None:
        official_rows = list(SourceLedger.from_parquet(source_parquet).source_rows.values())

    run_identity = _run_identity(manifest, config, source_parquet, profile)
    checkpoint_file = _checkpoint_path(config.output_root)
    entries_by_index: dict[int, dict] = {}
    if config.resume and config.reuse_source_batch_result is not None:
        entries_by_index.update(_migrate_existing_artifacts(repository_output, manifest, run_identity))
        entries_by_index.update(_seed_reusable_artifacts(config, manifest, run_identity, repository_output))
    try:
        previous = _load_checkpoint(checkpoint_file, run_identity) if config.resume else None
    except ValueError:
        if config.reuse_source_batch_result is None:
            raise
        previous = None
    checkpoint = PartitionCheckpoint("batch", official_target=len(manifest["repositories"]) + 1)
    if previous:
        checkpoint.next_repository_index = int(previous.get("next_repository_index", 0))
        checkpoint.completed_repository_indices.update(int(index) for index in previous.get("completed_repository_indices", []))
    checkpoint.completed_repository_indices.update(entries_by_index)
    checkpoint.processed_repository_uids.update(entry["repository_uid"] for entry in entries_by_index.values())

    for index, item in enumerate(manifest["repositories"]):
        result_path = repository_output / f"{_safe_name(item['repository'], index)}.json"
        existing = _load_existing(result_path, item["repository"]) if config.resume and result_path.exists() else None
        if existing is not None and _artifact_compatible(existing, item, run_identity):
            checkpoint.completed_repository_indices.add(index)
            checkpoint.processed_repository_uids.add(item["repository_uid"])
            entries_by_index[index] = {
                "index": index,
                "repository": item["repository"],
                "repository_uid": item["repository_uid"],
                "language": item["language"],
                "repo_path": item["repo_path"],
                "status": existing.get("status"),
                "result_path": str(result_path),
                "artifact_valid": True,
                "resumed": True,
            }

    scheduler = PartitionScheduler(profile, ExecutionMode.FULL_ONE_PASS, resource_guard=guard)
    spec = PartitionSpec("batch", "mixed", 0, {}, str(manifest_path), {}, (), config.max_merges, 0, {}, ToolingAdapter("mixed", (), {}))

    def handler(job, _spec, _mode, slots, _cache):
        item = manifest["repositories"][job.index]
        repository = item["repository"]
        result_path = repository_output / f"{_safe_name(repository, job.index)}.json"
        resource_before = guard.check()
        started_monotonic = time.monotonic()
        started = _now()
        try:
            replay_config = ReplayConfig(
                worktree_root=config.worktree_root or (config.output_root / "worktrees"),
                git_root=config.git_root,
                max_merges=item["max_merges"] or config.max_merges,
                command_timeout_seconds=config.timeout_seconds,
                allow_unfiltered_fallback=config.allow_unfiltered_fallback,
                fetch_pr_refs=config.fetch_pr_refs,
                expected_snapshot_identity=item["snapshot_identity"],
                repository_uid=item["repository_uid"],
                run_id=manifest["batch_id"],
            )
            result = replay_repository(
                Path(item["repo_path"]),
                repository=repository,
                language=item["language"],
                config=replay_config,
                official_rows=official_rows,
                resource_slots=slots,
            )
            result["repository_uid"] = item["repository_uid"]
            result.setdefault("runtime_metadata", {})["snapshot_identity"] = item["snapshot_identity"]
            result["runtime_metadata"]["resource_telemetry"] = slots.telemetry()
            result["run_identity"] = {
                key: run_identity[key]
                for key in ("manifest_hash", "effective_config_hash", "semantic_config_hash", "pipeline_version", "schema_version")
            }
            write_replay_result(result_path, result)
            status = result["status"]
            return {
                "index": job.index,
                "repository_uid": item["repository_uid"],
                "repository": repository,
                "language": item["language"],
                "repo_path": item["repo_path"],
                "status": status,
                "result_path": str(result_path),
                "started_at": started,
                "finished_at": _now(),
                "resource_before": resource_before.snapshot.__dict__,
                "resource_after": guard.check().snapshot.__dict__,
                "artifact_valid": status in _VALID_ARTIFACT_STATUSES,
                "slot_telemetry": slots.telemetry(),
                "wall_seconds": time.monotonic() - started_monotonic,
                "resumed": False,
            }
        except Exception as exc:  # noqa: BLE001 - per-repository audit boundary
            error = {
                "schema": BATCH_SCHEMA,
                "repository": repository,
                "repository_uid": item["repository_uid"],
                "language": item["language"],
                "status": "BATCH_ERROR",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "run_identity": {
                    key: run_identity[key]
                    for key in ("manifest_hash", "effective_config_hash", "semantic_config_hash", "pipeline_version", "schema_version")
                },
                "runtime_metadata": {"snapshot_identity": item["snapshot_identity"]},
            }
            write_replay_result(result_path, error)
            return {
                "index": job.index,
                "repository_uid": item["repository_uid"],
                "repository": repository,
                "language": item["language"],
                "repo_path": item["repo_path"],
                "status": "BATCH_ERROR",
                "result_path": str(result_path),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "started_at": started,
                "finished_at": _now(),
                "resource_before": resource_before.snapshot.__dict__,
                "artifact_valid": False,
                "slot_telemetry": slots.telemetry(),
                "wall_seconds": time.monotonic() - started_monotonic,
                "resumed": False,
            }

    def on_result(result, state):
        entries_by_index[int(result["index"])] = dict(result)
        current_status = "BATCH_RUNNING"
        _save_checkpoint(checkpoint_file, run_identity, state, entries_by_index, current_status)
        _write_batch_summary(
            config.output_root,
            manifest,
            list(entries_by_index.values()),
            current_status,
            run_identity=run_identity,
            slot_telemetry=scheduler.slots.telemetry(),
        )

    scheduler.run_partition(
        spec,
        [item["repository"] for item in manifest["repositories"]],
        checkpoint,
        handler,
        on_result=on_result,
    )
    paused = checkpoint.state.value == "PAUSED"
    if paused:
        status = "BATCH_PAUSED_RESOURCE_GUARD"
    elif len(checkpoint.completed_repository_indices) == len(manifest["repositories"]):
        status = "BATCH_COMPLETE"
    elif any(entry.get("status") == "BATCH_ERROR" for entry in entries_by_index.values()):
        status = "BATCH_PARTIAL"
    else:
        status = "BATCH_PARTIAL"
    _save_checkpoint(checkpoint_file, run_identity, checkpoint, entries_by_index, status)
    return _write_batch_summary(
        config.output_root,
        manifest,
        list(entries_by_index.values()),
        status,
        run_identity=run_identity,
        slot_telemetry=scheduler.slots.telemetry(),
    )


def _write_batch_summary(
    output_root: Path,
    manifest: Mapping,
    entries: list[dict],
    status: str,
    *,
    run_identity: Mapping | None = None,
    slot_telemetry: Mapping | None = None,
) -> dict:
    ordered = sorted(entries, key=lambda entry: int(entry.get("index", 0)))
    summary = {
        "schema": BATCH_SCHEMA,
        "batch_id": manifest["batch_id"],
        "status": status,
        "updated_at": _now(),
        "repositories": ordered,
        "counts": _summary_counts(ordered),
        "slot_telemetry": dict(slot_telemetry) if slot_telemetry is not None else _aggregate_slot_telemetry(ordered),
    }
    if run_identity is not None:
        summary["run_identity"] = {
            key: run_identity[key]
            for key in ("manifest_hash", "effective_config_hash", "semantic_config_hash", "pipeline_version", "schema_version", "repository_snapshots")
        }
        summary["checkpoint_path"] = str(_checkpoint_path(output_root))
    _write_json(output_root / "batch_result.json", summary)
    return summary
