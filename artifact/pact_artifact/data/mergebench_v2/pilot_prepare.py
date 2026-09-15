"""Prepare bounded pilot inputs without duplicating expensive raw payloads."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping


ENRICHMENT_STAGES = (
    "history_n50",
    "cochange_features",
    "static_ast_resources",
    "test_discovery",
    "coverage_evidence",
    "historical_replay_episodes",
    "quality_and_integrity_audit",
)


def select_pilot_cases(raw_cases_path: Path, cohort: Mapping[str, Any], output: Path) -> dict[str, Any]:
    limits = {
        str(row["repository_uid"]): int(row.get("max_cases", cohort.get("max_cases_per_repo", 8)))
        for row in cohort.get("repositories", [])
    }
    splits = {
        str(row["repository_uid"]): str(row.get("split", "discovery"))
        for row in cohort.get("repositories", [])
    }
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with Path(raw_cases_path).open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            uid = str(row.get("repository_uid", ""))
            if uid in limits and row.get("raw_case_eligible", True):
                grouped[uid].append(row)

    selected: list[dict[str, Any]] = []
    for uid in sorted(limits):
        candidates = sorted(grouped.get(uid, []), key=lambda row: str(row.get("raw_case_id", "")))
        for row in candidates[: limits[uid]]:
            selected.append({
                **row,
                "cohort_split": splits[uid],
                "enrichment_case_selected": True,
            })
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    with Path(output).open("w", encoding="utf-8", newline="\n") as stream:
        for row in selected:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return {
        "schema": "pact.mergebench-v2-pilot-case-selection/1",
        "cohort_repositories": len(limits),
        "selected_cases": len(selected),
        "cases_by_repository": {uid: len(grouped.get(uid, [])[: limits[uid]]) for uid in sorted(limits)},
        "max_cases_per_repository": max(limits.values(), default=0),
    }


def build_enrichment_manifest(cohort_path: str, repository_uids: list[str], capabilities: Mapping[str, bool]) -> dict[str, Any]:
    return {
        "schema": "pact.mergebench-v2-pilot-enrichment-manifest/1",
        "execution_status": "PLANNED",
        "cohort_path": str(cohort_path),
        "repository_uids": sorted(set(repository_uids)),
        "capabilities": dict(sorted(capabilities.items())),
        "stages": [{"stage": stage, "status": "NOT_RUN"} for stage in ENRICHMENT_STAGES],
        "semantic_rules": {
            "split_unit": "repository_uid",
            "official_mapping": "exact_only",
            "missing_features": "masked_not_zero",
            "future_leakage": "forbidden",
        },
    }
