from __future__ import annotations

import argparse
import json
from pathlib import Path

from .repository_cache import run


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the exact frozen64 repository-history cache")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--min-free-disk-gib", type=float, default=20.0)
    parser.add_argument("--max-cache-gib", type=float, default=100.0)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--limit", type=int, default=None, help="bounded smoke limit; omit for all 64")
    parser.add_argument("--artifact-root", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--manifest", type=Path, default=None)
    args = parser.parse_args()
    artifact_root = args.artifact_root.resolve()
    manifest = args.manifest or artifact_root / "interaction_graph_v1/benchmark_sampling/selected_repositories.parquet"
    summary, _ = run(artifact_root=artifact_root, manifest_path=manifest.resolve(), workers=args.workers,
                     min_free_disk_gib=args.min_free_disk_gib, max_cache_gib=args.max_cache_gib,
                     refresh=args.refresh, retries=args.retries, limit=args.limit)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
