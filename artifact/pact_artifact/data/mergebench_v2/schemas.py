from __future__ import annotations

import pyarrow as pa

from . import SCHEMA_VERSION

STR = pa.string()
BOOL = pa.bool_()
I32 = pa.int32()
I64 = pa.int64()
F64 = pa.float64()
LIST_STR = pa.list_(STR)

CASES = pa.schema([
    ("case_id", STR), ("content_hash", STR), ("official_member", STR),
    ("official_row_index", I64), ("language", STR), ("split", STR),
    ("question", STR), ("answer", STR), ("conflict_snippet", STR),
    ("repository", STR), ("normalized_repository", STR), ("repository_uid", STR),
    ("merge_commit", STR), ("parent_1", STR), ("parent_2", STR),
    ("conflicted_file", STR), ("cutoff_commit", STR), ("cutoff_timestamp", STR),
    ("resolution_commit", STR), ("resolved_content", STR),
    ("merge_exit_code", I32), ("replay_verified", BOOL),
    ("provenance_verified", BOOL), ("artifact_complete", BOOL),
    ("schema_version", STR), ("pipeline_version", STR), ("artifact_sha256", STR),
])

HUNKS = pa.schema([
    ("hunk_key", STR), ("case_id", STR), ("conflicted_file", STR),
    ("hunk_index", I32), ("ours_start", I32), ("ours_end", I32),
    ("theirs_start", I32), ("theirs_end", I32), ("ours_content", STR),
    ("theirs_content", STR), ("raw_conflict_content", STR),
    ("resolved_content", STR), ("ours_sha256", STR), ("theirs_sha256", STR),
    ("raw_conflict_sha256", STR), ("resolved_sha256", STR),
    ("schema_version", STR), ("pipeline_version", STR),
])

HISTORY = pa.schema([
    ("case_id", STR), ("cutoff_commit", STR), ("history_requested", I32),
    ("history_used", I32), ("historical_commits", LIST_STR),
    ("commit_timestamps", LIST_STR), ("changed_files", LIST_STR),
    ("cutoff_timestamp", STR), ("future_leakage", BOOL),
    ("schema_version", STR), ("pipeline_version", STR),
])

COCHANGE = pa.schema([
    ("hunk_key", STR), ("case_id", STR), ("cochanged_file", STR),
    ("cochange_frequency", I32), ("evidence_commits", LIST_STR),
    ("cutoff_timestamp", STR), ("future_leakage", BOOL),
    ("schema_version", STR), ("pipeline_version", STR),
])

RESOURCES = pa.schema([
    ("resource_id", STR), ("case_id", STR), ("resource_type", STR),
    ("path", STR), ("symbol_kind", STR), ("qualified_name", STR),
    ("line_start", I32), ("line_end", I32), ("snapshot_commit", STR),
    ("language", STR), ("sha256", STR), ("schema_version", STR),
    ("pipeline_version", STR),
])

EDGES = pa.schema([
    ("edge_id", STR), ("case_id", STR), ("edge_type", STR),
    ("source_resource_id", STR), ("target_resource_id", STR),
    ("evidence_commits", LIST_STR), ("evidence_count", I32),
    ("raw_evidence_json", STR), ("schema_version", STR),
    ("pipeline_version", STR),
])

TEST_COVERAGE = pa.schema([
    ("case_id", STR), ("test_resource_id", STR), ("target_resource_id", STR),
    ("relationship_type", STR), ("evidence_kind", STR), ("evidence_json", STR),
    ("coverage_verified", BOOL), ("schema_version", STR), ("pipeline_version", STR),
])

CASE_STATUS = pa.schema([
    ("case_id", STR), ("repository_uid", STR), ("language", STR), ("split", STR),
    ("status", STR), ("failure_class", STR), ("stage", STR), ("attempt", I32),
    ("terminal", BOOL), ("updated_at", STR), ("run_id", STR),
    ("schema_version", STR), ("pipeline_version", STR),
])

PARTITION_STATUS = pa.schema([
    ("partition_id", STR), ("state", STR), ("next_repository_index", I32),
    ("attempted_repositories", I32), ("completed_repositories", I32),
    ("official_target", I32), ("exact_recovered", I32), ("ambiguous", I32),
    ("unresolved", I32), ("complete", I32), ("terminal_failure", I32),
    ("updated_at", STR), ("schema_version", STR), ("pipeline_version", STR),
])

REPOSITORY_STATUS = pa.schema([
    ("repository_uid", STR), ("repository", STR), ("status", STR),
    ("case_count", I32), ("complete_case_count", I32), ("failure_class", STR),
    ("lease_owner", STR), ("attempt", I32), ("updated_at", STR),
    ("run_id", STR), ("artifact_complete", BOOL), ("quality_gate_passed", BOOL),
    ("cache_safe_to_evict", BOOL), ("schema_version", STR),
    ("pipeline_version", STR),
])

TABLE_SCHEMAS = {
    "cases": CASES, "hunks": HUNKS, "history_n50": HISTORY,
    "cochange_features": COCHANGE, "resources": RESOURCES, "edges": EDGES,
    "test_coverage": TEST_COVERAGE, "case_status": CASE_STATUS,
    "repository_status": REPOSITORY_STATUS, "partition_status": PARTITION_STATUS,
}

REQUIRED_RESOURCE_TYPES = frozenset({"FILE", "SYMBOL", "TEST"})
REQUIRED_EDGE_TYPES = frozenset({"IMPORT", "CALL", "COCHANGE", "COVERAGE"})

def schema_metadata(schema: pa.Schema) -> dict[str, str]:
    return {field.name: str(field.type) for field in schema}

def assert_schema_version(row: dict) -> None:
    if row.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("schema_version mismatch")
