from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .schemas import COCHANGE_SCHEMA, FILE_STATS_SCHEMA

VALIDATION_VERSION = "partitioned-exact-v2-snapshot-bound"
DEFAULT_VALIDATION_PARTITIONS = 256
DEFAULT_DUCKDB_MEMORY_LIMIT = "1GB"


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _peak_process_memory_bytes() -> int | None:
    try:
        import psutil
        info = psutil.Process(os.getpid()).memory_info()
        return int(getattr(info, "peak_wset", info.rss))
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.PeakWorkingSetSize)
        except Exception:
            pass
    return None


def _footer(path: Path, expected: pa.Schema) -> tuple[Any, str]:
    if not path.is_file():
        raise ValueError(f"missing shard: {path}")
    try:
        parquet = pq.ParquetFile(path)
    except Exception as exc:
        raise ValueError(f"unreadable Parquet shard {path}: {exc}") from exc
    actual = parquet.schema_arrow
    missing = set(expected.names) - set(actual.names)
    if missing:
        raise ValueError(f"missing columns {sorted(missing)} in {path.name}")
    wrong_types = {
        field.name: (str(actual.field(field.name).type), str(field.type))
        for field in expected
        if actual.field(field.name).type != field.type
    }
    if wrong_types:
        raise ValueError(f"wrong column types in {path.name}: {wrong_types}")
    return parquet.metadata, _checksum(path)


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _connection(memory_limit: str, temp_dir: Path) -> duckdb.DuckDBPyConnection:
    temp_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("PRAGMA threads=1")
    con.execute("PRAGMA enable_progress_bar=false")
    con.execute("SET preserve_insertion_order=false")
    con.execute(f"SET memory_limit='{memory_limit.replace(chr(39), '')}'")
    con.execute(f"SET temp_directory='{_sql_path(temp_dir)}'")
    return con


def pair_partition(repository: str, file_a: str, file_b: str, partitions: int) -> int:
    """Return DuckDB's deterministic partition for a canonical pair key."""
    if partitions < 1:
        raise ValueError("validation_partitions must be positive")
    con = duckdb.connect()
    try:
        return int(con.execute("SELECT hash(?, ?, ?) % ?", [repository, file_a, file_b, partitions]).fetchone()[0])
    finally:
        con.close()


def _stream_adjacent_keys(path: Path, columns: list[str], require_sorted: bool) -> bool:
    """Return whether a duplicate exists using bounded Arrow record batches."""
    previous: tuple[str, ...] | None = None
    for batch in pq.ParquetFile(path).iter_batches(columns=columns, batch_size=65_536):
        values = batch.to_pydict()
        for current in zip(*(values[column] for column in columns)):
            key = tuple(current)
            if previous is not None:
                if key == previous:
                    return True
                if require_sorted and key < previous:
                    raise ValueError(f"pair_key_sorted metadata is false: {key!r} follows {previous!r}")
            previous = key
    return False


def _external_sort_duplicate_check(
    source_files: Iterable[Path], columns: list[str], temp_dir: Path, memory_limit: str
) -> bool:
    sorted_path = temp_dir / "sorted_keys.parquet"
    sources = ",".join(f"'{_sql_path(path)}'" for path in source_files)
    keys = ", ".join(columns)
    con = _connection(memory_limit, temp_dir / "duckdb_sort")
    try:
        con.execute(
            f"COPY (SELECT {keys} FROM read_parquet([{sources}]) ORDER BY {keys}) "
            f"TO '{_sql_path(sorted_path)}' (FORMAT PARQUET)"
        )
    finally:
        con.close()
    return _stream_adjacent_keys(sorted_path, columns, require_sorted=True)


