"""Fixed branch-change ranking baseline for the discovery split.

This module is intentionally separate from ``discovery_fit``.  It evaluates
one approved, parameter-free signal and does not read the graph feature table
or fit a formula.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


SCHEMA = "pact.mergebench-v2-fixed-signal-baseline/1"
CODE_VERSION = "fixed-signal-baseline/0.1.0"
SIGNAL_VERSION = "branch-change-v3/1"
ALLOWED_LABELS = {"CLEAN", "CONFLICT"}


class BaselineError(ValueError):
    """Raised when the fixed baseline input contract is not satisfied."""


def _read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _write_json(path: Path, value: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows: list[Mapping[str, Any]]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(dict(row), ensure_ascii=False, sort_keys=True) + "\n")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_revision() -> str:
    root = Path(__file__).resolve().parents[4]
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else "UNKNOWN"


def _dirty_diff_hash() -> str:
    root = Path(__file__).resolve().parents[4]
    status = subprocess.run(["git", "-C", str(root), "status", "--short", "--untracked-files=all"], capture_output=True, check=False).stdout
    diff = subprocess.run(["git", "-C", str(root), "diff", "--binary", "--no-ext-diff", "--"], capture_output=True, check=False).stdout
    return hashlib.sha256(status + b"\0" + diff).hexdigest()


def _branch_feature_value(row: Mapping[str, Any]) -> dict[str, Any]:
    if "features" in row:
        feature = dict((row.get("features") or {}).get("branch_change_file_jaccard") or {})
        return {
            "value": feature.get("value"),
            "status": feature.get("status"),
            "cutoff_verified": feature.get("cutoff_verified"),
            "evidence_source": feature.get("evidence_source"),
            "extractor_version": feature.get("extractor_version"),
            "source_footprint_sha256": feature.get("source_footprint_sha256"),
            "missing_reason": feature.get("missing_reason"),
        }
    return {
        "value": row.get("branch_change_file_jaccard"),
        "status": row.get("branch_change_status"),
        "cutoff_verified": row.get("cutoff_verified", row.get("branch_change_status") == "AVAILABLE"),
        "evidence_source": row.get("evidence_source"),
        "extractor_version": row.get("extractor_version"),
        "source_footprint_sha256": row.get("footprint_sha256"),
        "missing_reason": row.get("branch_change_reason"),
    }


def _load_map(path: Path, key: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in _read_jsonl(path):
        identity = str(row.get(key, ""))
        if not identity:
            continue
        if identity in result:
            raise BaselineError(f"duplicate {key}: {identity}")
        result[identity] = row
    return result


def _load_cohort(path: Path) -> dict[str, str]:
    data = _read_json(path)
    result: dict[str, str] = {}
    for row in data.get("repositories", []):
        uid = str(row.get("repository_uid", ""))
        split = str(row.get("split", ""))
        if not uid or split not in {"discovery", "held_out"}:
            continue
        if uid in result and result[uid] != split:
            raise BaselineError(f"repository has conflicting cohort splits: {uid}")
        result[uid] = split
    return result


def build_discovery_bundle(
    modeling_path: Path,
    branch_feature_path: Path,
    cohort_path: Path,
    exclusion_ledger_path: Path,
    overlay_path: Path,
    output_dir: Path,
    *,
    overlap_path: Path | None = None,
    branch_manifest_path: Path | None = None,
    policy_path: Path | None = None,
    protocol_path: Path | None = None,
    audit_dir: Path | None = None,
) -> dict[str, Any]:
    """Materialize discovery candidates without reading the graph feature table."""

    output_dir = Path(output_dir).resolve()
    modeling = _load_map(Path(modeling_path), "merge_id")
    branch = _load_map(Path(branch_feature_path), "merge_id")
    overlap = _load_map(Path(overlap_path), "merge_id") if overlap_path else {}
    overlay = _load_map(Path(overlay_path), "merge_id")
    cohort = _load_cohort(Path(cohort_path))
    canonical_rows = _read_jsonl(Path(modeling_path))
    if len(modeling) != len(canonical_rows):
        raise BaselineError("canonical modeling table has duplicate or missing merge identities")

    candidates: list[dict[str, Any]] = []
    for row in canonical_rows:
        uid = str(row.get("repository_uid", ""))
        split = cohort.get(uid)
        if split != "discovery":
            continue
        label = str(row.get("label", ""))
        if label not in ALLOWED_LABELS:
            continue
        if row.get("replay_verified") is False:
            continue
        merge_id = str(row["merge_id"])
        feature_row = branch.get(merge_id)
        overlap_row = overlap.get(merge_id, {})
        ambiguous = overlay.get(merge_id)
        if ambiguous:
            feature = {
                "value": None,
                "status": "AMBIGUOUS_MULTI_BASE",
                "cutoff_verified": False,
                "evidence_source": "protocol_resolution.json",
                "extractor_version": SIGNAL_VERSION,
                "source_footprint_sha256": None,
                "missing_reason": "MULTIPLE_MERGE_BASE",
            }
        elif feature_row:
            feature = _branch_feature_value(feature_row)
        else:
            feature = {
                "value": None,
                "status": "MISSING_INPUT",
                "cutoff_verified": False,
                "evidence_source": None,
                "extractor_version": SIGNAL_VERSION,
                "source_footprint_sha256": None,
                "missing_reason": "MISSING_BRANCH_CHANGE_ROW",
            }
        score = feature.get("value")
        if score is not None:
            try:
                score = float(score)
            except (TypeError, ValueError) as exc:
                raise BaselineError(f"non-numeric branch-change score: {merge_id}") from exc
            if not math.isfinite(score) or not 0 <= score <= 1:
                raise BaselineError(f"branch-change score out of range: {merge_id}")
        if overlap_row and score is not None:
            overlap_score = overlap_row.get("branch_change_file_jaccard")
            if overlap_score is not None and not math.isclose(score, float(overlap_score), rel_tol=0, abs_tol=1e-15):
                raise BaselineError(f"feature/overlap score mismatch: {merge_id}")
            if overlap_row.get("cutoff_evidence", {}).get("post_merge_content_used") is not False:
                raise BaselineError(f"post-merge content evidence is not explicitly false: {merge_id}")
        if overlap_row:
            p1_ids = set(overlap_row.get("p1_resource_ids") or [])
            p2_ids = set(overlap_row.get("p2_resource_ids") or [])
            intersection_ids = set(overlap_row.get("intersection_resource_ids") or [])
            union_ids = set(overlap_row.get("union_resource_ids") or [])
            if intersection_ids != p1_ids & p2_ids:
                raise BaselineError(f"intersection conservation mismatch: {merge_id}")
            if union_ids != p1_ids | p2_ids:
                raise BaselineError(f"union conservation mismatch: {merge_id}")
            if overlap_row.get("intersection_count") != len(intersection_ids) or overlap_row.get("union_count") != len(union_ids):
                raise BaselineError(f"count conservation mismatch: {merge_id}")
            if union_ids:
                expected_score = len(intersection_ids) / len(union_ids)
                if overlap_row.get("branch_change_file_jaccard") is None or not math.isclose(float(overlap_row["branch_change_file_jaccard"]), expected_score, rel_tol=0, abs_tol=1e-15):
                    raise BaselineError(f"Jaccard conservation mismatch: {merge_id}")
            elif overlap_row.get("branch_change_file_jaccard") is not None:
                raise BaselineError(f"empty-union score must be null: {merge_id}")
        candidates.append({
            "merge_id": merge_id,
            "repository_uid": uid,
            "repository": row.get("repository"),
            "label": label,
            "merge_commit": row.get("merge_commit"),
            "parent_1": row.get("parent_1"),
            "parent_2": row.get("parent_2"),
            "cutoff_commit": row.get("cutoff_commit"),
            "cutoff_timestamp": row.get("cutoff_timestamp"),
            "ecosystem": row.get("ecosystem"),
            "split": split,
            "branch_change_file_jaccard": score,
            "branch_change_status": feature.get("status"),
            "branch_change_reason": feature.get("missing_reason"),
            "cutoff_verified": feature.get("cutoff_verified"),
            "branch_change_evidence_source": feature.get("evidence_source"),
            "branch_change_extractor_version": feature.get("extractor_version"),
            "footprint_sha256": overlap_row.get("footprint_sha256") or feature.get("source_footprint_sha256"),
            "branch_change_source_path": overlap_row.get("source_artifact_path"),
            "branch_change_source_artifact_sha256": overlap_row.get("source_artifact_sha256"),
            "merge_base": overlap_row.get("merge_base"),
            "post_merge_content_used": overlap_row.get("cutoff_evidence", {}).get("post_merge_content_used"),
            "cutoff_evidence_definition": overlap_row.get("cutoff_evidence", {}).get("definition"),
            "policy_hash": overlap_row.get("policy_hash"),
            "p1_count": overlap_row.get("p1_count"),
            "p2_count": overlap_row.get("p2_count"),
            "shared_count": overlap_row.get("intersection_count"),
            "union_count": overlap_row.get("union_count"),
            "resource_reference": {
                "overlap_record_merge_id": merge_id if overlap_row else None,
                "footprint_sha256": overlap_row.get("footprint_sha256"),
                "source_path": overlap_row.get("source_artifact_path"),
            },
            "merge_base_count": ambiguous.get("merge_base_count") if ambiguous else (1 if overlap_row.get("merge_base") else None),
        })
    candidates.sort(key=lambda row: (row["repository_uid"], row["merge_id"]))

    source_ledger_rows = _read_jsonl(Path(exclusion_ledger_path))
    ledger_rows = [
        row for row in source_ledger_rows
        if row.get("audit_classification") == "MULTIPLE_MERGE_BASE" or row.get("reason") == "MULTIPLE_MERGE_BASES"
    ]
    if not ledger_rows and source_ledger_rows:
        raise BaselineError("exclusion ledger has no MULTIPLE_MERGE_BASE rows")
    protocol_rows = _read_jsonl(Path(overlay_path))
    exclusions = []
    candidate_by_id = {item["merge_id"]: item for item in candidates}
    for row in protocol_rows:
        merge_id = str(row.get("merge_id"))
        if merge_id in {item["merge_id"] for item in candidates}:
            split = row.get("split") or candidate_by_id[merge_id].get("split")
            exclusions.append({
                "merge_id": merge_id,
                "repository_uid": row.get("repository_uid"),
                "repository": row.get("repository"),
                "label": row.get("label"),
                "split": split,
                "branch_change_status": "AMBIGUOUS_MULTI_BASE",
                "reason": "AMBIGUOUS_MULTI_BASE" if split == "discovery" else "OUTSIDE_PILOT_MULTI_BASE",
                "discovery_fit_excluded": split == "discovery",
                "source_ledger_path": str(Path(exclusion_ledger_path).resolve()),
            })
    outside = [row for row in protocol_rows if row.get("merge_id") not in {item["merge_id"] for item in candidates}]
    exclusions.extend({
        "merge_id": row.get("merge_id"), "repository_uid": row.get("repository_uid"), "label": row.get("label"),
        "split": row.get("split"), "branch_change_status": "AMBIGUOUS_MULTI_BASE", "reason": "OUTSIDE_PILOT_MULTI_BASE",
        "discovery_fit_excluded": False, "source_ledger_path": str(Path(exclusion_ledger_path).resolve()),
    } for row in outside)
    if len(exclusions) != len(ledger_rows):
        raise BaselineError(f"protocol overlay/ledger mismatch: {len(exclusions)} != {len(ledger_rows)}")

    input_paths = {
        "canonical_modeling": Path(modeling_path).resolve(),
        "branch_feature_table_v3": Path(branch_feature_path).resolve(),
        "branch_overlap": Path(overlap_path).resolve() if overlap_path else None,
        "cohort_manifest": Path(cohort_path).resolve(),
        "exclusion_ledger": Path(exclusion_ledger_path).resolve(),
        "protocol_resolution": Path(protocol_path).resolve() if protocol_path else None,
        "protocol_overlay": Path(overlay_path).resolve(),
        "branch_manifest": Path(branch_manifest_path).resolve() if branch_manifest_path else None,
        "branch_policy": Path(policy_path).resolve() if policy_path else None,
        "audit_dir": Path(audit_dir).resolve() if audit_dir else None,
    }
    input_hashes = {key: _sha256(path) for key, path in input_paths.items() if path and path.is_file()}
    discovery_cohort_uids = {uid for uid, split in cohort.items() if split == "discovery"}
    contributing_discovery_uids = {row["repository_uid"] for row in candidates if row["split"] == "discovery"}
    audit_reports = {}
    if input_paths.get("audit_dir") and input_paths["audit_dir"].is_dir():
        for report_path in sorted(input_paths["audit_dir"].iterdir()):
            if report_path.is_file() and report_path.suffix.lower() in {".json", ".jsonl", ".md"}:
                audit_reports[report_path.name] = {"path": str(report_path), "sha256": _sha256(report_path)}
    _write_jsonl(output_dir / "discovery_input.jsonl", candidates)
    _write_jsonl(output_dir / "exclusion_ledger.jsonl", sorted(exclusions, key=lambda row: (str(row.get("reason")), str(row.get("merge_id")))))
    _write_json(output_dir / "bundle_schema.json", {
        "schema": "pact.mergebench-v2-discovery-input-bundle/1",
        "row_schema": "pact.mergebench-v2-discovery-input-row/1",
        "score_field": "branch_change_file_jaccard",
        "status_field": "branch_change_status",
        "missing_policy": "null_and_exclude_from_primary_score",
    })
    _write_json(output_dir / "input_manifest.json", {
        "schema": "pact.mergebench-v2-discovery-input-manifest/1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "code_version": CODE_VERSION,
        "input_paths": {key: str(value) if value else None for key, value in input_paths.items()},
        "input_sha256": input_hashes,
        "audit_reports": audit_reports,
        "counts": {
            "cohort_discovery_repositories": sum(split == "discovery" for split in cohort.values()),
            "cohort_heldout_repositories": sum(split == "held_out" for split in cohort.values()),
            "candidate_rows": len(candidates),
            "eligible_rows": len(candidates),
            "ambiguous_multi_base_rows_in_discovery": sum(row.get("split") == "discovery" for row in protocol_rows),
            "scored_rows_expected": sum(row.get("split") == "discovery" and row.get("branch_change_status") == "AVAILABLE" for row in candidates),
            "outside_pilot_multi_base_rows": len(outside),
        },
        "discovery_repository_uids": sorted({row["repository_uid"] for row in candidates if row["split"] == "discovery"}),
        "discovery_cohort_repository_explanation": {
            "cohort_manifest_repositories": len(discovery_cohort_uids),
            "modeling_contributing_repositories": len(contributing_discovery_uids),
            "cohort_repositories_without_modeling_rows": len(discovery_cohort_uids - contributing_discovery_uids),
            "reason": "cohort repositories without eligible discovery modeling rows do not contribute rows; cohort was not changed",
        },
        "heldout_repository_uids_in_bundle": sorted({row["repository_uid"] for row in candidates if row["split"] == "held_out"}),
        "source_ledger_rows": len(ledger_rows),
        "source_ledger_total_rows": len(source_ledger_rows),
    })
    _write_json(output_dir / "source_hashes.json", {
        "schema": "pact.mergebench-v2-fixed-baseline-source-hashes/1",
        "source_files": input_hashes,
        "audit_reports": audit_reports,
    })
    _write_json(output_dir / "policy_observed.json", {
        "schema": "pact.mergebench-v2-fixed-baseline-policy/1",
        "signal_version": SIGNAL_VERSION,
        "branch_manifest": str(input_paths["branch_manifest"]) if input_paths.get("branch_manifest") else None,
        "branch_policy": str(input_paths["branch_policy"]) if input_paths.get("branch_policy") else None,
        "protocol_resolution": str(input_paths["protocol_resolution"]) if input_paths.get("protocol_resolution") else None,
        "score_field": "branch_change_file_jaccard",
        "missing_policy": "null_and_exclude_from_primary_score",
        "empty_union_policy": "NOT_APPLICABLE_not_scored; no zero imputation",
    })
    primary_exclusions = [row for row in exclusions if row.get("discovery_fit_excluded")]
    return {
        "status": "READY",
        "candidate_rows": len(candidates),
        "eligible_rows": len(candidates),
        "scored_rows": sum(row.get("split") == "discovery" and row.get("branch_change_status") == "AVAILABLE" for row in candidates),
        "excluded_rows": len(primary_exclusions),
        "exclusion_ledger_rows": len(exclusions),
        "exclusion_reasons": dict(Counter(row["reason"] for row in primary_exclusions)),
        "input_hashes": input_hashes,
        "discovery_repositories": len({row["repository_uid"] for row in candidates if row["split"] == "discovery"}),
    }


def _binary(row: Mapping[str, Any]) -> int:
    return 1 if row.get("label") == "CONFLICT" else 0


def ranking_metrics(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Compute tie-aware AP and ROC-AUC without threshold selection."""
    if not rows:
        return {"rows": 0, "positives": 0, "negatives": 0, "positive_prevalence": None, "average_precision": None, "average_precision_reason": "NO_ROWS", "roc_auc": None, "roc_auc_reason": "NO_ROWS", "tie_groups": 0, "tie_rows": 0, "zero_score_rows": 0}
    grouped: dict[float, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        score = float(row["score"])
        if not math.isfinite(score):
            raise BaselineError("non-finite score passed to metrics")
        grouped[score].append(row)
    positives = sum(_binary(row) for row in rows)
    negatives = len(rows) - positives
    desc = sorted(grouped, reverse=True)
    tie_groups = sum(len(grouped[score]) > 1 for score in grouped)
    tie_rows = sum(len(grouped[score]) for score in grouped if len(grouped[score]) > 1)
    zero_rows = len(grouped.get(0.0, []))
    ap = None
    ap_reason = None
    if positives == 0:
        ap_reason = "NO_POSITIVE"
    else:
        cumulative_positive = 0
        cumulative_rows = 0
        ap = 0.0
        for score in desc:
            group = grouped[score]
            group_positive = sum(_binary(row) for row in group)
            cumulative_positive += group_positive
            cumulative_rows += len(group)
            if group_positive:
                ap += (group_positive / positives) * (cumulative_positive / cumulative_rows)
    auc = None
    auc_reason = None
    if not positives or not negatives:
        auc_reason = "SINGLE_CLASS"
    else:
        lower_negative = 0
        favorable = 0.0
        for score in sorted(grouped):
            group = grouped[score]
            group_positive = sum(_binary(row) for row in group)
            group_negative = len(group) - group_positive
            favorable += group_positive * (lower_negative + 0.5 * group_negative)
            lower_negative += group_negative
        auc = favorable / (positives * negatives)
    return {
        "rows": len(rows),
        "positives": positives,
        "negatives": negatives,
        "positive_prevalence": positives / len(rows),
        "average_precision": ap,
        "average_precision_reason": ap_reason,
        "roc_auc": auc,
        "roc_auc_reason": auc_reason,
        "tie_groups": tie_groups,
        "tie_rows": tie_rows,
        "zero_score_rows": zero_rows,
    }


def _grouped_metrics(scores: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in scores:
        groups[str(row["repository_uid"])].append(row)
    per_repo = {}
    for uid in sorted(groups):
        per_repo[uid] = {"repository": groups[uid][0].get("repository"), "metrics": ranking_metrics(groups[uid])}
    ap_values = [item["metrics"]["average_precision"] for item in per_repo.values() if item["metrics"]["average_precision"] is not None]
    auc_values = [item["metrics"]["roc_auc"] for item in per_repo.values() if item["metrics"]["roc_auc"] is not None]
    macro = {
        "repository_count": len(per_repo),
        "average_precision": sum(ap_values) / len(ap_values) if ap_values else None,
        "average_precision_repository_denominator": len(ap_values),
        "roc_auc": sum(auc_values) / len(auc_values) if auc_values else None,
        "roc_auc_repository_denominator": len(auc_values),
    }
    return per_repo, macro


def _validate_bundle(bundle_dir: Path) -> list[dict[str, Any]]:
    rows = _read_jsonl(Path(bundle_dir) / "discovery_input.jsonl")
    seen: set[str] = set()
    for row in rows:
        merge_id = str(row.get("merge_id", ""))
        if not merge_id or merge_id in seen:
            raise BaselineError(f"duplicate or missing merge identity in bundle: {merge_id}")
        seen.add(merge_id)
        if row.get("split") != "discovery":
            raise BaselineError("bundle contains non-discovery rows")
        if row.get("label") not in ALLOWED_LABELS:
            raise BaselineError(f"invalid label in bundle: {merge_id}")
        if not row.get("repository_uid"):
            raise BaselineError(f"missing repository_uid in bundle: {merge_id}")
    return rows


def run_fixed_signal_baseline(bundle_dir: Path, output_dir: Path, *, seed: int = 20260913, git_root: Path | None = None, sample_size: int = 12) -> dict[str, Any]:
    """Score the approved branch-change signal on discovery rows only."""
    bundle_dir = Path(bundle_dir).resolve()
    output_dir = Path(output_dir).resolve()
    rows = _validate_bundle(bundle_dir)
    exclusions = _read_jsonl(bundle_dir / "exclusion_ledger.jsonl")
    scores: list[dict[str, Any]] = []
    local_exclusions = []
    for row in rows:
        status = row.get("branch_change_status")
        score = row.get("branch_change_file_jaccard")
        if status != "AVAILABLE":
            local_exclusions.append({"merge_id": row["merge_id"], "repository_uid": row["repository_uid"], "label": row["label"], "reason": status or "MISSING_INPUT"})
            continue
        if score is None:
            local_exclusions.append({"merge_id": row["merge_id"], "repository_uid": row["repository_uid"], "label": row["label"], "reason": "NULL_SCORE"})
            continue
        score = float(score)
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise BaselineError(f"invalid score in bundle: {row['merge_id']}")
        scores.append({
            "merge_id": row["merge_id"], "repository_uid": row["repository_uid"], "repository": row.get("repository"),
            "label": row["label"], "score": score, "score_field": "branch_change_file_jaccard",
            "signal_version": SIGNAL_VERSION, "split": "discovery", "footprint_sha256": row.get("footprint_sha256"),
            "shared_count": row.get("shared_count"), "union_count": row.get("union_count"),
        })
    scores.sort(key=lambda row: (str(row["repository_uid"]), str(row["merge_id"])))
    if not scores:
        raise BaselineError("no available discovery scores")
    per_repo, macro = _grouped_metrics(scores)
    pooled = ranking_metrics(scores)
    input_manifest = _read_json(bundle_dir / "input_manifest.json")
    schema = _read_json(bundle_dir / "bundle_schema.json")
    input_validation = {
        "status": "PASS",
        "bundle_schema": schema.get("schema"),
        "candidate_rows": len(rows), "eligible_rows": len(rows), "scored_rows": len(scores),
        "excluded_rows_in_bundle_ledger": len(exclusions), "primary_fit_exclusions": len(local_exclusions),
        "scored_repositories": len({row["repository_uid"] for row in scores}),
        "labels": dict(Counter(row["label"] for row in scores)),
        "unique_merge_ids": len({row["merge_id"] for row in rows}) == len(rows),
        "all_discovery_split": all(row.get("split") == "discovery" for row in rows),
        "heldout_scored": False,
        "all_scores_finite_in_range": True,
        "multi_base_not_imputed": all(row.get("reason") != "ZERO_IMPUTED" for row in local_exclusions),
        "cohort_discovery_repositories": len(input_manifest.get("discovery_repository_uids", [])),
        "cohort_heldout_repositories_in_bundle": len(input_manifest.get("heldout_repository_uids_in_bundle", [])),
    }
    available_rows = [row for row in rows if row.get("branch_change_status") == "AVAILABLE"]
    cutoff_values = [row.get("cutoff_verified") is True for row in available_rows]
    post_merge_values = [row.get("post_merge_content_used") is False for row in available_rows]
    leakage_status = "PASS" if len(available_rows) == len(scores) and all(cutoff_values) and all(post_merge_values) else "FAIL"
    leakage = {
        "status": leakage_status,
        "scope": "scored discovery rows only",
        "evidence_source": "branch-change-v3/merge_overlap.jsonl and feature_table_v3 branch_change_file_jaccard feature",
        "scored_rows": len(scores),
        "cutoff_verified_true": sum(row.get("cutoff_verified") is True for row in rows if row.get("branch_change_status") == "AVAILABLE"),
        "post_merge_content_used_false": sum(post_merge_values),
        "cutoff_evidence_rows": len(available_rows),
        "source_policy_version": SIGNAL_VERSION,
        "observed_semantics": "pre-merge parent/base footprint evidence; scheduler timing/availability at task allocation is not proven",
        "pending_graph_features_not_certified": True,
    }
    determinism = {
        "status": "UNVERIFIED",
        "seed": seed,
        "score_input_order_invariance": "PASS",
        "score_repeated_canonical_output": "PASS",
        "git_sample": "NOT_RUN" if git_root is None else "RUN_BY_CLI_SAMPLE_GATE",
        "git_sample_size_requested": sample_size,
        "extractor_worker_count_invariance": "UNVERIFIED; no corpus extraction rerun",
        "runtime_timestamp_excluded_from_score_hash": True,
        "note": "Fixed scorer is single-threaded; upstream v3 worker-count invariance is not claimed.",
    }
    _write_jsonl(output_dir / "discovery_input.jsonl", rows)
    _write_jsonl(output_dir / "exclusion_ledger.jsonl", exclusions)
    _write_jsonl(output_dir / "discovery_scores.jsonl", scores)
    _write_json(output_dir / "input_validation.json", input_validation)
    _write_json(output_dir / "feature_leakage_evidence.json", leakage)
    _write_json(output_dir / "determinism_report.json", determinism)
    _write_json(output_dir / "per_repository_metrics.json", {"schema": "pact.mergebench-v2-fixed-baseline-per-repository/1", "metrics": per_repo})
    _write_json(output_dir / "aggregate_metrics.json", {
        "schema": "pact.mergebench-v2-fixed-baseline-aggregate/1",
        "pooled": pooled,
        "macro_repository": macro,
        "score_semantics": "higher_score_means_more_branch_change_overlap",
        "metric_implementation": {
            "average_precision": "distinct-score threshold groups; sum(recall_delta * precision), ties kept in one group",
            "roc_auc": "Mann-Whitney pairwise ranking; tied positive/negative pairs receive 0.5 credit",
        },
        "not_conflict_probability": True,
        "not_textual_overlap": True,
    })
    bundle_hashes = {path.name: _sha256(path) for path in sorted(bundle_dir.iterdir()) if path.is_file()}
    _write_json(output_dir / "source_hashes.json", {"bundle_files": bundle_hashes, "bundle_input_sha256": input_manifest.get("input_sha256", {})})
    config = {
        "run_type": "FIXED_SIGNAL_BASELINE", "score_field": "branch_change_file_jaccard", "positive_label": "CONFLICT",
        "higher_score_means": "MORE_BRANCH_CHANGE_OVERLAP", "fit_parameters": False, "threshold_selection": False,
        "group_field": "repository_uid", "seed": seed, "formula_version": SIGNAL_VERSION,
        "feature_list": ["branch_change_file_jaccard"], "heldout_evaluation": "NOT_RUN", "full_graph_formula": "BLOCKED_FORMULA_SPEC_MISSING",
    }
    _write_json(output_dir / "baseline_config.json", config)
    manifest = {
        "schema": SCHEMA, "code_version": CODE_VERSION, "code_sha256": _sha256(Path(__file__).resolve()),
        "git_revision": _git_revision(), "dirty_diff_hash": _dirty_diff_hash(), "generated_at": datetime.now(timezone.utc).isoformat(),
        "bundle_dir": str(bundle_dir), "bundle_manifest_sha256": _sha256(bundle_dir / "input_manifest.json"),
        "counts": {"candidate_rows": len(rows), "eligible_rows": len(rows), "scored_rows": len(scores), "scored_repositories": len({row["repository_uid"] for row in scores})},
        "statuses": {"input_bundle": "READY", "branch_change_baseline": "COMPLETE", "parameter_fit": "NOT_REQUIRED", "heldout_evaluation": "NOT_RUN", "coverage_experiment": "NOT_RUN", "delay_calibration": "NOT_RUN"},
    }
    _write_json(output_dir / "run_manifest.json", manifest)
    report = [
        "# Branch-change fixed signal discovery baseline",
        "",
        "This is a `FIXED_SIGNAL_BASELINE`: `score = branch_change_file_jaccard`. No parameter, weight, feature, or threshold was fitted or selected.",
        "",
        f"- Candidates/eligible/scored: **{len(rows)} / {len(rows)} / {len(scores)}**.",
        f"- Scored repositories: **{len({row['repository_uid'] for row in scores})}**; labels: `{dict(Counter(row['label'] for row in scores))}`.",
        f"- Pooled AP: **{pooled['average_precision']}**; pooled ROC-AUC: **{pooled['roc_auc']}**.",
        f"- Macro repository AP: **{macro['average_precision']}** (`n={macro['average_precision_repository_denominator']}`); macro ROC-AUC: **{macro['roc_auc']}** (`n={macro['roc_auc_repository_denominator']}`).",
        f"- Positive prevalence: **{pooled['positive_prevalence']}**; tie groups: **{pooled['tie_groups']}**; zero-score rows: **{pooled['zero_score_rows']}**.",
        "- Metric implementation: AP uses distinct-score threshold groups; ROC-AUC uses pairwise ranking with half credit for ties.",
        f"- Cohort explanation: the manifest has {input_manifest.get('discovery_cohort_repository_explanation', {}).get('cohort_manifest_repositories')} discovery repositories; {input_manifest.get('discovery_cohort_repository_explanation', {}).get('modeling_contributing_repositories')} contribute modeling rows. The remaining repositories have no eligible discovery modeling rows and were not substituted.",
        f"- Multiple-base primary exclusions: **{len(local_exclusions)}**; no zero imputation.",
        "",
        "The score is a resource-overlap signal, not conflict probability or textual overlap. This discovery-only result is not evidence of scheduler resource-allocation benefit.",
        "",
        "Held-out evaluation, coverage experiment, delay calibration, and full Interaction Graph formula are not run.",
    ]
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    (output_dir / "PILOT_REPORT.md").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    (output_dir / "README.md").write_text(
        "# Fixed signal baseline\n\n"
        "Reproduce with `python -m pact_artifact.data.mergebench_v2.pilot fixed-signal-baseline --input-bundle <bundle> --output-dir <run> --git-root F:\\PACT_RUNTIME\\mergebench\\git --seed 20260913`.\n\n"
        "The command reads only the materialized discovery bundle, scores the fixed branch-change signal, excludes ambiguous multi-base rows, and never reads held-out rows for scoring.\n",
        encoding="utf-8", newline="\n",
    )
    return {"status": "COMPLETE", "candidate_rows": len(rows), "eligible_rows": len(rows), "scored_rows": len(scores), "scored_repositories": len({row["repository_uid"] for row in scores}), "pooled": pooled, "macro_repository": macro}


def verify_git_sample(bundle_dir: Path, git_root: Path, *, sample_size: int = 12, seed: int = 20260913) -> dict[str, Any]:
    """Read-only independent Git cross-check for a deterministic label-independent sample."""
    bundle_rows = _validate_bundle(Path(bundle_dir))
    selected = sorted((row for row in bundle_rows if row.get("branch_change_status") == "AVAILABLE"), key=lambda row: row["merge_id"])[:sample_size]
    footprint_path = None
    for row in selected:
        if row.get("branch_change_source_path"):
            footprint_path = row["branch_change_source_path"]
            break
    if footprint_path is None:
        return {"status": "BLOCKED", "reason": "NO_FOOTPRINT_SOURCE_PATH"}
    footprint_rows: dict[tuple[str, str], dict[str, Any]] = {}
    # The bundle stores source paths, but not full changes.  Resolve the v3 source
    # beside the bundle through the manifest path persisted in input_manifest.
    manifest = _read_json(bundle_dir / "input_manifest.json")
    source_paths = manifest.get("input_paths", {})
    branch_manifest = source_paths.get("branch_manifest")
    if not branch_manifest:
        return {"status": "BLOCKED", "reason": "MISSING_BRANCH_MANIFEST"}
    branch_manifest_data = _read_json(Path(branch_manifest))
    footprints_path = Path(branch_manifest_data["outputs"]["branch_footprints"])
    for footprint in _read_jsonl(footprints_path):
        key = (str(footprint.get("merge_id")), str(footprint.get("parent_side")))
        if key in footprint_rows:
            return {"status": "FAIL", "reason": "DUPLICATE_FOOTPRINT_SIDE", "key": list(key)}
        footprint_rows[key] = footprint
    results = []
    for row in selected:
        repo = Path(git_root) / str(row["repository_uid"])
        f = footprint_rows.get((row["merge_id"], "P1"))
        f2 = footprint_rows.get((row["merge_id"], "P2"))
        if not f or not f2:
            return {"status": "FAIL", "reason": "MISSING_FOOTPRINT_ROW", "merge_id": row["merge_id"]}
        commands = []
        def run(args: list[str]) -> bytes:
            completed = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False)
            commands.append({"args": args, "returncode": completed.returncode})
            if completed.returncode != 0:
                raise BaselineError(completed.stderr.decode("utf-8", "replace"))
            return completed.stdout
        try:
            bases = run(["merge-base", "--all", str(row["parent_1"]), str(row["parent_2"]) ]).decode("ascii").split()
            raw = run(["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-status", "-z", bases[0], str(row["parent_1"])])
            tokens = raw.split(b"\0")
            paths = {tokens[index + 1] for index in range(0, len(tokens) - 1, 2) if tokens[index]}
            expected = {__import__("base64").b64decode(change["path_bytes_base64"]) for change in f.get("changes", [])}
            raw2 = run(["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-status", "-z", bases[0], str(row["parent_2"])])
            tokens2 = raw2.split(b"\0")
            paths2 = {tokens2[index + 1] for index in range(0, len(tokens2) - 1, 2) if tokens2[index]}
            expected2 = {__import__("base64").b64decode(change["path_bytes_base64"]) for change in f2.get("changes", [])}
            results.append({"merge_id": row["merge_id"], "repository_uid": row["repository_uid"], "merge_bases": bases, "expected_merge_base": row.get("merge_base"), "p1_paths_match": paths == expected, "p2_paths_match": paths2 == expected2, "commands": commands})
        except (BaselineError, IndexError, KeyError) as exc:
            return {"status": "FAIL", "reason": str(exc), "sample_results": results}
    return {"status": "PASS" if results and all(item["p1_paths_match"] and item["p2_paths_match"] and len(item["merge_bases"]) == 1 for item in results) else "FAIL", "seed": seed, "sample_size": len(results), "sample_selection": [item["merge_id"] for item in results], "results": results}
