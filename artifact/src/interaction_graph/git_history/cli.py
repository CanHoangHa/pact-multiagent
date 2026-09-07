from __future__ import annotations

import argparse
from pathlib import Path
from .runner import run_extraction


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract raw Git-history and co-change signals from frozen64 mirrors")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--pair-buffer-events", type=int, default=250_000)
    parser.add_argument("--validation-partitions", type=int, default=256)
    parser.add_argument("--duckdb-memory-limit", default="1GB")
    args = parser.parse_args()
    summary = run_extraction(
        Path(__file__).resolve().parents[3], args.workers, args.pair_buffer_events,
        validation_partitions=args.validation_partitions,
        duckdb_memory_limit=args.duckdb_memory_limit,
    )
    print("FROZEN64 GIT-HISTORY EXTRACTION")
    print(f"population_hash: {summary['population_hash']}")
    print("repositories: 64")
    print(f"success: {summary['repositories_success']}")
    print(f"failed: {summary['repositories_failed']}")
    print(f"workers_selected: {summary['workers_selected']}")

    for key in (
        "commits_scanned",
        "ordinary_commits",
        "merge_commits",
        "unique_files",
        "unique_cochange_pairs",
        "pair_events_generated",
        "summed_joint_counts",
        "total_runtime_seconds",
        "conservation_check",
        "run_status",
    ):
        if key in summary:
            print(f"{key}: {summary[key]}")


if __name__ == "__main__":
    main()
