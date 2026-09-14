"""Discovery-only evaluation for an explicitly supplied Interaction Graph formula.

The module is deliberately formula-config driven.  There is no default score
and no parameter search: a missing or unsupported formula is a hard error.
Only repository-disjoint discovery rows are scored; held-out rows are audited
and excluded without being inspected by the evaluator.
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


SCHEMA = "pact.mergebench-v2-discovery-fit/1"
CODE_VERSION = "discovery-fit/0.1.0"
FORMULA_SCHEMA = "pact.mergebench-v2-discovery-formula/1"
ALLOWED_STATUSES = {"AVAILABLE"}
EXPLICIT_MISSING_STATUSES = {
    "NOT_RUN", "UNSUPPORTED", "BUILD_UNAVAILABLE", "PARSE_FAILED",
    "MISSING_INPUT", "LEAKAGE_REJECTED", "NOT_APPLICABLE",
}


class DiscoveryFitError(ValueError):
    """Raised when discovery inputs are ambiguous, unsafe, or unsupported."""


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: list[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(dict(row), ensure_ascii=False, sort_keys=True) + "\n")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_revision() -> str:
    try:
        repository_root = Path(__file__).resolve().parents[4]
        completed = subprocess.run(
            ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        return completed.stdout.strip() if completed.returncode == 0 else "UNKNOWN"
    except OSError:
        return "UNKNOWN"


def load_formula_config(path: Path) -> dict[str, Any]:
    """Load and validate an explicit, closed-form weighted formula contract."""

    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if config.get("schema") != FORMULA_SCHEMA:
        raise DiscoveryFitError(f"formula schema must be {FORMULA_SCHEMA}")
    if config.get("formula_type") != "weighted_mean":
        raise DiscoveryFitError("only explicitly declared weighted_mean formulas are supported")
    if config.get("normalization") != "weighted_mean":
        raise DiscoveryFitError("formula normalization must be weighted_mean")
    if config.get("missing_policy") != "exclude_and_renormalize":
        raise DiscoveryFitError("missing_policy must explicitly be exclude_and_renormalize")
    if config.get("zero_denominator") != "UNSUPPORTED":
        raise DiscoveryFitError("zero_denominator must be UNSUPPORTED")
    if (config.get("fit") or {}).get("mode") != "closed_form_no_fit":
        raise DiscoveryFitError("discovery-fit does not fit parameters; use closed_form_no_fit")
    terms = config.get("terms")
    if not isinstance(terms, list) or not terms:
        raise DiscoveryFitError("formula terms are required")
    symbols: set[str] = set()
    features: set[str] = set()
    for term in terms:
        if not isinstance(term, dict) or not term.get("symbol") or not term.get("feature"):
            raise DiscoveryFitError("each formula term needs symbol and feature")
        if term["symbol"] in symbols or term["feature"] in features:
            raise DiscoveryFitError("formula symbols and feature mappings must be unique")
        try:
            weight = float(term["weight"])
        except (TypeError, ValueError) as exc:
            raise DiscoveryFitError("formula weights must be numeric") from exc
        if not math.isfinite(weight):
            raise DiscoveryFitError("formula weights must be finite")
        symbols.add(str(term["symbol"]))
        features.add(str(term["feature"]))
    if config.get("output_type") not in {"classification", "ranking"}:
        raise DiscoveryFitError("output_type must be classification or ranking")
    if config.get("direction") not in {"higher_score_more_conflict", "lower_score_more_conflict"}:
        raise DiscoveryFitError("formula direction must be explicit")
    if config.get("output_type") == "classification":
        try:
            threshold = float(config["threshold"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DiscoveryFitError("classification formulas require a numeric threshold") from exc
        if not math.isfinite(threshold):
            raise DiscoveryFitError("classification threshold must be finite")
    return config


def score_feature_row(features: Mapping[str, Mapping[str, Any]], formula: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate one row while preserving support/missingness explicitly."""

    terms = formula["terms"]
    values: list[tuple[float, float, str]] = []
    support_mask: dict[str, bool] = {}
    statuses: dict[str, str] = {}
    missing_reasons: dict[str, str] = {}
    for term in terms:
        feature_name = str(term["feature"])
        item = dict(features.get(feature_name) or {})
        status = str(item.get("status", "MISSING_INPUT"))
        supported = status in ALLOWED_STATUSES and item.get("cutoff_verified") is True and item.get("value") is not None
        support_mask[feature_name] = supported
        statuses[feature_name] = status
        if not supported:
            missing_reasons[feature_name] = str(item.get("missing_reason") or status)
            continue
        try:
            value = float(item["value"])
        except (TypeError, ValueError) as exc:
            raise DiscoveryFitError(f"feature {feature_name} has a non-numeric AVAILABLE value") from exc
        if not math.isfinite(value):
            raise DiscoveryFitError(f"feature {feature_name} has a non-finite AVAILABLE value")
        values.append((value, float(term["weight"]), feature_name))
    denominator = sum(weight for _, weight, _ in values)
    if not values or abs(denominator) <= 1e-15:
        ordered_statuses = [statuses[str(term["feature"])] for term in terms]
        status = next((item for item in ordered_statuses if item in EXPLICIT_MISSING_STATUSES), "UNSUPPORTED")
        return {
            "score": None,
            "status": status,
            "support_mask": support_mask,
            "feature_statuses": statuses,
            "missing_reasons": missing_reasons,
            "zero_denominator": bool(values),
        }
    score = sum(value * weight for value, weight, _ in values) / denominator
    return {
        "score": score,
        "status": "AVAILABLE",
        "support_mask": support_mask,
        "feature_statuses": statuses,
        "missing_reasons": missing_reasons,
        "zero_denominator": False,
    }


