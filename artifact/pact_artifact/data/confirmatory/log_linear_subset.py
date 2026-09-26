"""Deterministically select the pre-outcome log-linear sensitivity manifests."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

SELECTION_NAMESPACE = "pact/confirmatory/v6/log-linear-sensitivity-r1"
SELECTION_MANIFEST_SCHEMA = "pact.log-linear-selection-manifest/v1"
SELECTION_REPORT_SCHEMA = "pact.log-linear-selection-report/v1"
SELECTION_LOCK_SCHEMA = "pact.log-linear-selection-lock/v1"
SHARDS = ("01", "02", "03", "04")
REQUIRED_FIELDS = frozenset(
    {
        "episode_id",
        "manifest_checksum",
        "manifest_path",
        "repository_id",
        "N",
        "interaction_control_class",
    }
)
PROHIBITED_FIELDS = frozenset(
    {
        "method",
        "method_id",
        "modeled_social_cost",
        "runtime_seconds",
        "elapsed_seconds",
        "solver_status",
        "status",
        "outcome",
        "trace_size",
        "completed",
    }
)


class LogLinearSelectionError(ValueError):
    """The frozen inputs cannot produce the preregistered sensitivity subset."""


def canonical_json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: str | Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _is_sha256(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return value == value.lower()


def _normalize_index_row(raw: Mapping[str, Any], *, line_number: int) -> dict[str, Any]:
    missing = REQUIRED_FIELDS.difference(raw)
    if missing:
        raise LogLinearSelectionError(
            f"manifest index line {line_number} lacks {sorted(missing)}"
        )
    forbidden = PROHIBITED_FIELDS.intersection(raw)
    if forbidden:
        raise LogLinearSelectionError(
            "selection input contains outcome/runtime fields: "
            f"{sorted(forbidden)}"
        )
    episode_id = str(raw["episode_id"])
    checksum = str(raw["manifest_checksum"])
    manifest_path = str(raw["manifest_path"]).replace("\\", "/").lstrip("./")
    repository_id = str(raw["repository_id"])
    interaction_class = str(raw["interaction_control_class"])
    task_count = raw["N"]
    if isinstance(task_count, bool) or not isinstance(task_count, int) or task_count <= 0:
        raise LogLinearSelectionError(f"manifest index line {line_number} has invalid N")
    if (
        not episode_id
        or not manifest_path
        or not repository_id
        or not interaction_class
        or not _is_sha256(checksum)
    ):
        raise LogLinearSelectionError(
            f"manifest index line {line_number} has invalid selection identity"
        )
    return {
        "episode_id": episode_id,
        "manifest_checksum": checksum,
        "manifest_path": manifest_path,
        "repository_id": repository_id,
        "N": task_count,
        "interaction_control_class": interaction_class,
    }


def load_manifest_index(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        source.read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            raise LogLinearSelectionError(
                f"manifest index line {line_number} is malformed"
            ) from error
        if not isinstance(raw, dict):
            raise LogLinearSelectionError(
                f"manifest index line {line_number} is not an object"
            )
        rows.append(_normalize_index_row(raw, line_number=line_number))
    if not rows:
        raise LogLinearSelectionError("manifest index is empty")
    episodes = [row["episode_id"] for row in rows]
    paths = [row["manifest_path"] for row in rows]
    if len(episodes) != len(set(episodes)) or len(paths) != len(set(paths)):
        raise LogLinearSelectionError("manifest index identities are not unique")
    return rows


def _stratum_key(row: Mapping[str, Any]) -> tuple[str, int, str]:
    return (
        str(row["repository_id"]),
        int(row["N"]),
        str(row["interaction_control_class"]),
    )


def _key_bytes(key: tuple[str, int, str]) -> bytes:
    return json.dumps(key, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def allocate_stratum_quotas(
    counts: Mapping[tuple[str, int, str], int], target: int
) -> dict[tuple[str, int, str], int]:
    """Allocate an exact target with one-per-stratum plus largest remainder."""

    if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
        raise LogLinearSelectionError("selection target must be a positive integer")
    normalized = {key: int(value) for key, value in counts.items() if int(value) > 0}
    if not normalized:
        raise LogLinearSelectionError("cannot allocate an empty shard")
    total = sum(normalized.values())
    if target > total:
        raise LogLinearSelectionError("selection target exceeds shard population")
    if target < len(normalized):
        raise LogLinearSelectionError(
            "selection target cannot retain every non-empty stratum"
        )

    quotas = {key: 1 for key in normalized}
    remaining = target - len(normalized)
    capacities = {key: value - 1 for key, value in normalized.items()}
    total_capacity = sum(capacities.values())
    if remaining == 0:
        return quotas
    if total_capacity <= 0:
        raise LogLinearSelectionError("selection target cannot be allocated")

    remainders: list[tuple[int, bytes, tuple[str, int, str]]] = []
    for key in sorted(normalized, key=_key_bytes):
        numerator = remaining * capacities[key]
        addition, remainder = divmod(numerator, total_capacity)
        quotas[key] += addition
        remainders.append((remainder, _key_bytes(key), key))

    leftover = target - sum(quotas.values())
    for _, _, key in sorted(remainders, key=lambda item: (-item[0], item[1])):
        if leftover == 0:
            break
        if quotas[key] < normalized[key]:
            quotas[key] += 1
            leftover -= 1
    if leftover or sum(quotas.values()) != target:
        raise LogLinearSelectionError("largest-remainder allocation did not close")
    if any(quotas[key] > normalized[key] for key in quotas):
        raise LogLinearSelectionError("stratum quota exceeds its population")
    return quotas


def _selection_rank(row: Mapping[str, Any], namespace: str) -> tuple[str, str]:
    payload = (
        namespace.encode("utf-8")
        + b"\0"
        + str(row["episode_id"]).encode("utf-8")
        + b"\0"
        + str(row["manifest_checksum"]).encode("ascii")
    )
    return hashlib.sha256(payload).hexdigest(), str(row["episode_id"])


def select_shard_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    target: int,
    namespace: str = SELECTION_NAMESPACE,
) -> tuple[list[dict[str, Any]], dict[tuple[str, int, str], int]]:
    """Pure deterministic selection independent of input ordering."""

    if not namespace:
        raise LogLinearSelectionError("selection namespace must be non-empty")
    groups: dict[tuple[str, int, str], list[dict[str, Any]]] = defaultdict(list)
    seen: set[str] = set()
    for raw in rows:
        row = dict(raw)
        episode_id = str(row.get("episode_id", ""))
        if not episode_id or episode_id in seen:
            raise LogLinearSelectionError("shard contains duplicate/empty episode identity")
        seen.add(episode_id)
        groups[_stratum_key(row)].append(row)
    quotas = allocate_stratum_quotas(
        {key: len(values) for key, values in groups.items()}, target
    )
    selected: list[dict[str, Any]] = []
    for key in sorted(groups, key=_key_bytes):
        ranked = sorted(groups[key], key=lambda row: _selection_rank(row, namespace))
        selected.extend(ranked[: quotas[key]])
    selected.sort(
        key=lambda row: (
            str(row["repository_id"]),
            int(row["N"]),
            str(row["interaction_control_class"]),
            str(row["episode_id"]),
        )
    )
    if len(selected) != target:
        raise LogLinearSelectionError("selected shard count differs from target")
    return selected, quotas


def _resolve_runlist_rows(
    rows: Sequence[Mapping[str, Any]], entries: Sequence[str]
) -> list[dict[str, Any]]:
    by_suffix = {str(row["manifest_path"]): dict(row) for row in rows}
    resolved: list[dict[str, Any]] = []
    seen_entries: set[str] = set()
    for raw_entry in entries:
        entry = raw_entry.strip().replace("\\", "/")
        if not entry:
            continue
        if entry in seen_entries:
            raise LogLinearSelectionError("source runlist contains a duplicate path")
        seen_entries.add(entry)
        matches = [
            row
            for suffix, row in by_suffix.items()
            if entry == suffix or entry.endswith("/" + suffix)
        ]
        if len(matches) != 1:
            raise LogLinearSelectionError(
                f"source runlist entry does not resolve uniquely: {entry}"
            )
        row = dict(matches[0])
        row["source_runlist_entry"] = entry
        resolved.append(row)
    if not resolved:
        raise LogLinearSelectionError("source runlist is empty")
    return resolved


def select_all_shards(
    index_rows: Sequence[Mapping[str, Any]],
    runlist_entries: Mapping[str, Sequence[str]],
    *,
    per_shard: int = 243,
    expected_source_per_shard: int = 972,
    namespace: str = SELECTION_NAMESPACE,
) -> dict[str, list[dict[str, Any]]]:
    if set(runlist_entries) != set(SHARDS):
        raise LogLinearSelectionError("exactly source shards 01 through 04 are required")
    selected: dict[str, list[dict[str, Any]]] = {}
    source_episodes: set[str] = set()
    for shard in SHARDS:
        resolved = _resolve_runlist_rows(index_rows, runlist_entries[shard])
        if len(resolved) != expected_source_per_shard:
            raise LogLinearSelectionError(
                f"source shard-{shard} has {len(resolved)} manifests; "
                f"expected {expected_source_per_shard}"
            )
        episodes = {str(row["episode_id"]) for row in resolved}
        overlap = source_episodes.intersection(episodes)
        if overlap:
            raise LogLinearSelectionError(
                f"source shards overlap at {min(overlap)}"
            )
        source_episodes.update(episodes)
        shard_selected, _ = select_shard_rows(
            resolved, target=per_shard, namespace=namespace
        )
        for row in shard_selected:
            row["source_shard"] = f"shard-{shard}"
        selected[shard] = shard_selected
    index_episodes = {str(row["episode_id"]) for row in index_rows}
    if source_episodes != index_episodes:
        missing = sorted(index_episodes.difference(source_episodes))
        foreign = sorted(source_episodes.difference(index_episodes))
        detail = missing[0] if missing else foreign[0]
        raise LogLinearSelectionError(
            f"source runlists are not exhaustive over the frozen index: {detail}"
        )
    return selected


def selection_identity(
    selected: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    namespace: str = SELECTION_NAMESPACE,
) -> str:
    payload = {
        "namespace": namespace,
        "shards": {
            shard: [
                {
                    "episode_id": row["episode_id"],
                    "manifest_checksum": row["manifest_checksum"],
                }
                for row in selected[shard]
            ]
            for shard in SHARDS
        },
    }
    return sha256_bytes(canonical_json_bytes(payload))


def coverage_counts(
    rows: Iterable[Mapping[str, Any]],
) -> dict[str, dict[str, int]]:
    repositories: dict[str, int] = defaultdict(int)
    task_counts: dict[str, int] = defaultdict(int)
    interaction_classes: dict[str, int] = defaultdict(int)
    for row in rows:
        repositories[str(row["repository_id"])] += 1
        task_counts[str(int(row["N"]))] += 1
        interaction_classes[str(row["interaction_control_class"])] += 1
    return {
        "repositories": dict(sorted(repositories.items())),
        "N": dict(sorted(task_counts.items(), key=lambda item: int(item[0]))),
        "interaction_control_class": dict(sorted(interaction_classes.items())),
    }


def verify_selection_package(root: str | Path) -> dict[str, Any]:
    package = Path(root)
    lock_path = package / "selection_lock.json"
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise LogLinearSelectionError("cannot read selection lock") from error
    if (
        not isinstance(lock, dict)
        or lock.get("schema") != SELECTION_LOCK_SCHEMA
        or lock.get("status") != "LOCKED_PRE_OUTCOME"
    ):
        raise LogLinearSelectionError("selection lock schema/status is invalid")
    files = lock.get("files")
    if not isinstance(files, list) or not files:
        raise LogLinearSelectionError("selection lock has no file inventory")
    for item in files:
        if not isinstance(item, dict):
            raise LogLinearSelectionError("selection lock file entry is invalid")
        relative = str(item.get("path", ""))
        expected = str(item.get("sha256", ""))
        path = package / relative
        if not relative or not path.is_file() or sha256_file(path) != expected:
            raise LogLinearSelectionError(f"selection package mismatch: {relative}")
    return lock


__all__ = [
    "SELECTION_LOCK_SCHEMA",
    "SELECTION_MANIFEST_SCHEMA",
    "SELECTION_NAMESPACE",
    "SELECTION_REPORT_SCHEMA",
    "SHARDS",
    "LogLinearSelectionError",
    "allocate_stratum_quotas",
    "canonical_json_bytes",
    "coverage_counts",
    "load_manifest_index",
    "select_all_shards",
    "select_shard_rows",
    "selection_identity",
    "sha256_bytes",
    "sha256_file",
    "verify_selection_package",
]
