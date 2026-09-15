"""Register verified full clones as the Frozen-64 Git-history cache."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ...data.maintenance.clone_repositories import safe_directory_name
from ..common.git_utils import run_git
from ..common.io_utils import atomic_json, directory_bytes, population_hash
from ..common.repository_identity import canonical_repository
from .cache_manifest import SCHEMA


class ExistingCacheError(ValueError):
    """Existing clone state cannot satisfy the frozen cache contract."""


def _write_manifest(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, suffix=".parquet.tmp", delete=False
    ) as stream:
        temporary = Path(stream.name)
    try:
        pq.write_table(
            pa.Table.from_pylist(rows, schema=SCHEMA), temporary, compression="zstd"
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def register_existing(
    *,
    selected_path: str | Path,
    resolutions_path: str | Path,
    repositories_root: str | Path,
    output_root: str | Path,
    expected_repositories: int = 64,
    expected_population_hash: str | None = None,
) -> dict[str, Any]:
    selected_path = Path(selected_path).resolve()
    resolutions_path = Path(resolutions_path).resolve()
    repositories_root = Path(repositories_root).resolve()
    output_root = Path(output_root).resolve()
    manifest_path = output_root / "cache_manifest.parquet"
    summary_path = output_root / "cache_summary.json"
    if manifest_path.exists() or summary_path.exists():
        raise ExistingCacheError(
            f"refusing to overwrite existing cache registration in {output_root}"
        )
    for path in (selected_path, resolutions_path):
        if not path.is_file():
            raise ExistingCacheError(f"input does not exist: {path}")
    selected = pq.read_table(selected_path).to_pylist()
    repositories = [canonical_repository(row["repository_id"]) for row in selected]
    if len(selected) != expected_repositories or len(set(repositories)) != len(selected):
        raise ExistingCacheError(
            f"expected {expected_repositories} unique selected repositories"
        )
    frozen_hash = population_hash(repositories)
    if (
        expected_population_hash is not None
        and frozen_hash != expected_population_hash
    ):
        raise ExistingCacheError(
            f"population hash mismatch: {frozen_hash} != {expected_population_hash}"
        )

    resolutions = pq.read_table(resolutions_path).to_pylist()
    resolution_index: dict[str, dict[str, Any]] = {}
    for row in resolutions:
        repository = canonical_repository(row["repository_id"])
        if repository in resolution_index:
            raise ExistingCacheError(f"duplicate resolution for {repository}")
        resolution_index[repository] = row

    started = time.perf_counter()
    verified_at = datetime.now(UTC).isoformat()
    records: list[dict[str, Any]] = []
    for row in sorted(selected, key=lambda value: value["repository_id"]):
        repository = canonical_repository(row["repository_id"])
        resolution = resolution_index.get(repository)
        if resolution is None or resolution.get("status") != "resolved_and_checked_out":
            raise ExistingCacheError(f"selected repository is unresolved: {repository}")
        base_commit = str(row.get("base_commit_full") or "")
        if base_commit != resolution.get("full_commit"):
            raise ExistingCacheError(
                f"selected/resolution commit mismatch for {repository}"
            )
        checkout = repositories_root / safe_directory_name(repository)
        if not (checkout / ".git").is_dir():
            raise ExistingCacheError(f"missing full clone for {repository}")
        head = run_git(["rev-parse", "HEAD^{commit}"], cwd=checkout)
        run_git(["cat-file", "-e", f"{base_commit}^{{commit}}"], cwd=checkout)
        traversal = run_git(["rev-list", "--max-count=2", base_commit], cwd=checkout)
        if head != base_commit or not traversal:
            raise ExistingCacheError(
                f"history or HEAD verification failed for {repository}"
            )
        records.append(
            {
                "repository": repository,
                "canonical_repository": repository,
                "cache_path": checkout.as_posix(),
                "population_hash": frozen_hash,
                "cache_status": "REUSED",
                "clone_status": "EXISTING_FULL_CLONE",
                "fetch_status": "NOT_NEEDED",
                "verification_status": "PASS",
                "head_commit": head,
                "head_ref": None,
                "cache_size_bytes": directory_bytes(checkout / ".git"),
                "elapsed_seconds": 0.0,
                "retry_count": 0,
                "error_class": None,
                "error_retryable": None,
                "error_message": None,
                "verified_at": verified_at,
                "repository_cache_eligible": True,
            }
        )

    _write_manifest(manifest_path, records)
    elapsed = time.perf_counter() - started
    summary = {
        "schema": "pact.interaction-graph-repository-cache/v1",
        "status": "PASS",
        "frozen_repositories": len(records),
        "requested_repositories": len(records),
        "population_hash": frozen_hash,
        "population_hash_method": (
            "sha256(sorted canonical repository IDs joined by LF plus terminal LF)"
        ),
        "source_manifest_path": selected_path.as_posix(),
        "source_resolutions_path": resolutions_path.as_posix(),
        "registration_mode": "verified_existing_original_full_clones",
        "cache_success": len(records),
        "cache_failed": 0,
        "cache_reused": len(records),
        "cache_new": 0,
        "total_cache_bytes": sum(row["cache_size_bytes"] for row in records),
        "total_cache_gib": sum(row["cache_size_bytes"] for row in records) / 2**30,
        "total_runtime_seconds": elapsed,
        "manifest_repositories": len(records),
        "manifest_unique_repositories": len(
            {row["canonical_repository"] for row in records}
        ),
        "downstream_extraction_started": False,
    }
    atomic_json(summary_path, summary)
    return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--selected",
        type=Path,
        default=Path(
            "artifact/interaction_graph_v1/benchmark_sampling/"
            "selected_repositories.parquet"
        ),
    )
    parser.add_argument(
        "--resolutions",
        type=Path,
        default=Path(
            "artifact/data/metadata/resolved_python_original_repositories.parquet"
        ),
    )
    parser.add_argument(
        "--repositories-root",
        type=Path,
        default=Path("artifact/data/repos/python_original"),
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path("artifact/interaction_graph_v1/repo_cache"),
    )
    parser.add_argument("--expected-repositories", type=int, default=64)
    parser.add_argument("--expected-population-hash")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        summary = register_existing(
            selected_path=args.selected,
            resolutions_path=args.resolutions,
            repositories_root=args.repositories_root,
            output_root=args.output_root,
            expected_repositories=args.expected_repositories,
            expected_population_hash=args.expected_population_hash,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"EXISTING FROZEN CACHE: FAIL: {exc}")
        return 2
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
