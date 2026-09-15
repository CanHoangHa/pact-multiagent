"""Auditable v2 normalization for the offline Merge-Bench pilot.

This module consumes immutable PACT replay artifacts and writes a new,
streamable derived namespace.  It never edits production replay JSON or
official source data, and it never uses resolved content as graph evidence.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .pilot_bridge import (
    OfficialBridgeIndex,
    _resolve_artifact_path,
    _sha256_file,
    canonical_raw_case_id,
    iter_top_level_array_objects,
    match_raw_case,
)
from .pilot_cohort import COHORT_SEED, ECOSYSTEMS, ecosystem_for_partition
from .pilot_coverage import analyze_summary, write_coverage_report
from .pilot_enrichment import classify_raw_case_integrity


STANDARDIZATION_VERSION = "mergebench-v2-standardization/2"
PIPELINE_VERSION = "standardization-v2/0.1.0"
SCHEMA_VERSION = "pact.mergebench-v2/2"
OFFICIAL_SOURCE_SCHEMA = "pact.mergebench-v2-official-source/1"
FEATURE_STATUSES = {
    "AVAILABLE", "NOT_APPLICABLE", "UNSUPPORTED", "BUILD_UNAVAILABLE",
    "NOT_RUN", "PARSE_FAILED", "MISSING_INPUT", "LEAKAGE_REJECTED",
}


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(dict(row), ensure_ascii=False, sort_keys=True, default=str) + "\n")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical_merge_id(merge: Mapping[str, Any]) -> str:
    identity = "|".join(str(merge.get(key, "")) for key in ("repository_uid", "merge_commit", "parent_1", "parent_2"))
    return "merge:" + _sha256_text(identity)


def _merge_label(merge: Mapping[str, Any]) -> str | None:
    status = str(merge.get("merge_status", merge.get("status", ""))).upper()
    if status in {"CLEAN", "MERGE_CLEAN"}:
        return "CLEAN"
    if status in {"CONFLICT", "MERGE_CONFLICT"}:
        return "CONFLICT"
    return None


def _verification(merge: Mapping[str, Any], label: str | None) -> tuple[bool, str]:
    evidence = merge.get("git_object_evidence") or {}
    object_verified = evidence.get("verified") is True
    exit_code = merge.get("merge_exit_code")
    if label == "CONFLICT" and merge.get("replay_verified") is True and exit_code not in (None, 0) and object_verified:
        return True, "CANDIDATE_REPRODUCTION"
    # CLEAN rows use the replay pipeline's explicit Git object evidence and a
    # successful merge exit.  The source boolean is conflict-specific and is
    # preserved separately below rather than misinterpreted.
    if label == "CLEAN" and exit_code == 0 and object_verified:
        return True, "GIT_OBJECT_EVIDENCE_AND_EXIT"
    return False, "INSUFFICIENT_REPLAY_EVIDENCE"


def build_merge_row(
    merge: Mapping[str, Any],
    partition_id: str,
    ecosystem: str | None,
    source_artifact_path: str,
    source_artifact_sha256: str,
    *,
    conflicted_file_count: int = 0,
    raw_conflict_block_count: int = 0,
) -> dict[str, Any]:
    label = _merge_label(merge)
    identities_present = all(merge.get(key) for key in ("repository_uid", "merge_commit", "parent_1", "parent_2"))
    verified, basis = _verification(merge, label)
    eligible = bool(label and identities_present and verified)
    exclusion_reason = None
    if not label:
        exclusion_reason = "NOT_CLEAN_OR_CONFLICT"
    elif not identities_present:
        exclusion_reason = "MISSING_MERGE_IDENTITY"
    elif not verified:
        exclusion_reason = basis
    return {
        "schema": "pact.mergebench-v2-merge-modeling/2",
        "merge_id": canonical_merge_id(merge),
        "repository_uid": str(merge.get("repository_uid", "")),
        "repository": merge.get("repository"),
        "partition_id": partition_id,
        "ecosystem": ecosystem,
        "merge_commit": merge.get("merge_commit"),
        "parent_1": merge.get("parent_1"),
        "parent_2": merge.get("parent_2"),
        "cutoff_commit": merge.get("cutoff_commit", merge.get("parent_1")),
        "cutoff_timestamp": merge.get("cutoff_timestamp"),
        "source_merge_status": merge.get("merge_status", merge.get("status")),
        "label": label,
        "replay_verified": verified,
        "source_replay_verified": merge.get("replay_verified"),
        "verification_basis": basis,
        "merge_exit_code": merge.get("merge_exit_code"),
        "conflicted_file_count": int(conflicted_file_count),
        "raw_conflict_block_count": int(raw_conflict_block_count),
        "source_artifact_path": source_artifact_path,
        "source_artifact_sha256": source_artifact_sha256,
        "feature_bundle_version": "pact.mergebench-v2-graph-features/2",
        "leakage_audit_status": "PENDING_FEATURE_AUDIT",
        "eligible_for_modeling": eligible,
        "exclusion_reason": exclusion_reason,
    }


def summarize_bridge_dispositions(rows: Iterable[Mapping[str, Any]], *, official_total: int) -> dict[str, Any]:
    exact_ids: set[str] = set()
    ambiguous_ids: set[str] = set()
    counts = Counter()
    for row in rows:
        status = str(row.get("mapping_status", row.get("official_mapping_status", "UNRESOLVED_NO_EXACT_EVIDENCE")))
        counts[status] += 1
        ids = {str(value) for value in (row.get("official_case_ids") or [])}
        if status == "EXACT_VERIFIED":
            exact_ids.update(ids)
        elif status == "AMBIGUOUS":
            ambiguous_ids.update(ids)
    ambiguous_only = ambiguous_ids - exact_ids
    seen_any = exact_ids | ambiguous_ids
    return {
        "raw_case_disposition": {
            "EXACT_VERIFIED": counts["EXACT_VERIFIED"],
            "AMBIGUOUS": counts["AMBIGUOUS"],
            "UNRESOLVED_NO_EXACT_EVIDENCE": counts["UNRESOLVED_NO_EXACT_EVIDENCE"],
        },
        "raw_cases_total": sum(counts.values()),
        "exact_unique_official_case_ids": len(exact_ids),
        "ambiguous_only_official_case_ids": len(ambiguous_only),
        "official_ids_seen_in_any_candidate": len(seen_any),
        "official_ids_not_seen": max(0, int(official_total) - len(seen_any)),
        "official_source_eligible_case_ids": int(official_total),
        "official_coverage_numerator_exact_unique_ids": len(exact_ids),
        "official_coverage_denominator": int(official_total),
        "official_coverage_rate": len(exact_ids) / int(official_total) if official_total else 0.0,
        "mapping_evidence": {
            "level": "CONTENT_EXACT",
            "conditions": [
                "language equality",
                "newline-normalized raw conflict marker containment",
                "newline-normalized official answer containment in resolved artifact",
            ],
            "repository_identity_checked": False,
            "merge_identity_checked": False,
            "file_path_checked": False,
        },
    }


def _compact_merge(merge: Mapping[str, Any], repository_uid: str, repository: str) -> dict[str, Any]:
    return {
        key: merge.get(key)
        for key in (
            "merge_commit", "parent_1", "parent_2", "cutoff_commit", "cutoff_timestamp",
            "merge_status", "status", "merge_exit_code", "replay_verified", "repository",
            "git_object_evidence",
        )
    } | {"repository_uid": repository_uid, "repository": merge.get("repository", repository)}


def audit_standardized_raw_cases(raw_cases_path: Path) -> dict[str, Any]:
    """Audit compact bridge rows against their immutable source artifacts.

    The v2 bridge deliberately references conflict/resolution payloads instead
    of copying them.  Consequently the audit must reopen each source artifact
    and validate one block at a time; auditing the compact row alone would
    incorrectly classify every payload as missing.
    """
    expected_by_artifact: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    total = 0
    for row in _read_jsonl(Path(raw_cases_path)):
        path = str(row.get("source_artifact_path") or "")
        raw_id = str(row.get("raw_case_id") or "")
        if path and raw_id:
            expected_by_artifact[path][raw_id] = row
            total += 1

    valid = invalid = uncertain = 0
    reasons: Counter[str] = Counter()
    matched: set[tuple[str, str]] = set()
    duplicate_source_ids: set[str] = set()
    for path, expected in expected_by_artifact.items():
        artifact = Path(path)
        if not artifact.is_file():
            uncertain += len(expected)
            reasons["source_artifact_missing"] += len(expected)
            continue
        local_seen: set[str] = set()
        merge_ids: set[str] = set()
        inferred_uid = ""
        uids = {str(row.get("repository_uid") or "") for row in expected.values()}
        if len(uids) == 1:
            inferred_uid = next(iter(uids))
        for merge in iter_top_level_array_objects(artifact, "merges"):
            merge_with_uid = dict(merge)
            merge_with_uid.setdefault("repository_uid", inferred_uid)
            merge_ids.add(canonical_merge_id(merge_with_uid))
        for block in iter_top_level_array_objects(artifact, "blocks"):
            raw = dict(block)
            raw.setdefault("repository_uid", inferred_uid)
            raw_id = canonical_raw_case_id(raw)
            if raw_id not in expected:
                continue
            if raw_id in local_seen:
                duplicate_source_ids.add(raw_id)
                reasons["duplicate_source_case_id"] += 1
                continue
            local_seen.add(raw_id)
            matched.add((path, raw_id))
            merge_id = canonical_merge_id({
                "repository_uid": raw.get("repository_uid"),
                "merge_commit": raw.get("merge_commit"),
                "parent_1": raw.get("parent_1"),
                "parent_2": raw.get("parent_2"),
            })
            if merge_ids and merge_id not in merge_ids:
                invalid += 1
                reasons["case_references_missing_merge"] += 1
                continue
            result = classify_raw_case_integrity(raw)
            if result["status"] == "VALID":
                valid += 1
            elif result["status"] == "INVALID":
                invalid += 1
                reasons[result["reason"]] += 1
            else:
                uncertain += 1
                reasons[result["reason"]] += 1
        for raw_id in expected:
            if (path, raw_id) not in matched:
                uncertain += 1
                reasons["bridge_row_not_found_in_source"] += 1
    return {
        "raw_cases_total": total,
        "valid": valid,
        "invalid": invalid,
        "uncertain": uncertain,
        "duplicate_source_case_ids": len(duplicate_source_ids),
        "reasons": dict(sorted(reasons.items())),
        "source_artifacts_audited": len(expected_by_artifact),
    }


def standardize_replay_artifacts(
    freeze_path: Path,
    artifact_root: Path,
    official_rows: list[Mapping[str, Any]],
    output_dir: Path,
    *,
    official_source_path: Path,
) -> dict[str, Any]:
    """Create v2 bridge, repository summaries, merge table and integrity data."""

    freeze = json.loads(Path(freeze_path).read_text(encoding="utf-8"))
    accounting = freeze.get("accounting")
    if not isinstance(accounting, list):
        raise ValueError("freeze accounting is not a list")
    output_dir = Path(output_dir).resolve()
    bridge_dir = output_dir / "bridge"
    modeling_dir = output_dir / "modeling"
    integrity_dir = output_dir / "integrity"
    for directory in (bridge_dir, modeling_dir, integrity_dir):
        directory.mkdir(parents=True, exist_ok=True)
    raw_path = bridge_dir / "raw_cases.jsonl"
    repo_path = bridge_dir / "repository_summary.jsonl"
    merge_path = modeling_dir / "canonical_merge_modeling.jsonl"
    relation_path = modeling_dir / "conflict_block_relation.jsonl"
    exclusion_path = modeling_dir / "merge_exclusion_ledger.jsonl"
    official_index = OfficialBridgeIndex(official_rows)
    seen_raw: set[str] = set()
    exact_ids: set[str] = set()
    ambiguous_ids: set[str] = set()
    disposition_counts: Counter[str] = Counter()
    duplicate_raw_cases = 0
    repo_rows: list[dict[str, Any]] = []
    merge_rows: list[dict[str, Any]] = []
    relation_rows: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    integrity_counts: Counter[str] = Counter()
    integrity_reasons: Counter[str] = Counter()
    integrity_sources: set[str] = set()
    integrity_duplicate_ids: set[str] = set()

    with raw_path.open("w", encoding="utf-8", newline="\n") as raw_stream:
        for entry in sorted(accounting, key=lambda row: int(row.get("selection_index", 0))):
            uid = str(entry.get("repository_uid", ""))
            repository = str(entry.get("repository", ""))
            partition_id = str(entry.get("partition_id", ""))
            ecosystem = ecosystem_for_partition(partition_id)
            artifact = _resolve_artifact_path(artifact_root, entry.get("artifact_path"))
            artifact_exists = bool(artifact and artifact.is_file())
            artifact_hash = _sha256_file(artifact) if artifact_exists else None
            compact_merges: list[dict[str, Any]] = []
            block_stats: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(lambda: {"blocks": 0, "verified": 0, "files": set()})
            repo_raw_count = 0
            repo_verified_count = 0
            repo_conflicted_files: set[str] = set()
            repo_exact_count = 0
            repo_exact_ids: set[str] = set()
            if artifact_exists:
                integrity_sources.add(str(artifact))
                for merge in iter_top_level_array_objects(artifact, "merges"):
                    compact = _compact_merge(merge, uid, repository)
                    compact_merges.append(compact)
                source_merge_ids = {canonical_merge_id(merge) for merge in compact_merges}
                for source_block in iter_top_level_array_objects(artifact, "blocks"):
                    raw = dict(source_block)
                    raw.setdefault("repository_uid", uid)
                    raw.setdefault("language", entry.get("language", ""))
                    raw_id = canonical_raw_case_id(raw)
                    if raw_id in seen_raw:
                        duplicate_raw_cases += 1
                        integrity_duplicate_ids.add(raw_id)
                        continue
                    seen_raw.add(raw_id)
                    merge_id = canonical_merge_id(raw)
                    if source_merge_ids and merge_id not in source_merge_ids:
                        integrity_counts["invalid"] += 1
                        integrity_reasons["case_references_missing_merge"] += 1
                    else:
                        case_integrity = classify_raw_case_integrity(raw)
                        integrity_counts[case_integrity["status"].lower()] += 1
                        if case_integrity["status"] != "VALID":
                            integrity_reasons[case_integrity["reason"]] += 1
                    mapping = match_raw_case(raw, official_index)
                    status = mapping["mapping_status"]
                    disposition_counts[status] += 1
                    ids = {str(value) for value in mapping["official_case_ids"]}
                    if status == "EXACT_VERIFIED":
                        exact_ids.update(ids)
                        repo_exact_count += 1
                        repo_exact_ids.update(ids)
                    elif status == "AMBIGUOUS":
                        ambiguous_ids.update(ids)
                    merge_key = (str(raw.get("merge_commit", "")), str(raw.get("parent_1", "")), str(raw.get("parent_2", "")))
                    stats = block_stats[merge_key]
                    stats["blocks"] += 1
                    stats["verified"] += int(raw.get("replay_verified") is True)
                    repo_raw_count += 1
                    repo_verified_count += int(raw.get("replay_verified") is True)
                    if raw.get("conflicted_file"):
                        stats["files"].add(str(raw["conflicted_file"]))
                        repo_conflicted_files.add(str(raw["conflicted_file"]))
                    raw_row = {
                        "schema": "pact.mergebench-v2-raw-case-bridge/2",
                        "raw_case_id": raw_id,
                        "repository_uid": uid,
                        "repository": repository,
                        "partition_id": partition_id,
                        "ecosystem": ecosystem,
                        "language": raw.get("language", entry.get("language")),
                        "merge_commit": raw.get("merge_commit"),
                        "parent_1": raw.get("parent_1"),
                        "parent_2": raw.get("parent_2"),
                        "conflicted_file": raw.get("conflicted_file"),
                        "block_index": raw.get("block_index"),
                        "cutoff_commit": raw.get("cutoff_commit"),
                        "cutoff_timestamp": raw.get("cutoff_timestamp"),
                        "resolution_commit": raw.get("resolution_commit"),
                        "conflict_sha256": raw.get("conflict_sha256"),
                        "resolved_sha256": raw.get("resolved_sha256"),
                        "replay_verified": raw.get("replay_verified"),
                        "provenance_verified": raw.get("provenance_verified"),
                        "raw_case_eligible": raw.get("replay_verified") is True,
                        "mapping_status": status,
                        "official_case_ids": sorted(ids),
                        "source_artifact_path": str(artifact) if artifact else None,
                        "source_artifact_sha256": artifact_hash,
                    }
                    raw_stream.write(json.dumps(raw_row, ensure_ascii=False, sort_keys=True) + "\n")
                    relation_rows.append({
                        "schema": "pact.mergebench-v2-conflict-block-relation/2",
                        "raw_case_id": raw_id,
                        "merge_id": canonical_merge_id({"repository_uid": uid, "merge_commit": raw.get("merge_commit"), "parent_1": raw.get("parent_1"), "parent_2": raw.get("parent_2")}),
                        "repository_uid": uid,
                        "merge_commit": raw.get("merge_commit"),
                        "conflicted_file": raw.get("conflicted_file"),
                        "block_index": raw.get("block_index"),
                        "conflict_sha256": raw.get("conflict_sha256"),
                        "resolved_sha256": raw.get("resolved_sha256"),
                        "source_artifact_path": str(artifact) if artifact else None,
                    })
            for compact in compact_merges:
                merge_key = (str(compact.get("merge_commit", "")), str(compact.get("parent_1", "")), str(compact.get("parent_2", "")))
                stats = block_stats.get(merge_key, {"blocks": 0, "verified": 0, "files": set()})
                row = build_merge_row(
                    compact, partition_id, ecosystem, str(artifact) if artifact else "", artifact_hash or "",
                    conflicted_file_count=len(stats["files"]), raw_conflict_block_count=stats["blocks"],
                )
                merge_rows.append(row)
                if not row["eligible_for_modeling"]:
                    exclusions.append({
                        "schema": "pact.mergebench-v2-merge-exclusion/2",
                        "merge_id": row["merge_id"], "repository_uid": uid,
                        "merge_commit": row.get("merge_commit"), "status": row.get("source_merge_status"),
                        "exclusion_reason": row["exclusion_reason"], "source_artifact_path": str(artifact) if artifact else None,
                    })
            clean = sum(_merge_label(merge) == "CLEAN" for merge in compact_merges)
            conflict = sum(_merge_label(merge) == "CONFLICT" for merge in compact_merges)
            failed = len(compact_merges) - clean - conflict
            repo_rows.append({
                "schema": "pact.mergebench-v2-repository-summary/2",
                "repository_uid": uid, "repository": repository,
                "partition_id": partition_id, "language": entry.get("language"), "ecosystem": ecosystem,
                "selection_index": entry.get("selection_index"), "status": entry.get("status", "UNKNOWN"),
                "artifact_valid": artifact_exists, "artifact_path": str(artifact) if artifact else None,
                "artifact_sha256": artifact_hash,
                "candidate_merge_count": len(compact_merges), "replayed_merge_count": clean + conflict,
                "clean_merge_count": clean, "conflict_merge_count": conflict, "failed_merge_count": failed,
                "conflicted_file_count": len(repo_conflicted_files),
                "raw_conflict_block_count": repo_raw_count, "replay_verified_block_count": repo_verified_count,
                # Compatibility aliases retained only inside derived v2 summaries.
                "candidate_count": len(compact_merges), "merge_replayed_count": clean + conflict,
                "raw_case_count": repo_raw_count, "hunk_count": repo_raw_count,
                "official_exact_raw_match_count": repo_exact_count,
                "official_exact_unique_case_id_count": len(repo_exact_ids),
                "source_status": entry.get("status", "UNKNOWN"),
            })

    _write_jsonl(repo_path, repo_rows)
    _write_jsonl(merge_path, merge_rows)
    _write_jsonl(relation_path, relation_rows)
    _write_jsonl(exclusion_path, exclusions)
    integrity = {
        "raw_cases_total": sum(integrity_counts.values()),
        "valid": integrity_counts["valid"],
        "invalid": integrity_counts["invalid"],
        "uncertain": integrity_counts["uncertain"],
        "duplicate_source_case_ids": len(integrity_duplicate_ids),
        "reasons": dict(sorted(integrity_reasons.items())),
        "source_artifacts_audited": len(integrity_sources),
    }
    _write_json(integrity_dir / "raw_case_integrity.json", integrity)
    ambiguous_only = ambiguous_ids - exact_ids
    bridge_report = {
        "schema": "pact.mergebench-v2-pilot-bridge/2",
        "standardization_version": STANDARDIZATION_VERSION,
        "source_freeze": str(Path(freeze_path).resolve()),
        "source_freeze_sha256": _sha256_file(Path(freeze_path)),
        "official_source_path": str(Path(official_source_path).resolve()),
        "official_source_sha256": _sha256_file(Path(official_source_path)),
        "official_source_schema": OFFICIAL_SOURCE_SCHEMA,
        "repositories": len(repo_rows),
        "raw_cases": sum(disposition_counts.values()),
        "duplicate_raw_cases": duplicate_raw_cases,
        "exact_verified": disposition_counts["EXACT_VERIFIED"],
        "ambiguous": disposition_counts["AMBIGUOUS"],
        "unresolved": disposition_counts["UNRESOLVED_NO_EXACT_EVIDENCE"],
        "exact_unique_official_case_ids": len(exact_ids),
        "ambiguous_only_official_case_ids": len(ambiguous_only),
        "official_ids_seen_in_any_candidate": len(exact_ids | ambiguous_ids),
        "official_ids_not_seen": max(0, len(official_rows) - len(exact_ids | ambiguous_ids)),
        "official_source_eligible_case_ids": len(official_rows),
        "official_coverage_numerator_exact_unique_ids": len(exact_ids),
        "official_coverage_denominator": len(official_rows),
        "official_coverage_rate": len(exact_ids) / len(official_rows) if official_rows else 0.0,
        "mapping_evidence": {
            "level": "CONTENT_EXACT",
            "conditions": ["language equality", "normalized raw conflict marker containment", "normalized answer containment in resolved artifact"],
            "repository_identity_checked": False, "merge_identity_checked": False, "file_path_checked": False,
        },
        "raw_case_integrity": integrity,
        "raw_cases_path": str(raw_path.resolve()),
        "repository_summary_path": str(repo_path.resolve()),
    }
    _write_json(bridge_dir / "bridge_report.json", bridge_report)
    return {
        "bridge_report": bridge_report,
        "repository_summary_path": str(repo_path.resolve()),
        "canonical_merge_modeling_path": str(merge_path.resolve()),
        "conflict_block_relation_path": str(relation_path.resolve()),
        "merge_exclusion_ledger_path": str(exclusion_path.resolve()),
        "integrity_path": str((integrity_dir / "raw_case_integrity.json").resolve()),
        "repository_rows": len(repo_rows),
        "merge_rows": len(merge_rows),
        "eligible_merge_rows": sum(row["eligible_for_modeling"] for row in merge_rows),
        "clean_modeling_rows": sum(row["eligible_for_modeling"] and row["label"] == "CLEAN" for row in merge_rows),
        "conflict_modeling_rows": sum(row["eligible_for_modeling"] and row["label"] == "CONFLICT" for row in merge_rows),
        "raw_bridge_rows": sum(disposition_counts.values()),
    }


def repair_cohort(summary_path: Path, previous_cohort_path: Path, output_path: Path) -> dict[str, Any]:
    """Keep the v1 cohort fixed except for entries invalidated by C# mapping."""

    summaries = {str(row["repository_uid"]): row for row in _read_jsonl(summary_path)}
    previous = json.loads(Path(previous_cohort_path).read_text(encoding="utf-8"))
    previous_rows = list(previous.get("repositories", []))
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    used = set()
    for row in previous_rows:
        current = summaries.get(str(row["repository_uid"]), row)
        current_ecosystem = ecosystem_for_partition(current.get("partition_id", row.get("partition_id")))
        if current_ecosystem == "csharp" and row.get("ecosystem") == "c_cpp":
            removed.append(row)
            continue
        updated = dict(row)
        updated["ecosystem"] = current_ecosystem or row.get("ecosystem")
        updated["cohort_rank_digest"] = hashlib.sha256(f"{COHORT_SEED}|{updated['ecosystem']}|{updated['repository_uid']}".encode()).hexdigest()
        kept.append(updated)
        used.add(str(updated["repository_uid"]))
    candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for uid, row in summaries.items():
        ecosystem = ecosystem_for_partition(row.get("partition_id"))
        if ecosystem in ECOSYSTEMS and ecosystem == "c_cpp" and uid not in used:
            candidates[ecosystem].append(row)
    for values in candidates.values():
        values.sort(key=lambda row: (hashlib.sha256(f"{COHORT_SEED}|c_cpp|{row['repository_uid']}".encode()).hexdigest(), str(row["repository_uid"])))
    replacements: list[dict[str, Any]] = []
    for old in removed:
        pool = candidates["c_cpp"]
        if not pool:
            raise ValueError("INSUFFICIENT_ELIGIBLE_REPOSITORIES for c_cpp replacement")
        source = pool.pop(0)
        replacement = {
            **source,
            "ecosystem": "c_cpp", "split": old.get("split", "discovery"), "max_cases": previous.get("max_cases_per_repo", 8),
            "cohort_rank_digest": hashlib.sha256(f"{COHORT_SEED}|c_cpp|{source['repository_uid']}".encode()).hexdigest(),
        }
        replacements.append(replacement)
        used.add(str(source["repository_uid"]))
    rows = kept + replacements
    rows.sort(key=lambda row: (ECOSYSTEMS.index(row["ecosystem"]), row["split"], row["repository_uid"]))
    result = {
        "schema": "pact.mergebench-v2-pilot-cohort/2",
        "cohort_version": "pilot-cohort-v2",
        "seed": COHORT_SEED,
        "ecosystems": list(ECOSYSTEMS),
        "per_ecosystem": 8, "discovery_per_ecosystem": 6, "heldout_per_ecosystem": 2,
        "max_cases_per_repo": previous.get("max_cases_per_repo", 8),
        "source_cohort_v1": str(Path(previous_cohort_path).resolve()),
        "source_summary": str(Path(summary_path).resolve()),
        "repositories": rows,
    }
    _write_json(output_path, result)
    old_by_uid = {str(row["repository_uid"]): row for row in previous_rows}
    new_by_uid = {str(row["repository_uid"]): row for row in rows}
    diff_rows = []
    for uid in sorted(set(old_by_uid) | set(new_by_uid)):
        if uid in old_by_uid and uid in new_by_uid:
            continue
        old = old_by_uid.get(uid)
        new = new_by_uid.get(uid)
        diff_rows.append({
            "repository_uid": uid, "partition_id": (old or new).get("partition_id"),
            "old_ecosystem": old.get("ecosystem") if old else None, "new_ecosystem": new.get("ecosystem") if new else None,
            "old_split": old.get("split") if old else None, "new_split": new.get("split") if new else None,
            "old_ranking_digest": old.get("cohort_rank_digest") if old else None,
            "new_ranking_digest": new.get("cohort_rank_digest") if new else None,
            "change": "REMOVED_CSHARP_MISCLASSIFICATION" if old and not new else "REPLACEMENT_FOR_CSHARP_MISCLASSIFICATION",
            "reason": "explicit csharp ecosystem is outside the four-ecosystem pilot" if old else "same deterministic c_cpp digest ranking; preserved replaced split",
        })
    return {"cohort": result, "removed": removed, "replacements": replacements, "diff": diff_rows}


