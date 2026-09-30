"""Create a locked one-per-stratum readiness subset from the frozen selector."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Sequence


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.coordination.provenance import canonical_json_bytes  # noqa: E402
from pact_artifact.data.confirmatory.log_linear_subset import (  # noqa: E402
    sha256_file,
    verify_selection_package,
)


NAMESPACE = "pact/exploratory/v6/established-baselines-readiness-r1"


def _rank(item: dict[str, Any]) -> tuple[str, str]:
    payload = (
        NAMESPACE.encode("utf-8")
        + b"\0"
        + str(item["episode_id"]).encode("utf-8")
        + b"\0"
        + str(item["manifest_checksum"]).encode("ascii")
    )
    return hashlib.sha256(payload).hexdigest(), str(item["episode_id"])


def materialize(
    selection_root: str | Path, output_root: str | Path
) -> dict[str, Any]:
    source = Path(selection_root).resolve()
    destination = Path(output_root).resolve()
    if destination.exists():
        raise FileExistsError(f"readiness package already exists: {destination}")
    source_lock = verify_selection_package(source)
    by_shard: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for line in (source / "selection_manifest.jsonl").read_text(
        encoding="utf-8"
    ).splitlines():
        if line.strip():
            item = json.loads(line)
            by_shard[str(item["source_shard"])].append(item)
    if set(by_shard) != {f"shard-{index:02d}" for index in range(1, 5)}:
        raise ValueError("source selector must contain exactly four shards")

    selected: dict[str, list[dict[str, Any]]] = {}
    for shard, items in sorted(by_shard.items()):
        strata: dict[tuple[str, int, str], list[dict[str, Any]]] = defaultdict(list)
        for item in items:
            key = (
                str(item["repository_id"]),
                int(item["N"]),
                str(item["interaction_control_class"]),
            )
            strata[key].append(item)
        selected[shard] = sorted(
            (min(values, key=_rank) for values in strata.values()),
            key=lambda item: (
                str(item["repository_id"]),
                int(item["N"]),
                str(item["interaction_control_class"]),
                str(item["episode_id"]),
            ),
        )

    temporary = destination.with_name(f".{destination.name}.tmp-{os.getpid()}")
    temporary.mkdir(parents=True)
    try:
        runlists = temporary / "runlists"
        runlists.mkdir()
        flattened: list[dict[str, Any]] = []
        files: list[Path] = []
        for shard, items in sorted(selected.items()):
            path = runlists / f"{shard}.txt"
            path.write_text(
                "".join(f"{item['source_runlist_entry']}\n" for item in items),
                encoding="utf-8",
                newline="\n",
            )
            files.append(path)
            flattened.extend(items)
        selection_manifest = temporary / "selection_manifest.jsonl"
        selection_manifest.write_bytes(
            b"".join(canonical_json_bytes(item) + b"\n" for item in flattened)
        )
        files.append(selection_manifest)
        report = {
            "schema": "pact.established-baseline-readiness-selection/v1",
            "status": "LOCKED_READINESS_ONLY",
            "namespace": NAMESPACE,
            "source_selection_identity_sha256": source_lock[
                "selection_identity_sha256"
            ],
            "source_selection_lock_sha256": sha256_file(
                source / "selection_lock.json"
            ),
            "policy": {
                "outcome_fields_used": False,
                "algorithm": "one_sha256_ranked_manifest_per_repository_N_class_stratum",
                "strata": [
                    "source_shard",
                    "repository_id",
                    "N",
                    "interaction_control_class",
                ],
            },
            "counts": {
                "manifests": len(flattened),
                "by_shard": {
                    shard: len(items) for shard, items in sorted(selected.items())
                },
                "cells_per_shard": {
                    shard: len(items) * 6 * 3
                    for shard, items in sorted(selected.items())
                },
            },
        }
        report_path = temporary / "readiness_report.json"
        report_path.write_bytes(canonical_json_bytes(report))
        files.append(report_path)
        lock = {
            "schema": "pact.established-baseline-readiness-lock/v1",
            "status": "LOCKED_READINESS_ONLY",
            "namespace": NAMESPACE,
            "source_selection_identity_sha256": source_lock[
                "selection_identity_sha256"
            ],
            "files": [
                {
                    "path": path.relative_to(temporary).as_posix(),
                    "sha256": sha256_file(path),
                }
                for path in sorted(files)
            ],
        }
        (temporary / "readiness_lock.json").write_bytes(canonical_json_bytes(lock))
        os.replace(temporary, destination)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection-root", required=True)
    parser.add_argument("--output-root", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    print(
        json.dumps(
            materialize(args.selection_root, args.output_root),
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