def _binary_label(row: Mapping[str, Any]) -> int:
    return 1 if str(row.get("label")) == "CONFLICT" else 0


def _ranking_metrics(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    scored = sorted(rows, key=lambda row: (-float(row["score"]), str(row["merge_id"])))
    positives = sum(_binary_label(row) for row in scored)
    negatives = len(scored) - positives
    if not scored:
        return {"auroc": None, "auprc": None, "scored_rows": 0, "positive_rows": 0}
    rank_sum = sum(index for index, row in enumerate(sorted(scored, key=lambda row: (float(row["score"]), str(row["merge_id"]))), 1) if _binary_label(row))
    auroc = None if not positives or not negatives else (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)
    seen = 0
    precision_sum = 0.0
    for index, row in enumerate(scored, 1):
        if _binary_label(row):
            seen += 1
            precision_sum += seen / index
    auprc = precision_sum / positives if positives else None
    return {"auroc": auroc, "auprc": auprc, "scored_rows": len(scored), "positive_rows": positives}


def _classification_metrics(rows: list[Mapping[str, Any]], threshold: float, direction: str) -> dict[str, Any]:
    predictions = []
    for row in rows:
        score = float(row["score"])
        predicted = score >= threshold if direction == "higher_score_more_conflict" else score <= threshold
        predictions.append((_binary_label(row), int(predicted)))
    tp = sum(actual == predicted == 1 for actual, predicted in predictions)
    tn = sum(actual == predicted == 0 for actual, predicted in predictions)
    fp = sum(actual == 0 and predicted == 1 for actual, predicted in predictions)
    fn = sum(actual == 1 and predicted == 0 for actual, predicted in predictions)
    sensitivity = tp / (tp + fn) if tp + fn else None
    specificity = tn / (tn + fp) if tn + fp else None
    balanced = None if sensitivity is None or specificity is None else (sensitivity + specificity) / 2
    return {"threshold": threshold, "confusion_matrix": {"tp": tp, "tn": tn, "fp": fp, "fn": fn}, "balanced_accuracy": balanced}


def _metrics(rows: list[Mapping[str, Any]], formula: Mapping[str, Any]) -> dict[str, Any]:
    ranking = _ranking_metrics(rows)
    result = {"scored_rows": len(rows), "positive_rows": sum(_binary_label(row) for row in rows), "ranking": ranking}
    if formula.get("output_type") == "classification":
        result["classification"] = _classification_metrics(rows, float(formula["threshold"]), str(formula["direction"]))
    return result


def _grouped_metrics(rows: list[Mapping[str, Any]], formula: Mapping[str, Any]) -> dict[str, Any]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["repository_uid"])].append(row)
    per_repository = {}
    for repository_uid in sorted(grouped):
        per_repository[repository_uid] = _metrics(grouped[repository_uid], formula)
    valid_auprc = [item["ranking"]["auprc"] for item in per_repository.values() if item["ranking"]["auprc"] is not None]
    valid_auroc = [item["ranking"]["auroc"] for item in per_repository.values() if item["ranking"]["auroc"] is not None]
    aggregate = {
        "repository_count": len(per_repository),
        "mean_repository_auprc": sum(valid_auprc) / len(valid_auprc) if valid_auprc else None,
        "mean_repository_auroc": sum(valid_auroc) / len(valid_auroc) if valid_auroc else None,
    }
    return {"per_repository": per_repository, "aggregate": aggregate}