def _feature(status: str, value: float | int | None, reason: str, evidence: str, cutoff_verified: bool) -> dict[str, Any]:
    if status not in FEATURE_STATUSES:
        raise ValueError(status)
    return {"value": value, "status": status, "missing_reason": reason if value is None else None, "evidence_source": evidence, "cutoff_verified": cutoff_verified, "extractor_version": "standardization-v2/0.1.0"}


def build_feature_row(merge: Mapping[str, Any], enrichment: Mapping[str, Any]) -> dict[str, Any]:
    """Build a merge-level feature row; unsupported evidence is never zero-filled."""

    cochange = enrichment.get("cochange") or {}
    cochange_ok = bool(cochange.get("available")) and not bool(cochange.get("future_leakage"))
    cochange_feature = _feature("AVAILABLE" if cochange_ok else "MISSING_INPUT", math.log1p(float(cochange.get("frequency", 0))) if cochange_ok else None, "no pre-cutoff co-change evidence", "history_n50/cochange_features", cochange_ok)
    test = enrichment.get("test_discovery") or {}
    test_available = test.get("status") == "COMPLETE"
    features = {
        "direct_file_overlap_jaccard": _feature("MISSING_INPUT", None, "parent file footprints are not persisted in replay artifacts", "not_available_in_current_replay_artifact", False),
        "normalized_import_edge_crossings": _feature("UNSUPPORTED", None, "import extractor capability unavailable", "tree_sitter/ctags/clang capability report", False),
        "normalized_call_edge_crossings": _feature("UNSUPPORTED", None, "call extractor capability unavailable", "tree_sitter/ctags/clang capability report", False),
        "cochange_log1p": cochange_feature,
        "shared_test_jaccard": _feature("MISSING_INPUT", None, "parent-specific test footprints are not persisted", "test discovery only reports repository tree evidence", False),
        "verified_test_coverage_jaccard": _feature("NOT_RUN", None, "coverage experiment was not run", "coverage_evidence stage", False),
        "test_discovery_file_count": _feature("AVAILABLE", int(test.get("test_file_count", 0)), "", "git ls-tree at cutoff", True) if test_available else _feature("MISSING_INPUT", None, "test discovery evidence unavailable", "test_discovery stage", False),
        # Existing pilot resources were constructed from resolved content.
        # They remain useful audit outputs but are excluded from graph input.
        "ast_resource_count": _feature("LEAKAGE_REJECTED", None, "existing resource extractor used resolved post-merge content", "resources.jsonl", False),
    }
    return {
        "schema": "pact.mergebench-v2-graph-feature-table/2",
        "merge_id": merge.get("merge_id"), "repository_uid": merge.get("repository_uid"),
        "repository": merge.get("repository"), "partition_id": merge.get("partition_id"),
        "ecosystem": merge.get("ecosystem"), "split": merge.get("split", "NOT_IN_PILOT"),
        "merge_commit": merge.get("merge_commit"), "parent_1": merge.get("parent_1"), "parent_2": merge.get("parent_2"),
        "cutoff_commit": merge.get("cutoff_commit"), "cutoff_timestamp": merge.get("cutoff_timestamp"),
        "label": merge.get("label"), "replay_verified": merge.get("replay_verified"),
        "features": features,
        "leakage_audit_status": "PASS" if all(value["cutoff_verified"] or value["status"] in {"MISSING_INPUT", "UNSUPPORTED", "NOT_RUN", "LEAKAGE_REJECTED"} for value in features.values()) else "FAIL",
    }


