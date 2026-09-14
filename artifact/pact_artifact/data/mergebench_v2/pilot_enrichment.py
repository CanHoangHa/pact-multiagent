"""Evidence-first enrichment helpers for the small PACT pilot.

Every unavailable enrichment is represented explicitly.  The module never
turns a missing parser/tool into a fabricated zero-valued feature.
"""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

from .history_n50 import make_cochange
from .pilot_bridge import canonical_raw_case_id, iter_top_level_array_objects
from ..graph.interaction.model import stable_resource_id


def classify_raw_case_integrity(raw: Mapping[str, Any]) -> dict[str, Any]:
    required = ("repository_uid", "merge_commit", "parent_1", "parent_2", "conflicted_file")
    missing = [key for key in required if not raw.get(key)]
    if missing:
        return {"status": "UNCERTAIN", "reason": "missing_fields:" + ",".join(missing)}
    if raw.get("replay_verified") is not True:
        return {"status": "INVALID", "reason": "replay_not_verified"}
    if not raw.get("conflict_content") or not raw.get("resolved_content"):
        return {"status": "UNCERTAIN", "reason": "missing_conflict_or_resolution_artifact"}
    for content_key, hash_key in (("conflict_content", "conflict_sha256"), ("resolved_content", "resolved_sha256")):
        expected = raw.get(hash_key)
        if expected and hashlib.sha256(str(raw[content_key]).encode("utf-8")).hexdigest() != expected:
            return {"status": "INVALID", "reason": f"{content_key}_checksum_mismatch"}
    return {"status": "VALID", "reason": "raw_case_invariants_pass"}


def build_history_row(
    case_id: str,
    cutoff_commit: str,
    commits: list[str],
    timestamps: list[str],
    *,
    history_requested: int = 50,
    cutoff_timestamp: str = "",
    changed_files: list[str] | None = None,
) -> dict[str, Any]:
    if len(commits) != len(timestamps) or len(commits) > history_requested:
        raise ValueError("history evidence/count mismatch")
    cutoff = datetime.fromisoformat(cutoff_timestamp.replace("Z", "+00:00")) if cutoff_timestamp else None
    future = False
    if cutoff:
        future = any(datetime.fromisoformat(value.replace("Z", "+00:00")) > cutoff for value in timestamps)
    return {
        "case_id": case_id,
        "cutoff_commit": cutoff_commit,
        "history_requested": history_requested,
        "history_used": len(commits),
        "historical_commits": list(commits),
        "commit_timestamps": list(timestamps),
        "changed_files": sorted(set(changed_files or [])),
        "cutoff_timestamp": cutoff_timestamp,
        "future_leakage": future,
    }