def _validate_inputs(modeling_rows: list[dict[str, Any]], feature_rows: list[dict[str, Any]], split_field: str, group_field: str) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]]]:
    model_by_id: dict[str, dict[str, Any]] = {}
    for row in modeling_rows:
        merge_id = str(row.get("merge_id", ""))
        if not merge_id:
            raise DiscoveryFitError("modeling row is missing merge_id")
        if merge_id in model_by_id:
            raise DiscoveryFitError(f"duplicate modeling merge identity: {merge_id}")
        if not row.get("repository_uid") or not row.get("merge_commit") or not row.get("parent_1") or not row.get("parent_2"):
            raise DiscoveryFitError(f"incomplete stable merge identity: {merge_id}")
        if row.get("replay_verified") is not True:
            continue
        if row.get("label") not in {"CLEAN", "CONFLICT"}:
            continue
        model_by_id[merge_id] = row
    feature_by_id: dict[str, dict[str, Any]] = {}
    repository_splits: dict[str, set[str]] = defaultdict(set)
    for row in feature_rows:
        merge_id = str(row.get("merge_id", ""))
        if not merge_id:
            continue
        if merge_id in feature_by_id:
            raise DiscoveryFitError(f"duplicate feature merge identity: {merge_id}")
        feature_by_id[merge_id] = row
        repository_splits[str(row.get(group_field, ""))].add(str(row.get(split_field, "NOT_IN_PILOT")))
    if any(len(splits - {"NOT_IN_PILOT"}) > 1 for splits in repository_splits.values()):
        raise DiscoveryFitError("discovery and held-out repositories are not disjoint")
    return feature_by_id, repository_splits


def _mapping(formula: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{
        "formula_symbol": str(term["symbol"]),
        "feature_field": str(term["feature"]),
        "unit": "feature-table scalar",
        "cutoff_check": "feature.status == AVAILABLE and feature.cutoff_verified == true",
        "missing_policy": str(formula["missing_policy"]),
        "weight": float(term["weight"]),
    } for term in formula["terms"]]