def build_feature_table(modeling_path: Path, enrichment_dir: Path, cohort_path: Path, output_path: Path) -> dict[str, Any]:
    selected_to_merge: dict[str, str] = {}
    cochange: dict[str, dict[str, Any]] = defaultdict(lambda: {"frequency": 0, "available": False, "future_leakage": False})
    tests: dict[str, dict[str, Any]] = {}
    case_path = Path(enrichment_dir) / "case_enrichment.jsonl"
    if case_path.exists():
        for row in _read_jsonl(case_path):
            merge = {"repository_uid": row.get("repository_uid"), "merge_commit": row.get("merge_commit"), "parent_1": row.get("parent_1"), "parent_2": row.get("parent_2")}
            selected_to_merge[str(row.get("raw_case_id"))] = canonical_merge_id(merge)
    cochange_path = Path(enrichment_dir) / "cochange_features.jsonl"
    if cochange_path.exists():
        for row in _read_jsonl(cochange_path):
            target = selected_to_merge.get(str(row.get("case_id")))
            if not target:
                continue
            item = cochange[target]
            item["frequency"] += int(row.get("cochange_frequency", 0) or 0)
            item["available"] = True
            item["future_leakage"] = item["future_leakage"] or bool(row.get("future_leakage"))
    test_path = Path(enrichment_dir) / "test_discovery.jsonl"
    if test_path.exists():
        for row in _read_jsonl(test_path):
            target = selected_to_merge.get(str(row.get("raw_case_id")))
            if target:
                tests[target] = row
    cohort = json.loads(Path(cohort_path).read_text(encoding="utf-8"))
    splits = {str(row["repository_uid"]): row.get("split", "NOT_IN_PILOT") for row in cohort.get("repositories", [])}
    rows = []
    with Path(modeling_path).open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            merge = json.loads(line)
            if not merge.get("eligible_for_modeling"):
                continue
            merge["split"] = splits.get(str(merge.get("repository_uid")), "NOT_IN_PILOT")
            feature = build_feature_row(merge, {"cochange": cochange.get(str(merge.get("merge_id")), {}), "test_discovery": tests.get(str(merge.get("merge_id")), {})})
            rows.append(feature)
    _write_jsonl(output_path, rows)
    return {"schema": "pact.mergebench-v2-graph-feature-table/2", "rows": len(rows), "repositories": len({row["repository_uid"] for row in rows}), "path": str(Path(output_path).resolve())}


