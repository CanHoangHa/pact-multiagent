from __future__ import annotations

import pyarrow as pa


SCHEMA = pa.schema([
    ("repository", pa.string()), ("canonical_repository", pa.string()),
    ("cache_path", pa.string()), ("population_hash", pa.string()),
    ("cache_status", pa.string()), ("clone_status", pa.string()),
    ("fetch_status", pa.string()), ("verification_status", pa.string()),
    ("head_commit", pa.string()), ("head_ref", pa.string()),
    ("cache_size_bytes", pa.int64()), ("elapsed_seconds", pa.float64()),
    ("retry_count", pa.int32()), ("error_class", pa.string()),
    ("error_retryable", pa.bool_()), ("error_message", pa.string()),
    ("verified_at", pa.string()), ("repository_cache_eligible", pa.bool_()),
])
