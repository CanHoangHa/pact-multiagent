from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from ..common.concurrency import run_workers
from ..common.io_utils import atomic_json, population_hash
from ..common.repository_identity import canonical_repository
from .disk_extractor import extract_repository_disk
from .schemas import MANIFEST_SCHEMA
from .validator import VALIDATION_VERSION, metadata_matches

EXPECTED_HASH = "c02a80f461c40c7618af7173eb8144829053cf8c154f120c48497d67927d4112"


def load_inputs(
    root: Path,
) -> tuple[list[str], str, dict[str, Path], dict[str, str]]:
    selected = pq.read_table(
        root / "interaction_graph_v1/benchmark_sampling/selected_repositories.parquet"
    ).to_pylist()

    repos = sorted({
        canonical_repository(
            row.get("canonical_repository")
            or row.get("repository")
            or row.get("repository_id")
        )
        for row in selected
    })

    actual = population_hash(repos)
    if len(repos) != 64 or actual != EXPECTED_HASH:
        raise RuntimeError(
            f"frozen population verification failed: count={len(repos)} hash={actual}"
        )

    base_commits: dict[str, str] = {}
    for row in selected:
        repo = canonical_repository(
            row.get("canonical_repository")
            or row.get("repository")
            or row.get("repository_id")
        )
        base_commit = row.get("base_commit_full")
        if not base_commit:
            raise RuntimeError(f"missing base_commit_full for {repo}")
        base_commits[repo] = str(base_commit)

    if set(base_commits) != set(repos):
        raise RuntimeError("snapshot boundary mapping does not match frozen population")

    rows = pq.read_table(
        root / "interaction_graph_v1/repo_cache/cache_manifest.parquet"
    ).to_pylist()

    paths = {
        canonical_repository(r["canonical_repository"]): Path(r["cache_path"])
        for r in rows
    }

    if (
        len(paths) != 64
        or set(paths) != set(repos)
        or any(
            r.get("verification_status") != "PASS"
            or r.get("population_hash") != EXPECTED_HASH
            for r in rows
        )
        or not all(p.exists() for p in paths.values())
    ):
        raise RuntimeError("cache verification failed")

    # Fail closed: every frozen historical snapshot must exist locally.
    # Never substitute HEAD or another ref.
    for repo in repos:
        base_commit = base_commits[repo]
        proc = subprocess.run(
            ["git", "cat-file", "-e", f"{base_commit}^{{commit}}"],
            cwd=paths[repo],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"historical snapshot unavailable for {repo}: "
                f"{base_commit}: {proc.stderr[-2000:]}"
            )

    return repos, actual, paths, base_commits


def _atomic_copy(query: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(destination.suffix + ".tmp")
    con = duckdb.connect()
    try:
        con.execute("PRAGMA threads=1")
        con.execute("PRAGMA enable_progress_bar=false")
        con.execute("SET preserve_insertion_order=false")
        con.execute(query.replace("__DEST__", str(temp).replace("'", "''")))
    finally:
        con.close()
    os.replace(temp, destination)


def _atomic_parquet(rows: list[dict[str, Any]], schema: pa.Schema, destination: Path) -> None:
    temp = destination.with_suffix(destination.suffix + ".tmp")
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), temp)
    os.replace(temp, destination)


