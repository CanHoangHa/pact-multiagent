from __future__ import annotations

import itertools
import os
import shutil
import stat
import time
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .aggregate import reduce_pairs
from .extractor import stream_commits
from .file_stats import FileAccumulator, update_file_stats
from .schemas import FILE_STATS_SCHEMA
from .spill import PairSpillBuffer


def _remove_readonly(function, path: str, error_info) -> None:
    """Retry cleanup after clearing a readonly temporary chunk on Windows."""

    error = error_info[1]
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def _atomic_table(rows: list[dict[str, Any]], schema: pa.Schema, path: Path) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), temp)
    os.replace(temp, path)


def extract_repository_disk(repository: str, cache_path: Path, base_commit: str,
                            population_hash: str, work_dir: Path, shard_dir: Path,
                            pair_buffer_events: int,
                            duckdb_memory_limit: str = "1GB") -> dict[str, Any]:
    started = time.perf_counter()
    pair_work = work_dir / "pair_chunks"
    if pair_work.exists():
        shutil.rmtree(pair_work, onerror=_remove_readonly)
    pair_work.mkdir(parents=True, exist_ok=True)
    stats: dict[str, FileAccumulator] = {}
    spill = PairSpillBuffer(repository, pair_work, pair_buffer_events)
    changed_distribution: list[int] = []
    diagnostics: list[dict[str, Any]] = []
    commits = ordinary = merges = pair_events = 0
    try:
        for commit in stream_commits(cache_path, base_commit):
            merge = commit.is_merge
            commits += 1; merges += int(merge); ordinary += int(not merge)
            changed = update_file_stats(stats, commit)
            changed_distribution.append(len(changed))
            events = len(changed) * (len(changed) - 1) // 2
            pair_events += events
            diagnostics.append({"repository": repository, "commit": commit.commit,
                                "commit_type": "merge" if merge else "ordinary",
                                "changed_files": len(changed), "pair_events": events})
            spill.add_many(itertools.combinations(sorted(changed), 2), merge)
        spill.flush()
        safe = repository.replace("/", "__")
        shard_dir.mkdir(parents=True, exist_ok=True)
        file_shard = shard_dir / f"{safe}.file_stats.parquet"
        pair_shard = shard_dir / f"{safe}.cochange_edges.parquet"
        file_rows = [{"repository": repository, "file_path": path, "population_hash": population_hash,
                      **vars(acc)} for path, acc in sorted(stats.items())]
        _atomic_table(file_rows, FILE_STATS_SCHEMA, file_shard)
        reduce_pairs(spill.chunks, file_shard, pair_shard, population_hash,
                     memory_limit=duckdb_memory_limit, temp_dir=work_dir / "duckdb_reduce")
        return {
            "repository": repository,
            "population_hash": population_hash,
            "base_commit_full": base_commit,
            "cache_path": cache_path.as_posix(),
            "extraction_status": "COMPLETE",
            "commits_scanned": commits,
            "ordinary_commits": ordinary,
            "merge_commits": merges,
            "unique_files": len(file_rows),
            "cochange_pairs": pq.read_metadata(pair_shard).num_rows,
            "pair_events": pair_events,
            "elapsed_seconds": time.perf_counter() - started,
            "error_class": None,
            "error_message": None,
            "file_shard": file_shard.as_posix(),
            "pair_shard": pair_shard.as_posix(),
            "changed_distribution": changed_distribution,
            "diagnostics": diagnostics,
            "reused": False,
        }
    except (MemoryError, duckdb.OutOfMemoryException) as exc:
        error_class = "memory"
        message = str(exc)
    except OSError as exc:
        error_class = "local_io"; message = str(exc)
    except ValueError as exc:
        error_class = "parse_failure"; message = str(exc)
    except Exception as exc:
        error_class = "unknown"; message = repr(exc)
    return {
            "repository": repository,
            "population_hash": population_hash,
            "base_commit_full": base_commit,
            "cache_path": cache_path.as_posix(),
            "extraction_status": "FAILED",
            "commits_scanned": commits,
            "ordinary_commits": ordinary,
            "merge_commits": merges,
            "unique_files": len(stats),
            "cochange_pairs": 0,
            "pair_events": pair_events,
            "elapsed_seconds": time.perf_counter() - started,
            "error_class": error_class,
            "error_message": message[-4000:],
            "file_shard": None,
            "pair_shard": None,
            "changed_distribution": changed_distribution,
            "diagnostics": diagnostics,
            "reused": False
        }
