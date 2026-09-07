from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import duckdb


def atomic_copy(query: str, destination: Path, *, memory_limit: str = "512MB", temp_dir: Path | None = None) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=destination.stem + "_", suffix=".parquet.tmp", dir=destination.parent)
    os.close(fd)
    temp = Path(name)
    duckdb_temp = temp_dir or destination.parent / "_duckdb_work"
    duckdb_temp.mkdir(parents=True, exist_ok=True)
    try:
        connection = duckdb.connect()
        try:
            connection.execute("PRAGMA threads=1")
            connection.execute("PRAGMA enable_progress_bar=false")
            connection.execute("SET preserve_insertion_order=false")
            connection.execute(f"SET memory_limit='{memory_limit.replace(chr(39), '')}'")
            connection.execute(f"SET temp_directory='{str(duckdb_temp.resolve()).replace(chr(92), '/').replace(chr(39), chr(39) * 2)}'")
            connection.execute(query.replace("__DEST__", str(temp).replace("'", "''")))
        finally:
            connection.close()
        os.replace(temp, destination)
    finally:
        if temp.exists():
            temp.unlink()
        shutil.rmtree(duckdb_temp, ignore_errors=True)


def reduce_pairs(chunks: list[Path], file_stats: Path, destination: Path, population_hash: str, *,
                 memory_limit: str = "512MB", temp_dir: Path | None = None) -> None:
    if not chunks:
        raise ValueError("cannot reduce an empty pair chunk set")
    files = ",".join("'" + str(x).replace("'", "''") + "'" for x in chunks)
    stats = str(file_stats).replace("'", "''")
    query = f"""COPY (
      WITH reduced AS (
        SELECT repository, file_a, file_b,
          SUM(ordinary_joint_count_chunk)::BIGINT AS ordinary_joint_commit_count,
          SUM(merge_joint_count_chunk)::BIGINT AS merge_joint_commit_count
        FROM read_parquet([{files}]) GROUP BY repository, file_a, file_b
      ), counted AS (
        SELECT r.*, f1.commit_count AS file_a_commit_count, f2.commit_count AS file_b_commit_count
        FROM reduced r JOIN read_parquet('{stats}') f1 ON f1.repository=r.repository AND f1.file_path=r.file_a
        JOIN read_parquet('{stats}') f2 ON f2.repository=r.repository AND f2.file_path=r.file_b
      ) SELECT repository, file_a, file_b,
        '__HASH__' AS population_hash,
        ordinary_joint_commit_count, merge_joint_commit_count,
        ordinary_joint_commit_count + merge_joint_commit_count AS joint_commit_count,
        file_a_commit_count, file_b_commit_count,
        file_a_commit_count + file_b_commit_count - (ordinary_joint_commit_count + merge_joint_commit_count) AS union_commit_count,
        (ordinary_joint_commit_count + merge_joint_commit_count)::DOUBLE /
          (file_a_commit_count + file_b_commit_count - (ordinary_joint_commit_count + merge_joint_commit_count)) AS cochange_jaccard
      FROM counted
      ORDER BY repository, file_a, file_b
    ) TO '__DEST__' (FORMAT PARQUET)"""
    atomic_copy(query.replace("__HASH__", population_hash.replace("'", "''")), destination,
                memory_limit=memory_limit, temp_dir=temp_dir)