def collect_history(repo_path: Path, cutoff_commit: str, case_id: str, *, limit: int = 50, cutoff_timestamp: str = "") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Collect bounded history and co-change evidence before the cutoff."""

    command = ["git", "-C", str(repo_path), "log", f"--max-count={limit}", "--format=%H%x00%cI", "--name-only", cutoff_commit]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
    if completed.returncode != 0:
        return build_history_row(case_id, cutoff_commit, [], [], history_requested=limit, cutoff_timestamp=cutoff_timestamp), []
    commits: list[str] = []
    timestamps: list[str] = []
    files: list[str] = []
    for line in completed.stdout.splitlines():
        if "\x00" in line:
            commit, timestamp = line.split("\x00", 1)
            commits.append(commit)
            timestamps.append(timestamp)
        elif line and not line.startswith("commit "):
            files.append(line)
    history = build_history_row(case_id, cutoff_commit, commits[:limit], timestamps[:limit], history_requested=limit, cutoff_timestamp=cutoff_timestamp, changed_files=files)
    cochange = make_cochange(f"{case_id}:history", case_id, files, commits[:limit], cutoff_timestamp)
    return history, cochange


def build_python_resources(repository_id: str, snapshot_commit: str, path: str, content: str) -> list[dict[str, Any]]:
    """Build FILE/SYMBOL resources for Python; parser failures are explicit."""

    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    rows = [{
        "resource_id": stable_resource_id(repository_id, "FILE", path),
        "repository_id": repository_id,
        "resource_type": "FILE",
        "path": path,
        "qualified_name": "",
        "language": "python",
        "snapshot_commit": snapshot_commit,
        "sha256": content_hash,
        "parser_status": "SUPPORTED",
    }]
    try:
        tree = ast.parse(content, filename=path)
    except SyntaxError:
        rows[0]["parser_status"] = "PARSE_ERROR"
        return rows
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        qualified = node.name
        resource_type = "SYMBOL"
        rows.append({
            "resource_id": stable_resource_id(repository_id, resource_type, path, qualified),
            "repository_id": repository_id,
            "resource_type": resource_type,
            "path": path,
            "qualified_name": qualified,
            "language": "python",
            "snapshot_commit": snapshot_commit,
            "sha256": hashlib.sha256(f"{path}:{qualified}".encode("utf-8")).hexdigest(),
            "parser_status": "SUPPORTED",
            "line_start": getattr(node, "lineno", None),
            "line_end": getattr(node, "end_lineno", None),
        })
    return sorted(rows, key=lambda row: (row["resource_type"], row["path"], row["qualified_name"]))


def build_file_resource(repository_id: str, snapshot_commit: str, path: str, content: str, language: str, *, parser_status: str = "UNSUPPORTED") -> dict[str, Any]:
    return {
        "resource_id": stable_resource_id(repository_id, "FILE", path),
        "repository_id": repository_id,
        "resource_type": "FILE",
        "path": path,
        "qualified_name": "",
        "language": language,
        "snapshot_commit": snapshot_commit,
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "parser_status": parser_status,
    }


def parser_capabilities() -> dict[str, bool]:
    return {
        "python_ast": True,
        "tree_sitter": shutil.which("tree-sitter") is not None,
        "ctags": shutil.which("ctags") is not None,
        "clang": shutil.which("clang") is not None,
    }


def audit_bridged_cases(raw_cases_path: Path) -> dict[str, Any]:
    """Validate bridge rows against their source artifact, once per artifact."""

    expected: dict[str, dict[tuple[str, str, str, int], dict[str, Any]]] = defaultdict(dict)
    duplicate_bridge_ids: set[str] = set()
    seen_bridge_ids: set[str] = set()
    total = 0
    with Path(raw_cases_path).open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            total += 1
            raw_id = row.get("raw_case_id")
            if raw_id:
                if raw_id in seen_bridge_ids:
                    duplicate_bridge_ids.add(raw_id)
                seen_bridge_ids.add(raw_id)
            path = str(row.get("source_artifact_path", ""))
            expected[path][(
                str(row.get("repository_uid", "")),
                str(row.get("merge_commit", "")),
                str(row.get("conflicted_file", "")),
                int(row.get("block_index", 0) or 0),
            )] = row

    valid = invalid = uncertain = 0
    matched: set[tuple[str, tuple[str, int]]] = set()
    reasons: dict[str, int] = {}
    source_duplicates = 0
    for path, keys in expected.items():
        artifact = Path(path)
        if not artifact.is_file():
            uncertain += len(keys)
            reasons["source_artifact_missing"] = reasons.get("source_artifact_missing", 0) + len(keys)
            continue
        local_seen: set[str] = set()
        inferred_uid = next(iter({uid for uid, *_ in keys}), "") if len({uid for uid, *_ in keys}) == 1 else ""
        for block in iter_top_level_array_objects(artifact, "blocks"):
            uid = str(block.get("repository_uid", "")) or inferred_uid
            key = (
                uid,
                str(block.get("merge_commit", "")),
                str(block.get("conflicted_file", "")),
                int(block.get("block_index", 0) or 0),
            )
            expected_row = keys.get(key)
            if expected_row is None:
                continue
            raw = dict(block)
            raw.setdefault("repository_uid", uid)
            raw_id = canonical_raw_case_id(raw)
            if raw_id in local_seen:
                source_duplicates += 1
            local_seen.add(raw_id)
            matched.add((path, key))
            result = classify_raw_case_integrity(raw)
            if result["status"] == "VALID":
                valid += 1
            elif result["status"] == "INVALID":
                invalid += 1
                reasons[result["reason"]] = reasons.get(result["reason"], 0) + 1
            else:
                uncertain += 1
                reasons[result["reason"]] = reasons.get(result["reason"], 0) + 1

    missing = sum(1 for path, keys in expected.items() for key in keys if (path, key) not in matched)
    if missing:
        uncertain += missing
        reasons["bridge_row_not_found_in_source"] = missing
    return {
        "raw_cases_total": total,
        "valid": valid,
        "invalid": invalid,
        "uncertain": uncertain,
        "duplicate_bridge_case_ids": len(duplicate_bridge_ids),
        "duplicate_source_case_ids": source_duplicates,
        "reasons": reasons,
    }


def coverage_status(evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    if evidence is None:
        return {"status": "NOT_RUN", "reason": "coverage_tool_not_invoked"}
    return {"status": str(evidence.get("status", "UNKNOWN")), **dict(evidence)}


def iter_merge_episodes(artifact_path: Path, repository_uid: str) -> Iterator[dict[str, Any]]:
    """Yield compact merge episodes; merge payloads are not retained."""

    for index, merge in enumerate(iter_top_level_array_objects(Path(artifact_path), "merges")):
        raw_status = str(merge.get("status", merge.get("merge_status", "UNKNOWN"))).upper()
        label = "CONFLICT" if "CONFLICT" in raw_status else "CLEAN" if raw_status in {"CLEAN", "MERGE_CLEAN"} else "UNKNOWN"
        yield {
            "repository_uid": repository_uid,
            "merge_index": index,
            "merge_commit": merge.get("merge_commit", merge.get("commit")),
            "parent_1": merge.get("parent_1"),
            "parent_2": merge.get("parent_2"),
            "label": label,
            "replay_verified": merge.get("replay_verified"),
            "status": raw_status,
        }
