"""Materialize deterministic candidate physical shards for the audit-v2 runlists.

This creates derived audit inputs from the approved candidate manifest index.  It
does not rewrite any episode manifest, task pool, episode workload, or release
index.  The eight files are paired by the audit-v2 runlist materializer as
(00,04), (01,05), (02,06), and (03,07).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.data.benchmark.concurrent_swe.release_paths import (  # noqa: E402
    CURRENT_CANDIDATE_RELEASE_TARGET,
    LEGACY_CANDIDATE_RELEASE_TARGET,
    SOURCE_CANDIDATE_RELEASE_TARGET,
    canonical_candidate_path,
)

APPROVED_CANDIDATE_RELEASE_TARGET = CURRENT_CANDIDATE_RELEASE_TARGET
APPROVED_GRAPH_RELEASE = (
    "artifact/data/processed/interaction_graphs/"
    "cochange_graph_production_v3_dag_20260916"
)
def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def materialize(index_path: Path, output_dir: Path, report_path: Path) -> dict[str, Any]:
    approved_indexes = {
        (REPO_ROOT / release / "manifest_index.parquet").resolve()
        for release in (
            CURRENT_CANDIDATE_RELEASE_TARGET,
            SOURCE_CANDIDATE_RELEASE_TARGET,
            LEGACY_CANDIDATE_RELEASE_TARGET,
        )
    }
    if index_path.resolve() not in approved_indexes:
        raise ValueError("physical shard materialization requires the approved candidate index")

    try:
        import pandas as pd

        frame = pd.read_parquet(index_path)
    except (ImportError, OSError, ValueError) as error:
        raise ValueError(f"cannot read approved candidate manifest index: {error}") from error

    required = {"manifest_id", "path", "sha256", "task_count", "routable_conflict_share"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"candidate manifest index is missing columns: {missing}")
    frame = frame.sort_values("manifest_id", kind="mergesort").reset_index(drop=True)
    if frame["manifest_id"].duplicated().any() or frame["sha256"].duplicated().any():
        raise ValueError("candidate manifest index contains duplicate identity/checksum")

    output_dir.mkdir(parents=True, exist_ok=True)
    shard_rows: list[list[dict[str, Any]]] = [[] for _ in range(8)]
    for position, row in enumerate(frame.itertuples(index=False)):
        path = canonical_candidate_path(str(row.path))
        if not path.startswith(APPROVED_CANDIDATE_RELEASE_TARGET + "/"):
            raise ValueError(f"candidate index path is outside approved release: {path}")
        if "episode_manifests_confirmatory_v3_20260916" in path:
            raise ValueError("confirmatory-v3 cannot be materialized into an audit shard")
        record = {
            "manifest_id": str(row.manifest_id),
            "path": path,
            "sha256": str(row.sha256),
            "task_count": int(row.task_count),
            "routable_conflict_share": float(row.routable_conflict_share),
        }
        shard_rows[position % 8].append(record)

    shard_reports = []
    for shard_number, records in enumerate(shard_rows):
        destination = output_dir / f"shard-{shard_number:02d}.jsonl"
        payload = "".join(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
                          for record in records)
        destination.write_text(payload, encoding="utf-8", newline="\n")
        shard_reports.append({
            "path": str(destination),
            "sha256": _sha256(destination),
            "manifest_count": len(records),
            "manifest_ids": [record["manifest_id"] for record in records],
        })

    report = {
        "schema": "pact.audit-v2-candidate-physical-shards/v1",
        "status": "PASS",
        "artifact_role": "physical_shard_materialization",
        "evidence_class": "audit_only",
        "validation_status": "PASS",
        "freeze_status": "NOT_APPLICABLE",
        "supersedes": None,
        "source_evidence_class": "candidate",
        "release_target": APPROVED_CANDIDATE_RELEASE_TARGET,
        "graph_release": APPROVED_GRAPH_RELEASE,
        "source_index": str(index_path),
        "source_index_sha256": _sha256(index_path),
        "shard_count": len(shard_rows),
        "total_manifests": len(frame),
        "ordering": "manifest_id ascending, round-robin shard assignment",
        "shards": shard_reports,
        "execution_status": "NOT_RUN",
        "allocation_runner_invoked": False,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8", newline="\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = materialize(args.index, args.output_dir, args.report)
    print(json.dumps({
        "status": report["status"],
        "total_manifests": report["total_manifests"],
        "shard_counts": [row["manifest_count"] for row in report["shards"]],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
