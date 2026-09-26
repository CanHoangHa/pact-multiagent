"""Materialize the locked pre-outcome log-linear manifest subset."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_ROOT = REPO_ROOT / "artifact"
if str(ARTIFACT_ROOT) not in sys.path:
    sys.path.insert(0, str(ARTIFACT_ROOT))

from pact_artifact.data.confirmatory.log_linear_subset import (
    SELECTION_LOCK_SCHEMA,
    SELECTION_MANIFEST_SCHEMA,
    SELECTION_NAMESPACE,
    SELECTION_REPORT_SCHEMA,
    SHARDS,
    canonical_json_bytes,
    coverage_counts,
    load_manifest_index,
    select_all_shards,
    selection_identity,
    sha256_file,
    verify_selection_package,
)


def _path(value: str | Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (REPO_ROOT / path).resolve()


def _jsonl_bytes(rows: Sequence[dict[str, object]]) -> bytes:
    return b"".join(canonical_json_bytes(row) for row in rows)


def materialize(args: argparse.Namespace) -> dict[str, object]:
    manifest_index = _path(args.manifest_index)
    runlists_root = _path(args.runlists_root)
    output_root = _path(args.output_root)
    if output_root.exists():
        raise FileExistsError(f"selection output already exists: {output_root}")
    if not args.selector_revision:
        raise ValueError("selector revision must be non-empty")

    index_rows = load_manifest_index(manifest_index, repo_root=REPO_ROOT)
    source_runlists = {
        shard: runlists_root / f"shard-{shard}.txt" for shard in SHARDS
    }
    for path in source_runlists.values():
        if not path.is_file():
            raise FileNotFoundError(f"source runlist does not exist: {path}")
    entries = {
        shard: source_runlists[shard].read_text(encoding="utf-8-sig").splitlines()
        for shard in SHARDS
    }
    selected = select_all_shards(
        index_rows,
        entries,
        per_shard=args.per_shard,
        expected_source_per_shard=args.expected_source_per_shard,
        namespace=args.namespace,
    )
    identity = selection_identity(selected, namespace=args.namespace)
    temporary = output_root.with_name(f".{output_root.name}.tmp-{os.getpid()}")
    if temporary.exists():
        raise FileExistsError(f"temporary selection output exists: {temporary}")
    temporary.mkdir(parents=True)
    try:
        runlist_dir = temporary / "runlists"
        runlist_dir.mkdir()
        all_rows: list[dict[str, object]] = []
        output_files: list[Path] = []
        for shard in SHARDS:
            runlist = runlist_dir / f"shard-{shard}.txt"
            runlist.write_text(
                "".join(f"{row['source_runlist_entry']}\n" for row in selected[shard]),
                encoding="utf-8",
                newline="\n",
            )
            output_files.append(runlist)
            all_rows.extend(
                {
                    "schema": SELECTION_MANIFEST_SCHEMA,
                    "selection_namespace": args.namespace,
                    "selection_identity_sha256": identity,
                    "source_shard": row["source_shard"],
                    "source_runlist_entry": row["source_runlist_entry"],
                    "episode_id": row["episode_id"],
                    "manifest_checksum": row["manifest_checksum"],
                    "manifest_path": row["manifest_path"],
                    "repository_id": row["repository_id"],
                    "N": row["N"],
                    "interaction_control_class": row[
                        "interaction_control_class"
                    ],
                }
                for row in selected[shard]
            )
        selection_manifest = temporary / "selection_manifest.jsonl"
        selection_manifest.write_bytes(_jsonl_bytes(all_rows))
        output_files.append(selection_manifest)

        flattened = [row for shard in SHARDS for row in selected[shard]]
        report = {
            "schema": SELECTION_REPORT_SCHEMA,
            "status": "SELECTED_PRE_OUTCOME",
            "selection_namespace": args.namespace,
            "selection_identity_sha256": identity,
            "selector_revision": args.selector_revision,
            "policy": {
                "algorithm": "stratified_minimum_one_largest_remainder_sha256_v1",
                "strata": [
                    "source_shard",
                    "repository_id",
                    "N",
                    "interaction_control_class",
                ],
                "per_shard": args.per_shard,
                "source_per_shard": args.expected_source_per_shard,
                "seed_slots": [0, 2, 4],
                "repetitions": [0, 1],
                "outcome_fields_forbidden": True,
            },
            "source": {
                "manifest_index_path": args.manifest_index,
                "manifest_index_sha256": sha256_file(manifest_index),
                "runlists": {
                    f"shard-{shard}": {
                        "path": str(args.runlists_root).replace("\\", "/").rstrip("/")
                        + f"/shard-{shard}.txt",
                        "sha256": sha256_file(source_runlists[shard]),
                    }
                    for shard in SHARDS
                },
            },
            "counts": {
                "source_manifests": len(index_rows),
                "selected_manifests": len(flattened),
                "selected_by_shard": {
                    f"shard-{shard}": len(selected[shard]) for shard in SHARDS
                },
            },
            "coverage": coverage_counts(flattened),
            "outputs": {
                path.relative_to(temporary).as_posix(): sha256_file(path)
                for path in sorted(output_files)
            },
        }
        report_path = temporary / "selection_report.json"
        report_path.write_bytes(canonical_json_bytes(report))
        output_files.append(report_path)

        lock = {
            "schema": SELECTION_LOCK_SCHEMA,
            "status": "LOCKED_PRE_OUTCOME",
            "selection_namespace": args.namespace,
            "selection_identity_sha256": identity,
            "selector_revision": args.selector_revision,
            "files": [
                {
                    "path": path.relative_to(temporary).as_posix(),
                    "sha256": sha256_file(path),
                }
                for path in sorted(output_files)
            ],
        }
        (temporary / "selection_lock.json").write_bytes(canonical_json_bytes(lock))
        verify_selection_package(temporary)
        os.replace(temporary, output_root)
    except BaseException:
        if temporary.exists():
            import shutil

            shutil.rmtree(temporary)
        raise
    return {
        "status": "MATERIALIZED",
        "output_root": str(output_root),
        "selection_identity_sha256": identity,
        "selected_manifests": sum(len(rows) for rows in selected.values()),
        "selected_per_shard": args.per_shard,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest-index",
        default=(
            "artifact/data/confirmatory_v6_active_v5_runtime_r2/"
            "manifest_index.jsonl"
        ),
    )
    parser.add_argument(
        "--runlists-root",
        default="artifact/data/confirmatory_v6_active_v5_runtime_r2/runlists",
    )
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--selector-revision", required=True)
    parser.add_argument("--namespace", default=SELECTION_NAMESPACE)
    parser.add_argument("--per-shard", type=int, default=243)
    parser.add_argument("--expected-source-per-shard", type=int, default=972)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    result = materialize(build_parser().parse_args(argv))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