def build_feature_support_report(feature_path: Path, output_path: Path) -> dict[str, Any]:
    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    repository_sets: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for row in _read_jsonl(feature_path):
        key_base = (str(row.get("ecosystem")), str(row.get("split")), str(row.get("label")))
        for name, feature in (row.get("features") or {}).items():
            key = (name, key_base[0], key_base[1])
            group = groups.setdefault(key, {"feature": name, "ecosystem": key_base[0], "split": key_base[1], "eligible_merge_rows": 0, "available_count": 0, "status_counts": Counter(), "missing_reasons": Counter(), "labels": Counter()})
            group["eligible_merge_rows"] += 1
            group["available_count"] += int(feature.get("status") == "AVAILABLE")
            group["status_counts"][feature.get("status", "UNKNOWN")] += 1
            if feature.get("missing_reason"):
                group["missing_reasons"][feature["missing_reason"]] += 1
            group["labels"][str(row.get("label"))] += 1
            repository_sets[key].add(str(row.get("repository_uid")))
    result_rows = []
    for key, group in sorted(groups.items()):
        eligible = group["eligible_merge_rows"]
        result_rows.append({
            "schema": "pact.mergebench-v2-feature-support/2", "feature": group["feature"], "ecosystem": group["ecosystem"], "split": group["split"],
            "eligible_merge_rows": eligible, "available_count": group["available_count"], "available_rate": group["available_count"] / eligible if eligible else 0.0,
            "status_counts": dict(sorted(group["status_counts"].items())), "missing_reasons": dict(sorted(group["missing_reasons"].items())),
            "label_distribution": dict(sorted(group["labels"].items())), "repositories_contributing": len(repository_sets[key]),
            "not_ready_for_model_selection": group["available_count"] == 0,
        })
    _write_jsonl(output_path, result_rows)
    return {"schema": "pact.mergebench-v2-feature-support/2", "rows": len(result_rows), "path": str(Path(output_path).resolve()), "feature_statuses": sorted(FEATURE_STATUSES)}