def run_discovery_fit(
    modeling_path: Path,
    feature_path: Path,
    output_dir: Path,
    formula_path: Path,
    *,
    split_field: str = "split",
    group_field: str = "repository_uid",
    seed: int = 0,
    readiness_path: Path | None = None,
) -> dict[str, Any]:
    """Run a closed-form discovery scoring rule without touching held-out rows."""

    modeling_path = Path(modeling_path).resolve()
    feature_path = Path(feature_path).resolve()
    formula_path = Path(formula_path).resolve()
    output_dir = Path(output_dir).resolve()
    formula = load_formula_config(formula_path)
    modeling_rows = _read_jsonl(modeling_path)
    feature_rows = _read_jsonl(feature_path)
    feature_by_id, repository_splits = _validate_inputs(modeling_rows, feature_rows, split_field, group_field)
    if readiness_path is None:
        inferred = feature_path.parent.parent / "readiness" / "pilot_readiness.json"
        readiness_path = inferred if inferred.is_file() else None
    readiness = None
    if readiness_path is not None:
        readiness = json.loads(Path(readiness_path).read_text(encoding="utf-8"))
        if readiness.get("status") != "READY_FOR_DISCOVERY_FIT":
            raise DiscoveryFitError(f"readiness source is not READY_FOR_DISCOVERY_FIT: {readiness.get('status')}")

    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "formula_config.json", formula)
    _write_json(output_dir / "feature_mapping.json", {
        "schema": "pact.mergebench-v2-feature-mapping/1",
        "formula_version": formula.get("formula_version"),
        "rows": _mapping(formula),
    })

    excluded: list[dict[str, Any]] = []
    scores: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    discovery_candidates = 0
    heldout_excluded = 0
    for row in modeling_rows:
        merge_id = str(row.get("merge_id", ""))
        if merge_id not in feature_by_id:
            excluded.append({"merge_id": merge_id, "repository_uid": row.get(group_field), "reason": "MISSING_FEATURE_ROW"})
            continue
        feature = feature_by_id[merge_id]
        split = str(feature.get(split_field, "NOT_IN_PILOT"))
        if split != "discovery":
            if split == "held_out":
                heldout_excluded += 1
                reason = "HELD_OUT_NOT_EVALUATED"
            else:
                reason = "NOT_DISCOVERY"
            excluded.append({"merge_id": merge_id, "repository_uid": row.get(group_field), "split": split, "reason": reason})
            continue
        discovery_candidates += 1
        result = score_feature_row(feature.get("features") or {}, formula)
        status_counts[result["status"]] += 1
        if result["score"] is None:
            excluded.append({"merge_id": merge_id, "repository_uid": row.get(group_field), "split": split, "reason": result["status"], "support_mask": result["support_mask"], "missing_reasons": result["missing_reasons"], "zero_denominator": result["zero_denominator"]})
            continue
        scores.append({
            "merge_id": merge_id,
            "repository_uid": str(row["repository_uid"]),
            "label": str(row["label"]),
            "label_binary": _binary_label(row),
            "score": result["score"],
            "support_mask": result["support_mask"],
            "formula_version": formula.get("formula_version"),
            "split": split,
        })
    scores.sort(key=lambda row: (str(row["repository_uid"]), str(row["merge_id"])))
    _write_jsonl(output_dir / "discovery_scores.jsonl", scores)
    _write_jsonl(output_dir / "excluded_rows.jsonl", sorted(excluded, key=lambda row: (str(row.get("reason")), str(row.get("merge_id")))))

    metrics = _metrics(scores, formula)
    metrics["repository_grouped"] = _grouped_metrics(scores, formula)
    _write_json(output_dir / "discovery_metrics.json", metrics)
    support = {
        "schema": "pact.mergebench-v2-discovery-support/1",
        "discovery_candidates": discovery_candidates,
        "scored_rows": len(scores),
        "scored_repositories": len({row["repository_uid"] for row in scores}),
        "status_counts": dict(sorted(status_counts.items())),
        "excluded_rows": len(excluded),
        "heldout_rows_excluded": heldout_excluded,
        "formula_features": [str(term["feature"]) for term in formula["terms"]],
        "allowed_statuses": sorted(ALLOWED_STATUSES),
        "missing_values_are_not_zero": True,
    }
    _write_json(output_dir / "support_summary.json", support)
    integrity = {
        "schema": "pact.mergebench-v2-discovery-integrity/1",
        "modeling_rows_input": len(modeling_rows),
        "feature_rows_input": len(feature_rows),
        "eligible_modeling_identities": len({str(row.get("merge_id")) for row in modeling_rows if row.get("replay_verified") is True and row.get("label") in {"CLEAN", "CONFLICT"}}),
        "discovery_rows_considered": discovery_candidates,
        "scored_rows": len(scores),
        "duplicate_merge_ids": 0,
        "discovery_heldout_disjoint": not any(len(splits - {"NOT_IN_PILOT"}) > 1 for splits in repository_splits.values()),
        "heldout_consumed": False,
        "stable_identity": True,
        "leakage_rejected_statuses_excluded": True,
    }
    _write_json(output_dir / "integrity_report.json", integrity)
    hashes = {"modeling_table": _sha256_file(modeling_path), "feature_table": _sha256_file(feature_path), "formula_config": _sha256_file(formula_path)}
    if readiness_path is not None:
        hashes["readiness"] = _sha256_file(Path(readiness_path))
    _write_json(output_dir / "source_hashes.json", hashes)
    result_status = "COMPLETE" if scores else "BLOCKED"
    manifest = {
        "schema": SCHEMA,
        "code_version": CODE_VERSION,
        "code_sha256": _sha256_file(Path(__file__).resolve()),
        "git_revision": _git_revision(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_artifacts": {"modeling_table": str(modeling_path), "feature_table": str(feature_path), "formula_config": str(formula_path), "readiness": str(Path(readiness_path).resolve()) if readiness_path is not None else None},
        "source_hashes": hashes,
        "formula_version": formula.get("formula_version"),
        "formula_type": formula.get("formula_type"),
        "feature_list": [str(term["feature"]) for term in formula["terms"]],
        "split_policy": {"field": split_field, "included": "discovery only", "heldout_evaluation": "NOT_RUN"},
        "group_policy": {"field": group_field, "unit": "repository-disjoint"},
        "seed": seed,
        "fit_status": "SCORING_RULE_EVALUATED_NO_PARAMETER_FIT",
        "evaluation_status": "DISCOVERY_ONLY",
        "heldout_status": "NOT_RUN",
        "status": result_status,
    }
    _write_json(output_dir / "discovery_fit_manifest.json", manifest)
    report = f"""# Discovery-fit v1\n\nThis run evaluates only an explicitly supplied closed-form scoring rule on discovery repositories. Held-out rows are excluded and not evaluated.\n\n- Status: **{result_status}**\n- Formula: `{formula.get('formula_version')}` (`{formula.get('formula_type')}`)\n- Input modeling rows: **{len(modeling_rows)}**\n- Discovery candidates: **{discovery_candidates}**\n- Scored discovery rows: **{len(scores)}**\n- Scored repositories: **{len({row['repository_uid'] for row in scores})}**\n- Held-out rows excluded: **{heldout_excluded}**\n- Fit status: **SCORING_RULE_EVALUATED_NO_PARAMETER_FIT**\n- Held-out evaluation: **NOT_RUN**\n\nMissing, unsupported, not-run, and leakage-rejected features are excluded with explicit status/support masks; they are never converted to zero. No calibration or parameter fitting was performed.\n"""
    (output_dir / "discovery_fit_report.md").write_text(report, encoding="utf-8", newline="\n")
    readme = """# Discovery-fit v1\n\nRun with `python -m pact_artifact.data.mergebench_v2.pilot discovery-fit --modeling-table <path> --feature-table <path> --output-dir <path> --formula <formula.json>`.\n\nThe formula file is mandatory and must declare the exact scoring rule. This command is discovery-only: it never evaluates held-out rows, runs coverage, runs delay workloads, or mutates replay/freeze artifacts.\n"""
    (output_dir / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    return {"status": result_status, "fit_rows": len(scores), "heldout_rows_excluded": heldout_excluded, "metrics": metrics, "source_hashes": hashes, "manifest": manifest}