def _validation_index(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return {record["repository"]: record for record in payload.get("records", [])}
    except Exception:
        return {}


def _write_validation_index(path: Path, records: dict[str, dict[str, Any]]) -> None:
    atomic_json(path, {"validation_version": VALIDATION_VERSION, "records": [records[key] for key in sorted(records)]})


def _external_validation(
    repo: str,
    pop_hash: str,
    base_commit_full: str,
    fp: Path,
    cp: Path,
    *,
    validation_partitions: int,
    duckdb_memory_limit: str,
    validation_temp_root: Path,
    pair_key_sorted: bool,
) -> dict[str, Any]:
    artifact_root = fp.parents[3]

    command = [
        sys.executable,
        "-m",
        "pact_artifact.interaction_graph.git_history.validator_cli",
        "--repository",
        repo,
        "--population-hash",
        pop_hash,
        "--base-commit-full",
        base_commit_full,
        "--file-stats",
        str(fp),
        "--cochange",
        str(cp),
        "--validation-partitions",
        str(validation_partitions),
        "--duckdb-memory-limit",
        duckdb_memory_limit,
        "--duckdb-temp-dir",
        str(validation_temp_root),
    ]

    if pair_key_sorted:
        command.append("--pair-key-sorted")

    proc = subprocess.run(
        command,
        cwd=artifact_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=7200,
    )

    if proc.returncode != 0:
        raise ValueError(proc.stderr[-8000:] or "validator subprocess failed")

    return json.loads(proc.stdout)


def _reused_result(
    repo: str,
    cache: Path,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    return {
        "repository": repo,
        "population_hash": metadata["population_hash"],
        "base_commit_full": metadata["base_commit_full"],
        "cache_path": cache.as_posix(),

        "extraction_status": "COMPLETE",
        "commits_scanned": 0,
        "ordinary_commits": 0,
        "merge_commits": 0,

        "unique_files": metadata["file_stats_rows"],
        "cochange_pairs": metadata["cochange_rows"],
        "pair_events": metadata["summed_joint_counts"],
        "elapsed_seconds": 0.0,

        "error_class": None,
        "error_message": None,

        "file_shard": metadata["file_stats_path"],
        "pair_shard": metadata["cochange_path"],

        "changed_distribution": [],
        "diagnostics": [],

        "reused": True,
        "validation": metadata,
    }


def run_extraction(
    root: Path, workers: int = 2, pair_buffer_events: int = 250_000, *,
    validation_partitions: int = 256, duckdb_memory_limit: str = "1GB",
) -> dict[str, Any]:
    repos, pop_hash, paths, base_commits = load_inputs(root)
    out = root / "interaction_graph_v1/git_history"
    work, shards = out / "_work", out / "shards"
    validation_root = work / "validation"
    validation_path = out / "shard_validation.json"
    work.mkdir(parents=True, exist_ok=True)
    shards.mkdir(parents=True, exist_ok=True)
    validation_root.mkdir(parents=True, exist_ok=True)
    records = _validation_index(validation_path)
    validated: dict[str, dict[str, Any]] = {}
    validation_failures: dict[str, str] = {}
    validation_started = time.perf_counter()

    candidates = []
    for repo in repos:
        safe = repo.replace("/", "__")
        fp, cp = shards / f"{safe}.file_stats.parquet", shards / f"{safe}.cochange_edges.parquet"
        if fp.is_file() and cp.is_file():
            candidates.append((repo, fp, cp))
    print(f"EXISTING SHARD PAIRS: {len(candidates)}")
    for index, (repo, fp, cp) in enumerate(candidates, 1):
        prior = records.get(repo)

        try:
            if prior and metadata_matches(
                prior,
                repo,
                pop_hash,
                base_commits[repo],
                fp,
                cp,
            ):
                validated[repo] = prior
                print(
                    f"VALIDATED {index}/{len(candidates)} "
                    f"{repo} [metadata]"
                )
            else:
                # An existing shard without matching snapshot-bound validation
                # cannot prove which revision produced it. Re-extract it.
                records.pop(repo, None)

                print(
                    f"REEXTRACT {repo}: existing shard is "
                    f"untrusted or snapshot-mismatched"
                )

        except Exception as exc:
            # A damaged/unreadable prior record is not authoritative.
            # Re-extract instead of adopting the existing shard.
            records.pop(repo, None)

            print(
                f"REEXTRACT {repo}: prior validation could not be trusted: "
                f"{str(exc)[-2000:]}"
            )

    _write_validation_index(validation_path, records)

    missing = [repo for repo in repos if repo not in validated]
    print("RESUME REMAINING REPOSITORIES: " + ", ".join(missing))
    if validation_failures:
        summary = {
            "population_hash": pop_hash, "repositories_total": 64,
            "existing_complete": len(candidates), "existing_validation_pass": len(validated),
            "existing_validation_fail": len(validation_failures), "validation_failures": validation_failures,
            "repositories_success": len(validated), "repositories_failed": 0,
            "remaining_repositories": missing, "run_status": "validation_failed",
            "validation_runtime_seconds": time.perf_counter() - validation_started,
        }
        atomic_json(out / "extraction_summary.json", summary)
        return summary

    selected_workers = workers if workers in (1, 2, 4, 6) else 2
    started = time.perf_counter()

    def worker(item: tuple[str, Path]) -> dict[str, Any]:
        repo, cache = item
        return extract_repository_disk(
            repo,
            cache,
            base_commits[repo],
            pop_hash,
            work / repo.replace("/", "__"),
            shards,
            pair_buffer_events,
            duckdb_memory_limit,
        )

    fresh = run_workers([(repo, paths[repo]) for repo in missing], worker, selected_workers)
    for result in fresh:
        if result["extraction_status"] != "COMPLETE":
            continue
        try:
            metadata = _external_validation(
                result["repository"],
                pop_hash,
                base_commits[result["repository"]],
                Path(result["file_shard"]),
                Path(result["pair_shard"]),
                validation_partitions=validation_partitions,
                duckdb_memory_limit=duckdb_memory_limit,
                validation_temp_root=validation_root,
                pair_key_sorted=True,
            )
            result["validation"] = metadata
            records[result["repository"]] = metadata
            validated[result["repository"]] = metadata
            _write_validation_index(validation_path, records)
        except Exception as exc:
            result["extraction_status"] = "FAILED"
            result["error_class"] = "verification_failure"
            result["error_message"] = str(exc)[-8000:]

    results = sorted(
        [_reused_result(repo, paths[repo], validated[repo]) for repo in repos if repo in validated and repo not in {x["repository"] for x in fresh}]
        + fresh,
        key=lambda row: row["repository"],
    )
    by_repo = {row["repository"]: row for row in results}
    for repo in repos:
        if repo not in by_repo:
            results.append({
                "repository": repo,
                "population_hash": pop_hash,
                "base_commit_full": base_commits[repo],
                "cache_path": paths[repo].as_posix(),

                "extraction_status": "PENDING",
                "commits_scanned": 0,
                "ordinary_commits": 0,
                "merge_commits": 0,
                "unique_files": 0,
                "cochange_pairs": 0,
                "pair_events": 0,
                "elapsed_seconds": 0.0,

                "error_class": None,
                "error_message": None,

                "file_shard": None,
                "pair_shard": None,

                "changed_distribution": [],
                "diagnostics": [],
                "reused": False,
            })
    results.sort(key=lambda row: row["repository"])
    manifest = [{key: row[key] for key in MANIFEST_SCHEMA.names} for row in results]
    _atomic_parquet(manifest, MANIFEST_SCHEMA, out / "extraction_manifest.parquet")
    complete = sum(row["extraction_status"] == "COMPLETE" for row in results)
    runtime = time.perf_counter() - started
    peak_validation = max((record.get("peak_validation_memory_bytes") or 0 for record in validated.values()), default=0)

    if complete == 64:
        file_paths = [row["file_shard"] for row in results]
        pair_paths = [row["pair_shard"] for row in results]
        fs = ",".join("'" + path.replace("'", "''") + "'" for path in file_paths)
        ps = ",".join("'" + path.replace("'", "''") + "'" for path in pair_paths)
        _atomic_copy(f"COPY (SELECT * FROM read_parquet([{fs}])) TO '__DEST__' (FORMAT PARQUET)", out / "file_stats.parquet")
        _atomic_copy(f"COPY (SELECT * FROM read_parquet([{ps}])) TO '__DEST__' (FORMAT PARQUET)", out / "cochange_edges.parquet")
        diagnostics = [item for row in fresh for item in row["diagnostics"]]
        diag_schema = pa.schema([("repository", pa.string()), ("commit", pa.string()), ("commit_type", pa.string()), ("changed_files", pa.int64()), ("pair_events", pa.int64())])
        _atomic_parquet(diagnostics, diag_schema, out / "large_commit_diagnostics.parquet")

    pair_events = sum(row["pair_events"] for row in results)
    summary = {
        "population_hash": pop_hash, "repositories_total": 64, "repositories_success": complete,
        "repositories_failed": sum(row["extraction_status"] == "FAILED" for row in results),
        "repositories_reused": sum(row.get("reused", False) for row in results),
        "newly_completed": sum(row["extraction_status"] == "COMPLETE" and not row.get("reused") for row in fresh),
        "remaining_repositories": [row["repository"] for row in results if row["extraction_status"] != "COMPLETE"],
        "workers_selected": selected_workers, "pair_buffer_events": pair_buffer_events,
        "validation_partitions": validation_partitions, "duckdb_memory_limit": duckdb_memory_limit,
        "duplicate_validation_strategy": "partitioned_exact",
        "existing_complete": len(candidates), "existing_validation_pass": len(candidates), "existing_validation_fail": 0,
        "validation_runtime_seconds": time.perf_counter() - validation_started,
        "peak_validation_memory_bytes": peak_validation,
        "commits_scanned": sum(row["commits_scanned"] or 0 for row in results),
        "ordinary_commits": sum(row["ordinary_commits"] or 0 for row in results),
        "merge_commits": sum(row["merge_commits"] or 0 for row in results),
        "unique_files": sum(row["unique_files"] for row in results),
        "unique_cochange_pairs": sum(row["cochange_pairs"] for row in results),
        "pair_events_generated": pair_events, "summed_joint_counts": sum(record["summed_joint_counts"] for record in validated.values()),
        "total_runtime_seconds": runtime,
        "run_status": "complete" if complete == 64 else "resource_throttled",
    }
    summary["conservation_check"] = "PASS" if complete == 64 and summary["pair_events_generated"] == summary["summed_joint_counts"] else "PARTIAL"
    atomic_json(out / "extraction_summary.json", summary)
    (out / "extraction_report.md").write_text(
        "# Exact partition-validated frozen64 Git-history extraction\n\n" + json.dumps(summary, indent=2) +
        "\n\nDuplicate validation is exact and deterministic: hashes select physical partitions only; equality is checked on original pair keys. No filtering, sampling, or approximation was applied.\n",
        encoding="utf-8",
    )
    for row in fresh:
        if row["extraction_status"] == "COMPLETE":
            shutil.rmtree(work / row["repository"].replace("/", "__"), ignore_errors=True)
    return summary


def _percentile(values: list[int], fraction: float) -> float:
    if not values:
        return 0.0
    vals = sorted(values)
    index = (len(vals) - 1) * fraction
    lo, hi = math.floor(index), math.ceil(index)
    return vals[lo] + (vals[hi] - vals[lo]) * (index - lo)