def build_readiness_report(
    *, bridge: Mapping[str, Any], standardization: Mapping[str, Any], cohort: Mapping[str, Any], feature_rows: list[Mapping[str, Any]], integrity: Mapping[str, Any],
) -> dict[str, Any]:
    cohort_rows = list(cohort.get("repositories", []))
    uids = {str(row["repository_uid"]) for row in cohort_rows}
    discovery = {str(row["repository_uid"]) for row in cohort_rows if row.get("split") == "discovery"}
    heldout = {str(row["repository_uid"]) for row in cohort_rows if row.get("split") == "held_out"}
    clean = sum(row.get("label") == "CLEAN" for row in feature_rows)
    conflict = sum(row.get("label") == "CONFLICT" for row in feature_rows)
    gates = {
        "ECOSYSTEM_MAPPING_VALID": ("PASS" if all(row.get("ecosystem") in ECOSYSTEMS for row in cohort_rows) else "FAIL", "cohort v2 explicit mapping"),
        "COUNTER_SEMANTICS_VALID": ("PASS" if standardization.get("repository_rows") == len({str(row.get("repository_uid")) for row in _read_jsonl(Path(standardization["repository_summary_path"]))}) else "FAIL", "one v2 repository summary row per UID"),
        "BRIDGE_ACCOUNTING_VALID": ("PASS" if bridge.get("raw_cases", 0) == bridge.get("exact_verified", 0) + bridge.get("ambiguous", 0) + bridge.get("unresolved", 0) else "FAIL", "raw disposition conservation"),
        "MERGE_ID_UNIQUENESS_VALID": ("PASS" if len({str(row.get("merge_id")) for row in feature_rows}) == len(feature_rows) else "FAIL", "one eligible modeling row per merge identity"),
        "LABELS_PRESENT_CLEAN_AND_CONFLICT": ("PASS" if clean and conflict else "FAIL", f"CLEAN={clean}, CONFLICT={conflict}"),
        "DISCOVERY_HELDOUT_DISJOINT": ("PASS" if not discovery & heldout and len(discovery | heldout) == len(uids) else "FAIL", "repository-level cohort split"),
        "NO_POST_CUTOFF_FEATURES": ("PASS" if all(row.get("leakage_audit_status") == "PASS" for row in feature_rows) else "FAIL", "all feature rows pass explicit cutoff audit"),
        "MISSING_VALUES_MASKED": ("PASS" if all(all(feature.get("value") is not None or feature.get("status") in FEATURE_STATUSES for feature in (row.get("features") or {}).values()) for row in feature_rows) else "FAIL", "feature status/support masks"),
        "FEATURE_SUPPORT_REPORTED": ("PASS", "feature_support table emitted"),
        "HELDOUT_NOT_CONSUMED": ("PASS", "formula fitting and held-out evaluation not run"),
        "COVERAGE_FEATURE_STATUS_EXPLICIT": ("PASS", "coverage feature is NOT_RUN, not numeric zero"),
        "PARTIAL_CASES_AUDITED": ("PASS" if integrity.get("invalid", 0) == 0 else "FAIL", f"valid={integrity.get('valid', 0)}, uncertain={integrity.get('uncertain', 0)}, invalid={integrity.get('invalid', 0)}"),
    }
    status = "READY_FOR_DISCOVERY_FIT" if all(value[0] == "PASS" for value in gates.values()) else "BLOCKED"
    return {"schema": "pact.mergebench-v2-pilot-readiness/2", "status": status, "gates": {key: {"status": value[0], "evidence": value[1], "next_action": "none" if value[0] == "PASS" else "repair before discovery fit"} for key, value in gates.items()}, "heldout_evaluation": "NOT_READY_FOR_HELDOUT_EVALUATION", "preparation_status": "PREPARATION_COMPLETE"}


