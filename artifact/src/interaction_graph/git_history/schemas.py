from __future__ import annotations

import pyarrow as pa

PAIR_CHUNK_SCHEMA = pa.schema([
    ("repository", pa.string()), ("file_a", pa.string()), ("file_b", pa.string()),
    ("ordinary_joint_count_chunk", pa.int64()), ("merge_joint_count_chunk", pa.int64()),
])


FILE_STATS_SCHEMA = pa.schema([
    ("repository", pa.string()), ("file_path", pa.string()), ("population_hash", pa.string()),
    ("commit_count", pa.int64()), ("ordinary_commit_count", pa.int64()), ("merge_commit_count", pa.int64()),
    ("first_seen_commit", pa.string()), ("last_seen_commit", pa.string()),
    ("first_seen_time", pa.string()), ("last_seen_time", pa.string()),
    ("additions_total", pa.int64()), ("deletions_total", pa.int64()),
    ("rename_events", pa.int64()), ("deletion_events", pa.int64()), ("copy_events", pa.int64()),
])

COCHANGE_SCHEMA = pa.schema([
    ("repository", pa.string()), ("file_a", pa.string()), ("file_b", pa.string()),
    ("population_hash", pa.string()), ("ordinary_joint_commit_count", pa.int64()), ("merge_joint_commit_count", pa.int64()), ("joint_commit_count", pa.int64()),
    ("file_a_commit_count", pa.int64()), ("file_b_commit_count", pa.int64()),
    ("union_commit_count", pa.int64()), ("cochange_jaccard", pa.float64()),
])

MANIFEST_SCHEMA = pa.schema([
    ("repository", pa.string()),
    ("population_hash", pa.string()),
    ("base_commit_full", pa.string()),
    ("cache_path", pa.string()),

    ("extraction_status", pa.string()),
    ("commits_scanned", pa.int64()),
    ("ordinary_commits", pa.int64()),
    ("merge_commits", pa.int64()),
    ("unique_files", pa.int64()),

    ("cochange_pairs", pa.int64()),
    ("pair_events", pa.int64()),
    ("elapsed_seconds", pa.float64()),

    ("error_class", pa.string()),
    ("error_message", pa.string()),
])