def _partitioned_duplicate_check(
    pair_path: Path,
    partitions: int,
    temp_dir: Path,
    memory_limit: str,
) -> tuple[bool, str]:
    """Exact uniqueness check with bounded per-bucket hash state.

    Hashing chooses a bucket only. Equality is always decided by GROUP BY over
    the original strings, so hash collisions cannot create false positives or
    hide duplicates.
    """
    if partitions < 1:
        raise ValueError("validation_partitions must be positive")
    bucket_root = temp_dir / "pair_buckets"
    con = _connection(memory_limit, temp_dir / "duckdb_partition")
    try:
        con.execute(
            "COPY (SELECT repository, file_a, file_b, "
            f"(hash(repository, file_a, file_b) % {int(partitions)})::INTEGER AS validation_bucket "
            f"FROM read_parquet('{_sql_path(pair_path)}')) "
            f"TO '{_sql_path(bucket_root)}' "
            "(FORMAT PARQUET, PARTITION_BY (validation_bucket), OVERWRITE_OR_IGNORE true)"
        )
    finally:
        con.close()

    for bucket in range(partitions):
        files = sorted((bucket_root / f"validation_bucket={bucket}").glob("*.parquet"))
        if not files:
            continue
        sources = ",".join(f"'{_sql_path(path)}'" for path in files)
        bucket_temp = temp_dir / f"duckdb_bucket_{bucket:04d}"
        con = _connection(memory_limit, bucket_temp)
        try:
            duplicate = bool(con.execute(
                "SELECT EXISTS(SELECT 1 FROM "
                f"read_parquet([{sources}]) GROUP BY repository, file_a, file_b "
                "HAVING COUNT(*) > 1 LIMIT 1)"
            ).fetchone()[0])
        except duckdb.OutOfMemoryException:
            con.close()
            duplicate = _external_sort_duplicate_check(
                files, ["repository", "file_a", "file_b"], temp_dir / f"sort_bucket_{bucket:04d}", memory_limit
            )
        finally:
            try:
                con.close()
            except Exception:
                pass
        if duplicate:
            return True, "partitioned_exact"
        shutil.rmtree(bucket_temp, ignore_errors=True)
    return False, "partitioned_exact"


def metadata_matches(
    record: dict[str, Any], repository: str, population_hash: str, base_commit_full: str, file_path: Path, pair_path: Path
) -> bool:
    """Trust prior COMPLETE validation only when content identity still matches."""
    if record.get("status") != "COMPLETE" or record.get("validation_version") != VALIDATION_VERSION:
        return False
    if record.get("repository") != repository or record.get("population_hash") != population_hash:
        return False
    if record.get("base_commit_full") != base_commit_full:
        return False
    if Path(record.get("file_stats_path", "")).resolve() != file_path.resolve():
        return False
    if Path(record.get("cochange_path", "")).resolve() != pair_path.resolve():
        return False
    if not file_path.is_file() or not pair_path.is_file():
        return False
    if record.get("file_stats_size_bytes") != file_path.stat().st_size or record.get("cochange_size_bytes") != pair_path.stat().st_size:
        return False
    return record.get("file_stats_checksum") == _checksum(file_path) and record.get("cochange_checksum") == _checksum(pair_path)


