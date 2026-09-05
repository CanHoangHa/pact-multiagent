from __future__ import annotations

from dataclasses import dataclass
from . import PIPELINE_VERSION, SCHEMA_VERSION
from .coverage import validate_coverage
from .hunks import validate_hunks
from .history_n50 import validate_history
from .static_analysis import validate_resources

REQUIRED_CASE_FIELDS = (
    "case_id", "content_hash", "official_member", "official_row_index", "language", "split",
    "question", "answer", "conflict_snippet", "repository", "normalized_repository", "repository_uid",
    "merge_commit", "parent_1", "parent_2", "conflicted_file", "cutoff_commit", "cutoff_timestamp",
    "resolution_commit", "resolved_content",
)

@dataclass(frozen=True)
class GateResult:
    gate: str
    passed: bool
    reason: str = ""

def gate_case(case: dict) -> GateResult:
    missing = [field for field in REQUIRED_CASE_FIELDS if case.get(field) in (None, "")]
    if missing:
        return GateResult("G7_FINAL", False, "required nulls: " + ",".join(missing))
    if not (case.get("provenance_verified") and case.get("replay_verified")):
        return GateResult("G7_FINAL", False, "verification flags false")
    return GateResult("G7_FINAL", True)

def gate_final(cases, hunks, history, cochange, resources, edges, coverage) -> GateResult:
    try:
        case_ids = {row["case_id"] for row in cases}
        validate_hunks(cases, hunks)
        validate_history(history)
        validate_resources(resources)
        resource_ids = {row["resource_id"] for row in resources}
        validate_coverage(coverage, resource_ids)
        groups = (cases, hunks, history, cochange, resources, edges, coverage)
        if any(row.get("schema_version") != SCHEMA_VERSION or row.get("pipeline_version") != PIPELINE_VERSION
               for group in groups for row in group):
            return GateResult("G7_FINAL", False, "version mismatch")
        if len(case_ids) != len(cases) or any(row["case_id"] not in case_ids for group in (hunks, history, coverage) for row in group):
            return GateResult("G7_FINAL", False, "referential integrity failure")
        return GateResult("G7_FINAL", True)
    except (KeyError, ValueError) as exc:
        return GateResult("G7_FINAL", False, str(exc))

