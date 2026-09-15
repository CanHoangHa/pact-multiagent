"""Memory-bounded bridge from PACT replay artifacts to official cases.

This module deliberately does not change replay semantics.  It reads one
top-level block at a time and applies only auditable, exact containment rules
when attempting to associate a raw replay case with an official case.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from pathlib import Path
from typing import Any, Iterator, Mapping


_CHUNK_SIZE = 1024 * 1024
_MISSING = object()
_MARKER_BLOCK = re.compile(r"<<<<<<<[^\n]*(?:\n|$).*?>>>>>>>[^\n]*(?:\n|$)", re.DOTALL)


def normalize_newlines(value: str | None) -> str:
    """Normalize only newline encoding; preserve all other bytes/characters."""

    if value is None:
        return ""
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _top_level_value_offset(path: Path, key: str) -> int | None:
    return _top_level_value_offsets(path, {key}).get(key)


def _top_level_value_offsets(path: Path, keys: set[str]) -> dict[str, int]:
    """Return the byte offset of a root-object member value.

    The scanner tracks JSON nesting and string escapes, so a field with the
    same name inside a conflict payload is not mistaken for a root member.
    It never retains the document or payload in memory.
    """

    # Fast path for the indented JSON emitted by the replay writer.  Searching
    # chunk bytes avoids a Python-level visit to every byte of large escaped
    # source strings and keeps only a small overlap buffer.
    offsets: dict[str, int] = {}
    encoded = {key: ('  "' + json.dumps(key)[1:-1] + '":').encode("utf-8") for key in keys}
    carry = b""
    absolute = 0
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            data = carry + chunk
            base = absolute - len(carry)
            for key, marker in encoded.items():
                if key in offsets:
                    continue
                start = 0
                while True:
                    found = data.find(marker, start)
                    if found < 0:
                        break
                    # Root fields are either at byte zero or preceded by a
                    # newline; nested JSON members have more indentation.
                    if found == 0 or data[found - 1:found] == b"\n":
                        cursor = found + len(marker)
                        while cursor < len(data) and data[cursor] in b" \t\r\n":
                            cursor += 1
                        if cursor < len(data):
                            offsets[key] = base + cursor
                            break
                    start = found + 1
            absolute += len(chunk)
            carry = data[-max(256, max((len(item) for item in encoded.values()), default=0)):]
            if len(offsets) == len(keys):
                return offsets
    if len(offsets) == len(keys):
        return offsets

    # Compact/nonstandard fixtures use the lexical fallback below.
    offsets = {}
    stack: list[dict[str, Any]] = []
    in_string = False
    escaped = False
    token = bytearray()
    absolute = 0

    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            for byte in chunk:
                position = absolute
                absolute += 1
                if in_string:
                    if escaped:
                        token.append(byte)
                        escaped = False
                    elif byte == 92:
                        token.append(byte)
                        escaped = True
                    elif byte == 34:
                        in_string = False
                        context = stack[-1] if stack else None
                        if context and context["type"] == "object" and context["state"] == "key":
                            context["key"] = json.loads('"' + token.decode("utf-8") + '"')
                            context["state"] = "colon"
                        elif context:
                            context["state"] = "comma"
                        token.clear()
                    else:
                        token.append(byte)
                    continue

                if byte in b" \t\r\n":
                    continue
                context = stack[-1] if stack else None
                if byte == 34:
                    if context and context["type"] == "object" and context["state"] == "value":
                        if context["key"] in keys and context["key"] not in offsets:
                            offsets[context["key"]] = position
                    in_string = True
                    token.clear()
                    continue
                if byte == 58 and context and context["state"] == "colon":
                    context["state"] = "value"
                    continue
                if byte == 44 and context and context["state"] == "comma":
                    context["state"] = "key" if context["type"] == "object" else "value"
                    continue
                if byte in (123, 91):
                    if context and context["state"] == "value":
                        if context.get("key") in keys and context["type"] == "object" and context["key"] not in offsets:
                            offsets[context["key"]] = position
                        context["state"] = "comma"
                    stack.append({"type": "object" if byte == 123 else "array", "state": "key" if byte == 123 else "value", "key": None})
                    continue
                if byte in (125, 93):
                    if stack:
                        stack.pop()
                    if stack:
                        stack[-1]["state"] = "comma"
                    continue
                # A primitive value starts here.  Only root object members
                # are candidates; skip the primitive lexically.
                if context and context["state"] == "value":
                    if context.get("key") in keys and context["type"] == "object" and context["key"] not in offsets:
                        offsets[context["key"]] = position
                    context["state"] = "comma"
    return offsets


def _decode_value_at(path: Path, offset: int) -> Any:
    decoder = json.JSONDecoder()
    with path.open("rb") as raw:
        raw.seek(offset)
        text = io.TextIOWrapper(raw, encoding="utf-8")
        buffer = ""
        while True:
            try:
                value, _ = decoder.raw_decode(buffer.lstrip())
                return value
            except json.JSONDecodeError as error:
                if error.pos < len(buffer):
                    raise ValueError(f"invalid JSON value in {path}") from error
                piece = text.read(_CHUNK_SIZE)
                if not piece:
                    raise ValueError(f"truncated JSON value in {path}") from error
                buffer += piece


def _array_offset(path: Path, key: str) -> int | None:
    offset = _top_level_value_offset(path, key)
    if offset is None:
        return None
    with path.open("rb") as raw:
        raw.seek(offset)
        first = raw.read(1)
    if first != b"[":
        raise ValueError(f"top-level member {key!r} is not an array in {path}")
    return offset + 1


def iter_top_level_array_objects(path: Path, key: str) -> Iterator[dict[str, Any]]:
    """Yield objects from a root JSON array without loading the document."""

    offset = _array_offset(path, key)
    if offset is None:
        return

    with path.open("rb") as raw:
        raw.seek(offset)
        current = bytearray()
        stack: list[int] = []
        in_string = False
        escaped = False
        started = False
        while chunk := raw.read(_CHUNK_SIZE):
            for byte in chunk:
                if not started:
                    if byte in b" \t\r\n,":
                        if byte == 93:  # unreachable for whitespace, kept for clarity
                            return
                        continue
                    if byte == 93:
                        return
                    if byte != 123:
                        raise ValueError(f"array {key!r} contains a non-object in {path}")
                    started = True
                    current.append(byte)
                    stack.append(byte)
                    continue
                current.append(byte)
                if in_string:
                    if escaped:
                        escaped = False
                    elif byte == 92:
                        escaped = True
                    elif byte == 34:
                        in_string = False
                    continue
                if byte == 34:
                    in_string = True
                elif byte in (123, 91):
                    stack.append(byte)
                elif byte in (125, 93):
                    if not stack:
                        raise ValueError(f"unbalanced JSON array {key!r} in {path}")
                    opening = stack.pop()
                    if (opening, byte) not in ((123, 125), (91, 93)):
                        raise ValueError(f"mismatched JSON delimiters in {path}")
                    if not stack:
                        value = json.loads(bytes(current).decode("utf-8"))
                        if not isinstance(value, dict):
                            raise ValueError(f"array {key!r} contains a non-object in {path}")
                        yield value
                        current.clear()
                        started = False
        if started or stack:
            raise ValueError(f"truncated JSON array {key!r} in {path}")


def _root_scalar(path: Path, key: str, default: Any = _MISSING) -> Any:
    offset = _top_level_value_offset(path, key)
    if offset is None:
        if default is _MISSING:
            raise KeyError(key)
        return default
    return _decode_value_at(path, offset)


def extract_repository_aggregate(path: Path, *, include_block_count: bool = True) -> dict[str, Any]:
    """Extract compact repository metrics while discarding payloads promptly."""

    scalar_offsets = _top_level_value_offsets(path, {
        "repository_uid", "status", "merges_inspected", "merges_replayed",
        "merge_failures", "conflicting_merges", "conflict_blocks", "hunk_count",
        "verified_case_count",
    })

    def scalar(key: str, default: Any = 0) -> Any:
        value = _decode_value_at(path, scalar_offsets[key]) if key in scalar_offsets else default
        return default if value is None else value

    merge_rows = list(iter_top_level_array_objects(path, "merges"))
    candidate_merge_count = len(merge_rows) if merge_rows else int(scalar("merges_inspected", 0) or 0)
    clean_merge_count = sum(
        str(row.get("merge_status", row.get("status", ""))).upper() in {"CLEAN", "MERGE_CLEAN"}
        for row in merge_rows
    )
    conflict_merge_count = sum(
        str(row.get("merge_status", row.get("status", ""))).upper() in {"CONFLICT", "MERGE_CONFLICT"}
        for row in merge_rows
    )
    failed_merge_count = sum(
        str(row.get("merge_status", row.get("status", ""))).upper() not in
        {"CLEAN", "MERGE_CLEAN", "CONFLICT", "MERGE_CONFLICT"}
        for row in merge_rows
    )
    if not merge_rows:
        source_conflicts = scalar("conflicting_merges", None)
        conflict_merge_count = int(source_conflicts or 0)
        failed_merge_count = int(scalar("merge_failures", 0) or 0)
    replayed_merge_count = (
        clean_merge_count + conflict_merge_count
        if merge_rows else int(scalar("merges_replayed", 0) or 0)
    )

    raw_case_count = 0
    replay_verified_block_count = 0
    conflicted_files: set[tuple[str, str]] = set()
    if include_block_count and _top_level_value_offset(path, "blocks") is not None:
        for block in iter_top_level_array_objects(path, "blocks"):
            raw_case_count += 1
            replay_verified_block_count += int(block.get("replay_verified") is True)
            conflicted_files.add((str(block.get("merge_commit", "")), str(block.get("conflicted_file", ""))))
    if not raw_case_count:
        raw_case_count = int(scalar("conflict_blocks", 0) or 0)

    def integer(key: str) -> int:
        value = scalar(key, 0)
        try:
            return int(value or 0)
        except (TypeError, ValueError) as error:
            raise ValueError(f"non-numeric {key!r} in {path}") from error

    repository_uid = scalar("repository_uid", "")
    status = scalar("status", "UNKNOWN")
    return {
        "repository_uid": str(repository_uid),
        "status": str(status),
        "candidate_merge_count": candidate_merge_count,
        "clean_merge_count": clean_merge_count,
        "conflict_merge_count": conflict_merge_count,
        "failed_merge_count": failed_merge_count,
        "conflicted_file_count": len({item for item in conflicted_files if item[1]}),
        "raw_conflict_block_count": raw_case_count,
        "replay_verified_block_count": replay_verified_block_count,
        # Compatibility aliases for existing v1 consumers.
        "raw_case_count": raw_case_count,
        "candidate_count": candidate_merge_count,
        "merge_replayed_count": replayed_merge_count,
        "replayed_merge_count": replayed_merge_count,
        "conflicting_merge_count": conflict_merge_count,
        "merge_failure_count": failed_merge_count,
        "hunk_count": integer("hunk_count"),
        "verified_case_count": integer("verified_case_count"),
        "source_path": str(path),
    }


def canonical_raw_case_id(raw_case: Mapping[str, Any]) -> str:
    conflict_sha = raw_case.get("conflict_sha256")
    if not conflict_sha:
        conflict_sha = hashlib.sha256(
            normalize_newlines(str(raw_case.get("conflict_content", ""))).encode("utf-8")
        ).hexdigest()
    identity = "|".join(
        str(raw_case.get(key, ""))
        for key in ("repository_uid", "merge_commit", "conflicted_file", "block_index")
    )
    return "rawcase:" + hashlib.sha256(f"{identity}|{conflict_sha}".encode("utf-8")).hexdigest()


class OfficialBridgeIndex:
    """In-memory index of the small official source, keyed by exact markers."""

    def __init__(self, rows: list[Mapping[str, Any]]) -> None:
        self._rows: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
        for row in rows:
            language = str(row.get("language", "")).lower()
            snippet = normalize_newlines(str(row.get("conflict_snippet", "")))
            for marker in _MARKER_BLOCK.findall(snippet):
                self._rows.setdefault((language, marker), []).append(row)

    def candidates(self, language: str, conflict: str) -> list[Mapping[str, Any]]:
        return self._rows.get((language.lower(), conflict), [])


def build_official_bridge_index(official_rows: list[Mapping[str, Any]]) -> OfficialBridgeIndex:
    return OfficialBridgeIndex(official_rows)


def match_raw_case(
    raw: Mapping[str, Any],
    official_rows: list[Mapping[str, Any]] | OfficialBridgeIndex,
) -> dict[str, Any]:
    """Apply exact language + newline-normalized containment matching."""

    language = str(raw.get("language", "")).lower()
    conflict = normalize_newlines(str(raw.get("conflict_content", "")))
    resolved = normalize_newlines(str(raw.get("resolved_content", "")))
    index = official_rows if isinstance(official_rows, OfficialBridgeIndex) else OfficialBridgeIndex(official_rows)
    matches: list[str] = []
    for row in index.candidates(language, conflict):
        snippet = normalize_newlines(str(row.get("conflict_snippet", "")))
        answer = normalize_newlines(str(row.get("answer", "")))
        if conflict and conflict in snippet and answer and answer in resolved:
            matches.append(str(row["case_id"]))

    if len(matches) == 1:
        status = "EXACT_VERIFIED"
    elif len(matches) > 1:
        status = "AMBIGUOUS"
    else:
        status = "UNRESOLVED_NO_EXACT_EVIDENCE"
    return {
        "raw_case_id": canonical_raw_case_id(raw),
        "mapping_status": status,
        "official_case_ids": sorted(matches),
    }


def _resolve_artifact_path(artifact_root: Path, value: str | None) -> Path | None:
    if not value:
        return None
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = artifact_root / Path(value.replace("\\", os.sep))
    return candidate


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def bridge_freeze(
    freeze_path: Path,
    artifact_root: Path,
    official_rows: list[Mapping[str, Any]],
    output_dir: Path,
    *,
    official_source_path: Path | None = None,
) -> dict[str, Any]:
    """Stream one frozen batch into raw-case and repository-summary JSONL.

    The freeze is read once into its small accounting list.  Replay payloads
    are never accumulated: one block is written, then released before the
    next block/repository is read.
    """

    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    accounting = freeze.get("accounting")
    if not isinstance(accounting, list):
        raise ValueError(f"freeze has no accounting list: {freeze_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = output_dir / "raw_cases.jsonl"
    summary_path = output_dir / "repository_summary.jsonl"
    report_path = output_dir / "bridge_report.json"
    seen_case_ids: set[str] = set()
    official_index = build_official_bridge_index(official_rows)
    report = {
        "schema": "pact.mergebench-v2-pilot-bridge/1",
        "source_freeze": str(freeze_path),
        "source_freeze_sha256": _sha256_file(freeze_path),
        "official_source_path": str(official_source_path) if official_source_path else None,
        "official_source_sha256": _sha256_file(official_source_path) if official_source_path else None,
        "repositories": 0,
        "raw_cases": 0,
        "duplicate_raw_cases": 0,
        "exact_verified": 0,
        "ambiguous": 0,
        "unresolved": 0,
        "unverified_replay_blocks": 0,
    }
    official_case_ids_seen: set[str] = set()

    with raw_path.open("w", encoding="utf-8", newline="\n") as raw_stream, summary_path.open(
        "w", encoding="utf-8", newline="\n"
    ) as summary_stream:
        for entry in sorted(accounting, key=lambda row: int(row.get("selection_index", 0))):
            report["repositories"] += 1
            uid = str(entry.get("repository_uid", ""))
            artifact_path = _resolve_artifact_path(artifact_root, entry.get("artifact_path"))
            aggregate = {
                "repository_uid": uid,
                "status": entry.get("status", "UNKNOWN"),
                "raw_case_count": 0,
                "candidate_count": 0,
                "merge_replayed_count": 0,
                "conflicting_merge_count": 0,
                "hunk_count": 0,
                "verified_case_count": 0,
                "source_path": str(artifact_path) if artifact_path else None,
            }
            if artifact_path and artifact_path.is_file():
                aggregate = extract_repository_aggregate(artifact_path, include_block_count=False)
                aggregate["repository_uid"] = aggregate.get("repository_uid") or uid
                aggregate["status"] = aggregate.get("status") or entry.get("status", "UNKNOWN")

            written_for_repo = 0
            if artifact_path and artifact_path.is_file():
                try:
                    blocks = iter_top_level_array_objects(artifact_path, "blocks")
                    has_blocks = True
                    for source_block in blocks:
                        raw = dict(source_block)
                        raw.setdefault("repository_uid", uid)
                        raw.setdefault("language", entry.get("language", ""))
                        raw_case_id = canonical_raw_case_id(raw)
                        if raw_case_id in seen_case_ids:
                            report["duplicate_raw_cases"] += 1
                            continue
                        seen_case_ids.add(raw_case_id)
                        mapping = match_raw_case(raw, official_index)
                        official_case_ids_seen.update(mapping["official_case_ids"])
                        raw_row = {
                            # Keep the expensive payload in the authoritative
                            # replay artifact.  This index is intentionally a
                            # compact, re-openable record for later stages.
                            **{
                                key: raw.get(key)
                                for key in (
                                    "merge_commit", "parent_1", "parent_2",
                                    "conflicted_file", "block_index", "file_index",
                                    "language", "conflict_sha256", "resolved_sha256",
                                    "cutoff_commit", "cutoff_timestamp",
                                    "resolution_commit", "replay_verified",
                                    "provenance_verified", "candidate_key",
                                )
                            },
                            "repository_uid": uid,
                            "partition_id": entry.get("partition_id"),
                            "selection_index": entry.get("selection_index"),
                            "repository_status": entry.get("status"),
                            "source_artifact_path": str(artifact_path),
                            "raw_case_id": raw_case_id,
                            "official_mapping_status": mapping["mapping_status"],
                            "official_case_ids": mapping["official_case_ids"],
                            "raw_case_eligible": raw.get("replay_verified") is True,
                            "bridge_schema": "pact.mergebench-v2-pilot-bridge/1",
                        }
                        raw_stream.write(json.dumps(raw_row, ensure_ascii=False, sort_keys=True) + "\n")
                        report["raw_cases"] += 1
                        written_for_repo += 1
                        report_key = mapping["mapping_status"]
                        if report_key == "EXACT_VERIFIED":
                            report["exact_verified"] += 1
                        elif report_key == "AMBIGUOUS":
                            report["ambiguous"] += 1
                        else:
                            report["unresolved"] += 1
                        if raw.get("replay_verified") is not True:
                            report["unverified_replay_blocks"] += 1
                except KeyError:
                    has_blocks = False
                if not has_blocks:
                    written_for_repo = 0

            summary_row = {
                **entry,
                **aggregate,
                "raw_case_count": written_for_repo,
                "artifact_valid": bool(artifact_path and artifact_path.is_file()),
            }
            summary_stream.write(json.dumps(summary_row, ensure_ascii=False, sort_keys=True) + "\n")

    report["official_unique_matches"] = len(official_case_ids_seen)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report