def validate_shard_pair(
    repository: str,
    population_hash: str,
    base_commit_full: str,
    file_path: Path,
    pair_path: Path,
    *,
    validation_partitions: int = DEFAULT_VALIDATION_PARTITIONS,
    duckdb_memory_limit: str = DEFAULT_DUCKDB_MEMORY_LIMIT,
    validation_temp_root: Path | None = None,
    pair_key_sorted: bool = False,
) -> dict[str, Any]:
    if not base_commit_full:
        raise ValueError("base_commit_full must be non-empty")

    fm, fsum = _footer(file_path, FILE_STATS_SCHEMA)
    pm, psum = _footer(pair_path, COCHANGE_SCHEMA)

    if fm.num_rows <= 0 or pm.num_rows <= 0:
        raise ValueError("empty final shard")

    root = validation_temp_root or pair_path.parent.parent / "_work" / "validation"
    root.mkdir(parents=True, exist_ok=True)

    temp_dir = Path(
        tempfile.mkdtemp(
            prefix="shard_validate_",
            dir=root,
        )
    )

    try:
        con = _connection(
            duckdb_memory_limit,
            temp_dir / "duckdb_scalar",
        )

        try:
            f = tuple(
                con.execute(
                    "SELECT "
                    "COUNT(DISTINCT population_hash), "
                    "MIN(population_hash), "
                    "MAX(population_hash), "
                    "COUNT(*), "
                    "COUNT(DISTINCT file_path), "
                    "MIN(commit_count), "
                    "COUNT(DISTINCT repository), "
                    "MIN(repository), "
                    "MAX(repository) "
                    "FROM read_parquet(?)",
                    [str(file_path)],
                ).fetchone()
            )

            c = tuple(
                con.execute(
                    "SELECT "
                    "COUNT(*), "
                    "MIN(file_a < file_b), "
                    "MIN(file_a <> file_b), "
                    "MIN(joint_commit_count), "
                    "MIN(file_a_commit_count-joint_commit_count), "
                    "MIN(file_b_commit_count-joint_commit_count), "
                    "MIN(joint_commit_count-ordinary_joint_commit_count-merge_joint_commit_count), "
                    "MAX(joint_commit_count-ordinary_joint_commit_count-merge_joint_commit_count), "
                    "COUNT(DISTINCT population_hash), "
                    "MIN(population_hash), "
                    "MAX(population_hash), "
                    "COUNT(DISTINCT repository), "
                    "MIN(repository), "
                    "MAX(repository), "
                    "COALESCE(SUM(joint_commit_count),0) "
                    "FROM read_parquet(?)",
                    [str(pair_path)],
                ).fetchone()
            )
        finally:
            con.close()

        if (
            f[:3] != (1, population_hash, population_hash)
            or f[3] != fm.num_rows
            or f[4] != fm.num_rows
            or f[5] <= 0
            or f[6:9] != (1, repository, repository)
        ):
            raise ValueError(f"file-stat invariant failed: {f}")

        if (
            c[0] != pm.num_rows
            or c[1] is not True
            or c[2] is not True
            or c[3] <= 0
            or c[4] < 0
            or c[5] < 0
            or c[6] != 0
            or c[7] != 0
            or c[8:11] != (1, population_hash, population_hash)
            or c[11:14] != (1, repository, repository)
        ):
            raise ValueError(f"co-change scalar invariant failed: {c}")

        if pair_key_sorted:
            duplicate = _stream_adjacent_keys(
                pair_path,
                ["repository", "file_a", "file_b"],
                require_sorted=True,
            )
            strategy = "sorted_streaming"
        else:
            duplicate, strategy = _partitioned_duplicate_check(
                pair_path,
                validation_partitions,
                temp_dir,
                duckdb_memory_limit,
            )

        if duplicate:
            raise ValueError("co-change duplicate pair invariant failed")

        peak_memory = _peak_process_memory_bytes()

        return {
            "repository": repository,
            "population_hash": population_hash,
            "base_commit_full": base_commit_full,

            "file_stats_path": str(file_path.resolve()),
            "file_stats_size_bytes": file_path.stat().st_size,
            "file_stats_rows": fm.num_rows,
            "file_stats_checksum": fsum,

            "cochange_path": str(pair_path.resolve()),
            "cochange_size_bytes": pair_path.stat().st_size,
            "cochange_rows": pm.num_rows,
            "cochange_checksum": psum,

            "pair_events_generated": int(c[14]),
            "summed_joint_counts": int(c[14]),

            "pair_key_sorted": pair_key_sorted,
            "duplicate_validation_strategy": strategy,
            "validation_partitions": validation_partitions,
            "peak_validation_memory_bytes": peak_memory,

            "validated_at": datetime.now(timezone.utc).isoformat(),
            "validation_version": VALIDATION_VERSION,
            "status": "COMPLETE",
        }

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)