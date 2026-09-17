"""Bind a byte-preserving candidate manifest copy to the v3 release namespace."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pact_artifact.data.benchmark.concurrent_swe.workload_revision.core import (
    read_rows,
    write_rows,
)

SOURCE_RELEASE = (
    "artifact/interaction_graph_v2/workload_revision_v2/"
    "episode_manifests_candidate_v3_20260916"
)
TARGET_RELEASE = (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "episode_manifests_candidate_v3_20260916"
)
GRAPH_RELEASE = (
    "artifact/interaction_graph_v3/workload_revision_v3/"
    "cochange_graph_production_v3_dag_20260916"
)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rebind_release_path(
    source_dir: Path, target_dir: Path, report_path: Path
) -> dict[str, Any]:
    source_dir = source_dir.resolve()
    target_dir = target_dir.resolve()
    if source_dir == target_dir:
        raise ValueError("source and target candidate releases must differ")
    if not source_dir.is_dir() or not target_dir.is_dir():
        raise ValueError("source and target candidate release directories are required")
    source_index = source_dir / "manifest_index.parquet"
    target_index = target_dir / "manifest_index.parquet"
    if not source_index.is_file() or not target_index.is_file():
        raise ValueError("source and target candidate indexes are required")

    source_prefix = source_dir.as_posix().replace(REPO_ROOT.as_posix() + "/", "")
    target_prefix = target_dir.as_posix().replace(REPO_ROOT.as_posix() + "/", "")
    rows = read_rows(source_index)
    if not rows:
        raise ValueError("candidate manifest index is empty")
    rebound_rows = []
    checked = 0
    for row in rows:
        source_record_path = str(row["path"]).replace("\\", "/")
        if not source_record_path.startswith(source_prefix + "/"):
            raise ValueError(f"source index path is outside source release: {source_record_path}")
        relative = source_record_path[len(source_prefix) + 1:]
        source_path = source_dir / relative
        target_path = target_dir / relative
        if not source_path.is_file() or not target_path.is_file():
            raise ValueError(f"copied manifest is missing: {relative}")
        source_sha = _sha256(source_path)
        target_sha = _sha256(target_path)
        if source_sha != target_sha:
            raise ValueError(f"copied manifest bytes differ: {relative}")
        rebound = dict(row)
        rebound["path"] = f"{target_prefix}/{relative}"
        rebound_rows.append(rebound)
        checked += 1

    source_index_sha = _sha256(source_index)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{target_index.name}.", suffix=".tmp.parquet", dir=target_index.parent
    )
    os.close(fd)
    temporary_index = Path(temporary_name)
    try:
        write_rows(temporary_index, rebound_rows)
        temporary_index.replace(target_index)
    except BaseException:
        temporary_index.unlink(missing_ok=True)
        raise

    report = {
        "schema": "pact.swesmith-candidate-v3-release-binding/v1",
        "status": "PASS",
        "artifact_role": "manifest_release_binding",
        "evidence_class": "candidate",
        "validation_status": "PASS",
        "freeze_status": "UNFROZEN",
        "execution_status": "NOT_RUN",
        "supersedes": SOURCE_RELEASE,
        "source_release": SOURCE_RELEASE,
        "target_release": TARGET_RELEASE,
        "graph_release": GRAPH_RELEASE,
        "manifest_count": checked,
        "source_index_sha256": source_index_sha,
        "target_index_sha256": _sha256(target_index),
        "path_rebinding": "v2 physical source path to v3 release namespace",
        "manifest_bytes_preserved": True,
        "manifest_semantic_checksums_preserved": True,
        "allocation_runner_invoked": False,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--target-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = rebind_release_path(args.source_dir, args.target_dir, args.report)
    print(json.dumps({
        "status": report["status"],
        "manifest_count": report["manifest_count"],
        "source_index_sha256": report["source_index_sha256"],
        "target_index_sha256": report["target_index_sha256"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
