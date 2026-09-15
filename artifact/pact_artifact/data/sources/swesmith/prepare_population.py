"""Prepare the strict, full-SHA SWE-Smith population from verified full clones."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ...common import sha256_file, write_json
from ...maintenance.clone_repositories import safe_directory_name

SHA40 = re.compile(r"^[0-9a-f]{40}$")
ARTIFACT_ROOT = Path(__file__).resolve().parents[4]
SIZE_SCHEMA = pa.schema(
    [
        ("repository_id", pa.string()),
        ("repository_owner", pa.string()),
        ("repository_name", pa.string()),
        ("base_commit_short", pa.string()),
        ("base_commit_full", pa.string()),
        ("source_file_count", pa.int64()),
        ("total_tracked_file_count", pa.int64()),
        ("resolution_status", pa.string()),
        ("measurement_status", pa.string()),
        ("evidence_hash", pa.string()),
        ("scanned_at", pa.string()),
        ("error", pa.string()),
        ("attempts", pa.int32()),
        ("cache_path", pa.string()),
    ]
)


class PopulationPreparationError(ValueError):
    """A curated, clone, or checkout input violates the strict population gate."""


def _manifest_path(path: Path) -> str:
    """Prefer an artifact-relative path so manifests move between machines."""

    try:
        return path.resolve().relative_to(ARTIFACT_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _git(arguments: Sequence[str], *, cwd: Path) -> str:
    process = subprocess.run(
        ["git", *arguments],
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=900,
        check=False,
    )
    if process.returncode:
        detail = process.stderr.strip() or process.stdout.strip()
        raise PopulationPreparationError(
            f"git {' '.join(arguments[:3])} failed in {cwd}: {detail[-2000:]}"
        )
    return process.stdout.strip()


def _evidence_hash(row: dict[str, Any]) -> str:
    fields = {
        key: row.get(key)
        for key in (
            "repository_id",
            "base_commit_short",
            "base_commit_full",
            "source_file_count",
            "total_tracked_file_count",
        )
    }
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _write_parquet_atomic(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, suffix=".parquet.tmp", delete=False
    ) as stream:
        temporary = Path(stream.name)
    try:
        pq.write_table(table, temporary, compression="zstd")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _require_new(paths: Sequence[Path]) -> None:
    existing = [str(path) for path in paths if path.exists()]
    if existing:
        raise PopulationPreparationError(
            f"refusing to overwrite existing population artifacts: {existing}"
        )


def prepare_population(
    *,
    curated_path: str | Path,
    resolutions_path: str | Path,
    repositories_root: str | Path,
    strict_tasks_path: str | Path,
    size_evidence_path: str | Path,
    manifest_path: str | Path,
    expected_successful_repositories: int = 129,
) -> dict[str, Any]:
    """Join curated tasks to verified full commits and measure repository trees."""

    curated_path = Path(curated_path).resolve()
    resolutions_path = Path(resolutions_path).resolve()
    repositories_root = Path(repositories_root).resolve()
    strict_tasks_path = Path(strict_tasks_path).resolve()
    size_evidence_path = Path(size_evidence_path).resolve()
    manifest_path = Path(manifest_path).resolve()
    for path in (curated_path, resolutions_path):
        if not path.is_file():
            raise PopulationPreparationError(f"input does not exist: {path}")
    if not repositories_root.is_dir():
        raise PopulationPreparationError(
            f"repositories root does not exist: {repositories_root}"
        )
    _require_new((strict_tasks_path, size_evidence_path, manifest_path))

    resolutions = pq.read_table(resolutions_path).to_pylist()
    by_repository: dict[str, dict[str, Any]] = {}
    for row in resolutions:
        repository = row.get("repository_id")
        if not isinstance(repository, str) or "/" not in repository:
            raise PopulationPreparationError("resolution row has invalid repository_id")
        if repository in by_repository:
            raise PopulationPreparationError(
                f"duplicate repository resolution: {repository}"
            )
        by_repository[repository] = row

    successful = {
        repository: row
        for repository, row in by_repository.items()
        if row.get("status") == "resolved_and_checked_out"
    }
    if len(successful) != expected_successful_repositories:
        raise PopulationPreparationError(
            f"expected {expected_successful_repositories} successful repositories, "
            f"found {len(successful)}"
        )

    scanned_at = datetime.now(UTC).isoformat()
    size_rows: list[dict[str, Any]] = []
    for repository, resolution in sorted(successful.items()):
        short = resolution.get("short_commit")
        full = resolution.get("full_commit")
        if (
            not isinstance(short, str)
            or not isinstance(full, str)
            or SHA40.fullmatch(full) is None
            or not full.startswith(short.lower())
        ):
            raise PopulationPreparationError(
                f"invalid short/full commit binding for {repository}"
            )
        checkout = repositories_root / safe_directory_name(repository)
        if not (checkout / ".git").is_dir():
            raise PopulationPreparationError(f"missing full clone for {repository}")
        recorded_path = Path(str(resolution.get("local_path", ""))).resolve()
        if recorded_path != checkout:
            raise PopulationPreparationError(
                f"clone ledger path differs from expected path for {repository}"
            )
        head = _git(["rev-parse", "HEAD"], cwd=checkout).lower()
        if head != full:
            raise PopulationPreparationError(
                f"checkout HEAD differs from frozen commit for {repository}"
            )
        tracked = [
            value
            for value in _git(
                ["ls-tree", "-r", "--name-only", full], cwd=checkout
            ).splitlines()
            if value
        ]
        source_count = sum(value.lower().endswith(".py") for value in tracked)
        if source_count < 1:
            raise PopulationPreparationError(
                f"repository {repository} has no Python source at frozen commit"
            )
        owner, name = repository.split("/", 1)
        size_row = {
            "repository_id": repository,
            "repository_owner": owner,
            "repository_name": name,
            "base_commit_short": short,
            "base_commit_full": full,
            "source_file_count": source_count,
            "total_tracked_file_count": len(tracked),
            "resolution_status": "COMPLETE",
            "measurement_status": "COMPLETE",
            "evidence_hash": None,
            "scanned_at": scanned_at,
            "error": None,
            "attempts": 1,
            "cache_path": checkout.as_posix(),
        }
        size_row["evidence_hash"] = _evidence_hash(size_row)
        size_rows.append(size_row)

    curated = pa.Table.from_batches(
        list(pq.ParquetFile(curated_path).iter_batches(batch_size=2048))
    )
    curated_rows = curated.to_pylist()
    seen_tasks: set[str] = set()
    strict_rows: list[dict[str, Any]] = []
    excluded_task_counts: dict[str, int] = {}
    for row in curated_rows:
        task_id = row.get("instance_id")
        repository = row.get("repository_id")
        if not isinstance(task_id, str) or not task_id:
            raise PopulationPreparationError("curated row has invalid instance_id")
        if task_id in seen_tasks:
            raise PopulationPreparationError(f"duplicate task instance_id: {task_id}")
        seen_tasks.add(task_id)
        if row.get("eligible") is not True or repository not in successful:
            key = str(repository)
            excluded_task_counts[key] = excluded_task_counts.get(key, 0) + 1
            continue
        resolution = successful[repository]
        if row.get("base_commit_short") != resolution["short_commit"]:
            raise PopulationPreparationError(
                f"task/clone short commit mismatch for {repository}"
            )
        strict_rows.append(
            {
                **row,
                "base_commit_full": resolution["full_commit"],
                "repository_local_path": (
                    repositories_root / safe_directory_name(repository)
                ).as_posix(),
                "commit_resolution_status": "COMPLETE",
                "git_history_available": True,
                "clone_url": resolution.get("clone_url"),
                "clone_version": resolution.get("clone_version"),
            }
        )
    if not strict_rows:
        raise PopulationPreparationError("strict task population is empty")

    extra_fields = [
        pa.field("base_commit_full", pa.string()),
        pa.field("repository_local_path", pa.string()),
        pa.field("commit_resolution_status", pa.string()),
        pa.field("git_history_available", pa.bool_()),
        pa.field("clone_url", pa.string()),
        pa.field("clone_version", pa.string()),
    ]
    strict_schema = pa.schema([*curated.schema, *extra_fields])
    strict_table = pa.Table.from_pylist(strict_rows, schema=strict_schema)
    size_table = pa.Table.from_pylist(size_rows, schema=SIZE_SCHEMA)
    _write_parquet_atomic(strict_table, strict_tasks_path)
    _write_parquet_atomic(size_table, size_evidence_path)

    failed_repositories = [
        {
            "repository_id": repository,
            "short_commit": row.get("short_commit"),
            "status": row.get("status"),
            "error": row.get("error"),
            "excluded_tasks": excluded_task_counts.get(repository, 0),
        }
        for repository, row in sorted(by_repository.items())
        if repository not in successful
    ]
    manifest = {
        "schema": "pact.swesmith-strict-population/v1",
        "status": "PASS",
        "generated_at": scanned_at,
        "inputs": {
            "curated": {
                "path": _manifest_path(curated_path),
                "sha256": sha256_file(curated_path),
                "rows": len(curated_rows),
            },
            "resolutions": {
                "path": _manifest_path(resolutions_path),
                "sha256": sha256_file(resolutions_path),
                "rows": len(resolutions),
            },
        },
        "gates": {
            "unique_task_ids": "PASS",
            "explicit_task_eligibility": "PASS",
            "full_commit_resolution": "PASS",
            "short_full_commit_binding": "PASS",
            "checkout_head_binding": "PASS",
            "git_history_available": "PASS",
            "repository_tree_measurement": "PASS",
        },
        "population": {
            "source_tasks": len(curated_rows),
            "strict_tasks": len(strict_rows),
            "source_repositories": len(by_repository),
            "strict_repositories": len(successful),
            "excluded_repositories": failed_repositories,
        },
        "outputs": {
            "strict_tasks": {
                "path": _manifest_path(strict_tasks_path),
                "rows": len(strict_rows),
                "sha256": sha256_file(strict_tasks_path),
            },
            "repository_size_evidence": {
                "path": _manifest_path(size_evidence_path),
                "rows": len(size_rows),
                "sha256": sha256_file(size_evidence_path),
            },
        },
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(manifest_path, manifest)
    return manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--curated",
        type=Path,
        default=Path("artifact/data/curated/swe_smith_python_instances.parquet"),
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
        "--strict-tasks",
        type=Path,
        default=Path("artifact/data/curated/swe_smith_python_tasks_strict.parquet"),
    )
    parser.add_argument(
        "--size-evidence",
        type=Path,
        default=Path(
            "artifact/interaction_graph_v1/audits/"
            "swesmith_repository_size_scan_005/repository_size_evidence.parquet"
        ),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("artifact/data/metadata/swe_smith_strict_population.json"),
    )
    parser.add_argument("--expected-repositories", type=int, default=129)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        manifest = prepare_population(
            curated_path=args.curated,
            resolutions_path=args.resolutions,
            repositories_root=args.repositories_root,
            strict_tasks_path=args.strict_tasks,
            size_evidence_path=args.size_evidence,
            manifest_path=args.manifest,
            expected_successful_repositories=args.expected_repositories,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"STRICT SWE-SMITH POPULATION: FAIL: {exc}")
        return 2
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
