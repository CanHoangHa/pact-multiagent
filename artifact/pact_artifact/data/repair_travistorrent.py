"""Rebuild the pinned TravisTorrent calibration artifacts only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq

from .common import sha256_file, utc_now, write_json
from .legacy.audit_raw import audit_integrity, audit_travistorrent
from .sources.travistorrent.normalize import normalize
from .sources.travistorrent.sample import make_sample
from .sources.travistorrent.schema import EXPECTED_PROJECTS, EXPECTED_ROWS, NORMALIZATION_VERSION


def repair(raw_root: Path, output_root: Path, metadata_root: Path) -> Path:
    manifests = sorted((raw_root / "travis_torrent").glob("*/manifest.json"))
    if len(manifests) != 1:
        raise RuntimeError(f"Expected exactly one TravisTorrent manifest, found {len(manifests)}")
    manifest_path = manifests[0]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    audit = audit_travistorrent(manifest)
    integrity = audit_integrity(manifest_path, manifest)
    if not integrity["all_files_valid"]:
        raise RuntimeError("TravisTorrent raw integrity check failed; re-fetch the pinned file")
    if (
        audit["rows"] != EXPECTED_ROWS
        or audit["column_count"] != 66
        or audit["distinct_projects"] != EXPECTED_PROJECTS
        or audit["malformed_rows"] != 0
    ):
        raise RuntimeError(f"Unexpected TravisTorrent content: {audit}")

    output_root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)
    records = normalize(
        manifest,
        output_root / "travis_jobs.parquet",
        output_root / "travis_builds.parquet",
        output_root / "travis_projects.parquet",
        output_root / "travis_source_rows.parquet",
    )
    sample_metadata = make_sample(
        output_root / "travis_builds.parquet",
        output_root / "travis_delay_sample.parquet",
        metadata_root / "travis_delay_sample.json",
    )

    source_rows = pq.read_table(output_root / "travis_source_rows.parquet", columns=["source_row_id"])
    jobs = pq.read_table(output_root / "travis_jobs.parquet", columns=["source_row_id"])
    builds = pq.read_table(output_root / "travis_builds.parquet", columns=["build_id"])
    sample = pq.read_table(output_root / "travis_delay_sample.parquet", columns=["build_id", "project_fold"])
    checks = {
        "source_rows_exact": source_rows.num_rows == EXPECTED_ROWS,
        "jobs_exact": jobs.num_rows == EXPECTED_ROWS,
        "source_row_id_unique": pc.count_distinct(source_rows["source_row_id"]).as_py() == EXPECTED_ROWS,
        "job_source_row_id_unique": pc.count_distinct(jobs["source_row_id"]).as_py() == EXPECTED_ROWS,
        "build_id_unique": pc.count_distinct(builds["build_id"]).as_py() == builds.num_rows,
        "sample_exactly_50000": sample.num_rows == 50_000,
        "sample_build_id_unique": pc.count_distinct(sample["build_id"]).as_py() == sample.num_rows,
        "sample_project_folds_present": pc.count_distinct(sample["project_fold"]).as_py() == 3,
    }
    if not all(checks.values()):
        raise RuntimeError(f"TravisTorrent normalized validation failed: {checks}")

    report: dict[str, Any] = {
        "schema": "pact.travistorrent.repair/v1",
        "generated_at": utc_now(),
        "normalization_version": NORMALIZATION_VERSION,
        "raw_manifest": {"path": manifest_path.as_posix(), "sha256": sha256_file(manifest_path)},
        "raw_audit": audit,
        "raw_integrity": integrity,
        "outputs": records,
        "sample": sample_metadata,
        "checks": checks,
        "population_note": "925400 distinct tr_build_id values are observed after row-level eligibility; the proposal's 2640825 figure is retained as a historical target and is not substituted.",
    }
    report_path = metadata_root / "travis_torrent_repair.json"
    write_json(report_path, report)
    return report_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair TravisTorrent raw and normalized calibration artifacts")
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-root", type=Path, default=Path("data/normalized"))
    parser.add_argument("--metadata-root", type=Path, default=Path("data/metadata"))
    args = parser.parse_args()
    print(repair(args.raw_root, args.output_root, args.metadata_root))


if __name__ == "__main__":
    main()