def _file_manifest(path: Path, *, kind: str, batch: str = "target800") -> dict[str, Any]:
    return {"path": str(path.resolve()), "artifact_type": kind, "sha256": _sha256_file(path), "size_bytes": path.stat().st_size, "batch": batch}


def run_standardization(
    freeze_path: Path,
    artifact_root: Path,
    official_source_path: Path,
    previous_cohort_path: Path,
    output_dir: Path,
    *,
    selections: Mapping[int, Path] | None = None,
    run_enrichment: bool = True,
    git_root: Path | None = None,
) -> dict[str, Any]:
    """Run all v2 derived transformations under one explicit output root."""

    import pyarrow.parquet as pq
    from .pilot_execute import run_pilot

    output_dir = Path(output_dir).resolve()
    for name in ("schema", "cohort", "bridge", "distribution", "modeling", "feature_support", "integrity", "readiness"):
        (output_dir / name).mkdir(parents=True, exist_ok=True)
    official_rows = [dict(row) for row in pq.read_table(Path(official_source_path).resolve()).to_pylist()]
    standardized = standardize_replay_artifacts(Path(freeze_path).resolve(), Path(artifact_root).resolve(), official_rows, output_dir, official_source_path=Path(official_source_path).resolve())
    cohort_result = repair_cohort(Path(standardized["repository_summary_path"]), Path(previous_cohort_path).resolve(), output_dir / "cohort" / "pilot_cohort_v2.json")
    _write_json(output_dir / "cohort" / "cohort_diff.json", cohort_result["diff"])
    enrichment_dir = output_dir / "enrichment_target32_v2"
    if run_enrichment:
        enrichment_result = run_pilot(Path(standardized["bridge_report"]["raw_cases_path"]), output_dir / "cohort" / "pilot_cohort_v2.json", enrichment_dir, git_root=git_root)
        manifest_path = enrichment_dir / "enrichment_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["schema"] = "pact.mergebench-v2-pilot-enrichment-manifest/2"
        manifest["standardization_version"] = STANDARDIZATION_VERSION
        manifest["execution_status"] = "PREPARATION_COMPLETE"
        manifest["heldout_consumed"] = False
        _write_json(manifest_path, manifest)
    else:
        enrichment_result = {"selected_cases": 0, "processed_cases": 0, "valid_cases": 0}
    feature_result = build_feature_table(Path(standardized["canonical_merge_modeling_path"]), enrichment_dir, output_dir / "cohort" / "pilot_cohort_v2.json", output_dir / "feature_support" / "graph_feature_table.jsonl")
    support_result = build_feature_support_report(output_dir / "feature_support" / "graph_feature_table.jsonl", output_dir / "feature_support" / "feature_support.jsonl")
    integrity = json.loads(Path(standardized["integrity_path"]).read_text(encoding="utf-8"))
    readiness = build_readiness_report(bridge=standardized["bridge_report"], standardization=standardized, cohort=cohort_result["cohort"], feature_rows=_read_jsonl(output_dir / "feature_support" / "graph_feature_table.jsonl"), integrity=integrity)
    _write_json(output_dir / "readiness" / "pilot_readiness.json", readiness)
    if selections:
        coverage = analyze_summary(Path(standardized["repository_summary_path"]), selections, bootstrap_seed=800, bootstrap_replicates=500)
        coverage["schema"] = "pact.mergebench-v2-raw-case-distribution/2"
        coverage["artifact_note"] = "This artifact measures replayed raw-conflict-case distribution. It does not contain test coverage evidence."
        write_coverage_report(coverage, output_dir / "distribution" / "raw_case_distribution_target100_800_v2.json")
    else:
        coverage = None
    schema = {
        "standardization_version": STANDARDIZATION_VERSION,
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "raw_case_unit": "one object in replay artifact blocks[]",
        "merge_modeling_unit": "one unique repository_uid+merge_commit+parent_1+parent_2",
        "replay_verified_block_unit": "raw block with blocks[].replay_verified=true",
        "official_exact_unique_unit": "unique official case_id appearing in EXACT_VERIFIED raw mappings only",
        "delay_semantics": {"q": "max(0,k/C-1)", "incremental": "d_incremental_r(k)=alpha_r*q+beta_r*q^2", "total": "d_total_r(k)=d_baseline_r+d_incremental_r(k)", "fit_status": "NOT_FIT_CONTROLLED_WORKLOAD_UNAVAILABLE"},
        "feature_statuses": sorted(FEATURE_STATUSES),
    }
    _write_json(output_dir / "schema" / "standardization_schema.json", schema)
    distribution_path = output_dir / "distribution" / "raw_case_distribution_target100_800_v2.json"
    report_md = f"""# Merge-Bench offline pilot standardization v2

This report is generated from immutable PACT replay artifacts.  It describes
derived semantics only; frozen production artifacts and the official source
were not modified.

## Inputs and identity

- Freeze: `{Path(freeze_path).resolve()}`
- Freeze SHA-256: `{_sha256_file(Path(freeze_path))}`
- Official source: `{Path(official_source_path).resolve()}`
- Official source SHA-256: `{_sha256_file(Path(official_source_path))}`
- Standardization/pipeline/schema: `{STANDARDIZATION_VERSION}` / `{PIPELINE_VERSION}` / `{SCHEMA_VERSION}`

## Normalized counts

- Repository summaries: **{standardized['repository_rows']}**
- Raw conflict blocks/cases: **{standardized['bridge_report']['raw_cases']}**
- Exact raw dispositions: **{standardized['bridge_report']['exact_verified']}**
- Ambiguous raw dispositions: **{standardized['bridge_report']['ambiguous']}**
- Unresolved raw dispositions: **{standardized['bridge_report']['unresolved']}**
- Exact unique official IDs: **{standardized['bridge_report']['exact_unique_official_case_ids']}**
- Ambiguous-only official IDs: **{standardized['bridge_report']['ambiguous_only_official_case_ids']}**
- Official IDs seen in exact-or-ambiguous candidates: **{standardized['bridge_report']['official_ids_seen_in_any_candidate']}**
- Eligible official source IDs: **{standardized['bridge_report']['official_source_eligible_case_ids']}**
- Exact official coverage: **{standardized['bridge_report']['official_coverage_rate']:.6%}**
- Canonical merge rows eligible for modeling: **{standardized['eligible_merge_rows']}** (CLEAN={standardized['clean_modeling_rows']}, CONFLICT={standardized['conflict_modeling_rows']})
- Raw-case integrity: valid={integrity['valid']}, uncertain={integrity['uncertain']}, invalid={integrity['invalid']}

`official_ids_seen_in_any_candidate` is the union that explains why the
historical value 277 could exceed the 263 exact raw dispositions.  It is not
called a verified-match count in v2.

## Cohort and feature semantics

The cohort v2 mapping is explicit: c/cpp→c_cpp, csharp→csharp (and C# is
excluded from the four-ecosystem pilot).  C# correction rows removed from the
v1 cohort: **{len(cohort_result['removed'])}**; deterministic replacements:
**{len(cohort_result['replacements'])}**.

The raw-case distribution artifact is named
`raw_case_distribution_target100_800_v2.json`; it measures replayed
raw-conflict-case distribution and **does not contain test coverage evidence**.

Graph features are merge-level and carry a value/status/evidence/cutoff mask.
Coverage evidence is `NOT_RUN`; resolved-content-derived resources are
`LEAKAGE_REJECTED`; missing/unsupported evidence is never numeric zero.

## Readiness and intentionally unrun work

- Readiness status: **{readiness['status']}**
- Enrichment preparation: **{enrichment_result.get('processed_cases', 0)}** selected cases processed; coverage execution is not run.
- Delay-model fitting: **NOT_RUN**.  The documented quantity is incremental contention delay `d_incremental_r(k)=alpha_r*q+beta_r*q^2`, with total delay including a baseline.
- Still unrun: real test-coverage experiment, controlled delay workloads, graph-formula fitting, and held-out evaluation.

The canonical modeling table excludes failed merge outcomes and has one row
per `repository_uid + merge_commit + parent_1 + parent_2`; conflict blocks are
linked through a separate relation table.
"""
    report_path = output_dir / "STANDARDIZATION_REPORT.md"
    report_path.write_text(report_md, encoding="utf-8", newline="\n")
    reports = [
        _file_manifest(output_dir / "schema" / "standardization_schema.json", kind="schema"),
        _file_manifest(output_dir / "cohort" / "pilot_cohort_v2.json", kind="cohort_v2"),
        _file_manifest(output_dir / "cohort" / "cohort_diff.json", kind="cohort_diff"),
        _file_manifest(output_dir / "bridge" / "bridge_report.json", kind="bridge_report"),
        _file_manifest(Path(standardized["bridge_report"]["raw_cases_path"]), kind="raw_case_bridge"),
        _file_manifest(Path(standardized["repository_summary_path"]), kind="repository_summary"),
        _file_manifest(Path(standardized["canonical_merge_modeling_path"]), kind="canonical_merge_modeling"),
        _file_manifest(Path(standardized["conflict_block_relation_path"]), kind="conflict_block_relation"),
        _file_manifest(Path(standardized["merge_exclusion_ledger_path"]), kind="merge_exclusion_ledger"),
        _file_manifest(Path(standardized["integrity_path"]), kind="raw_case_integrity"),
        _file_manifest(output_dir / "feature_support" / "graph_feature_table.jsonl", kind="graph_feature_table"),
        _file_manifest(output_dir / "feature_support" / "feature_support.jsonl", kind="feature_support"),
        _file_manifest(output_dir / "readiness" / "pilot_readiness.json", kind="readiness"),
    ]
    if distribution_path.is_file():
        reports.append(_file_manifest(distribution_path, kind="raw_case_distribution"))
    enrichment_manifest = enrichment_dir / "enrichment_manifest.json"
    if enrichment_manifest.is_file():
        reports.append(_file_manifest(enrichment_manifest, kind="enrichment_manifest"))
    reports.append(_file_manifest(report_path, kind="standardization_report"))
    migration = {
        "schema": "pact.mergebench-v2-standardization-migration/2",
        "generator_version": PIPELINE_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "transformation_reason": "correct ecosystem, replay counters, official bridge accounting, raw distribution naming, merge modeling, feature support and leakage status",
        "rows_changed": True,
        "inputs": [_file_manifest(Path(freeze_path), kind="frozen_replay_input"), _file_manifest(Path(official_source_path), kind="official_source"), _file_manifest(Path(previous_cohort_path), kind="cohort_v1")],
        "outputs": reports,
        "frozen_production_artifacts_modified": False,
    }
    _write_json(output_dir / "migration_manifest.json", migration)
    report = {
        "schema": "pact.mergebench-v2-standardization-report/2",
        "status": readiness["status"], "bridge": standardized, "cohort_diff": {"removed": len(cohort_result["removed"]), "replacements": len(cohort_result["replacements"])},
        "enrichment": enrichment_result, "feature_table": feature_result, "feature_support": support_result, "readiness": readiness,
        "coverage_distribution": coverage,
        "official_mapping": {key: standardized["bridge_report"].get(key) for key in ("exact_verified", "ambiguous", "unresolved", "exact_unique_official_case_ids", "ambiguous_only_official_case_ids", "official_source_eligible_case_ids", "official_coverage_rate")},
        "graph_formula_fitting": "NOT_RUN", "delay_workload_fitting": "NOT_RUN", "heldout_evaluation": "NOT_RUN",
    }
    _write_json(output_dir / "standardization_summary.json", report)
    return report
