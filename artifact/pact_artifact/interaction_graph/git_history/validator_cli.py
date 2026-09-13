from __future__ import annotations

import argparse
import json
from pathlib import Path

from .validator import validate_shard_pair


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument("--repository", required=True)
    parser.add_argument("--population-hash", required=True)
    parser.add_argument("--base-commit-full", required=True)

    parser.add_argument("--file-stats", required=True)
    parser.add_argument("--cochange", required=True)

    parser.add_argument(
        "--validation-partitions",
        type=int,
        default=256,
    )

    parser.add_argument(
        "--duckdb-memory-limit",
        default="1GB",
    )

    parser.add_argument(
        "--duckdb-temp-dir",
        type=Path,
    )

    parser.add_argument(
        "--pair-key-sorted",
        action="store_true",
    )

    args = parser.parse_args()

    result = validate_shard_pair(
        args.repository,
        args.population_hash,
        args.base_commit_full,
        Path(args.file_stats),
        Path(args.cochange),
        validation_partitions=args.validation_partitions,
        duckdb_memory_limit=args.duckdb_memory_limit,
        validation_temp_root=args.duckdb_temp_dir,
        pair_key_sorted=args.pair_key_sorted,
    )

    print(json.dumps(result))


if __name__ == "__main__":
    main()