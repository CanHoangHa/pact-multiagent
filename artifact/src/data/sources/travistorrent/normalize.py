from __future__ import annotations

import csv
import gzip
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterator

import pyarrow as pa
import pyarrow.parquet as pq

from ...normalize_common import LABEL_VERSION, manifest_file_paths, output_record, version_label, write_rows
from .schema import NORMALIZATION_VERSION, RAW_COLUMNS, validate_header


JOB_SCHEMA = pa.schema([
    ("source_dataset", pa.string()), ("source_version", pa.string()),
    ("source_record_id", pa.string()), ("source_row_id", pa.int64()),
    ("build_id", pa.string()), ("job_id", pa.string()), ("project", pa.string()),
    ("language", pa.string()), ("is_pull_request", pa.bool_()),
    ("pull_request_number", pa.int64()), ("branch", pa.string()),
    ("trigger_commit", pa.string()), ("built_commit_count", pa.int64()),
    ("build_started_at", pa.string()), ("build_year", pa.int16()), ("era", pa.string()),
    ("duration_seconds", pa.float64()), ("log_build_duration_seconds", pa.float64()),
    ("setup_duration_seconds", pa.float64()), ("test_duration_seconds", pa.float64()),
    ("status", pa.string()), ("log_status", pa.string()),
    ("source_churn", pa.float64()), ("test_churn", pa.float64()),
    ("repository_sloc", pa.float64()), ("repository_commit_count", pa.int64()),
    ("eligible", pa.bool_()), ("exclusion_reason", pa.string()),
    ("label_version", pa.string()),
])

BUILD_SCHEMA = pa.schema([
    ("source_dataset", pa.string()), ("source_version", pa.string()),
    ("build_id", pa.string()), ("project", pa.string()), ("language", pa.string()),
    ("build_started_at", pa.string()), ("build_year", pa.int16()), ("era", pa.string()),
    ("job_count", pa.int32()), ("duration_seconds_max", pa.float64()),
    ("duration_seconds_sum", pa.float64()), ("status", pa.string()),
    ("project_size_stratum", pa.string()), ("eligible", pa.bool_()),
    ("exclusion_reason", pa.string()), ("label_version", pa.string()),
])

PROJECT_SCHEMA = pa.schema([
    ("source_dataset", pa.string()), ("source_version", pa.string()),
    ("project", pa.string()), ("language", pa.string()),
    ("job_rows", pa.int64()), ("eligible_job_rows", pa.int64()),
    ("repository_commit_count_max", pa.int64()),
    ("first_build_year", pa.int16()), ("last_build_year", pa.int16()),
    ("mean_duration_seconds", pa.float64()), ("project_size_stratum", pa.string()),
    ("label_version", pa.string()),
])

SOURCE_SCHEMA = pa.schema(
    [("source_row_id", pa.int64()), ("source_dataset", pa.string()),
     ("source_version", pa.string())]
    + [(column, pa.string()) for column in RAW_COLUMNS]
)


MISSING = {"", "na", "nan", "null", "none", "\\n"}


def clean(value: str | None) -> str | None:
    if value is None or value.strip().lower() in MISSING:
        return None
    return value.strip()


def as_int(value: str | None) -> int | None:
    value = clean(value)
    if value is None:
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def as_float(value: str | None) -> float | None:
    value = clean(value)
    if value is None:
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except ValueError:
        return None


def as_bool(value: str | None) -> bool | None:
    value = clean(value)
    if value is None:
        return None
    lowered = value.lower()
    if lowered in {"true", "t", "1", "yes"}:
        return True
    if lowered in {"false", "f", "0", "no"}:
        return False
    return None


def year_of(value: str | None) -> int | None:
    value = clean(value)
    if value and len(value) >= 4 and value[:4].isdigit():
        year = int(value[:4])
        return year if 2000 <= year <= 2100 else None
    return None


def era_of(year: int | None) -> str:
    if year is None:
        return "unknown"
    if year <= 2014:
        return "early_through_2014"
    if year == 2015:
        return "middle_2015"
    return "late_2016_plus"


def iter_csv(path: Path) -> Iterator[dict[str, str]]:
    csv.field_size_limit(min(sys.maxsize, 16 * 1024 * 1024))
    with gzip.open(path, "rt", encoding="utf-8-sig", errors="strict", newline="") as stream:
        reader = csv.DictReader(stream)
        validate_header(reader.fieldnames or [])
        yield from reader


def quantile_thresholds(values: list[int]) -> tuple[int, int]:
    ordered = sorted(values)
    if not ordered:
        return 0, 0
    return ordered[len(ordered) // 3], ordered[(2 * len(ordered)) // 3]


def size_stratum(value: int | None, thresholds: tuple[int, int]) -> str:
    if value is None:
        return "unknown"
    low, high = thresholds
    if value <= low:
        return "small"
    if value <= high:
        return "medium"
    return "large"


def _project_pass(csv_path: Path) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for row in iter_csv(csv_path):
        project = clean(row.get("gh_project_name"))
        if not project:
            continue
        item = stats.setdefault(project, {
            "language": None, "rows": 0, "eligible": 0, "repo_commits": None,
            "min_year": None, "max_year": None, "duration_sum": 0.0, "duration_count": 0,
        })
        item["rows"] += 1
        item["language"] = item["language"] or clean(row.get("gh_lang"))
        duration = as_float(row.get("tr_duration"))
        if duration is not None and duration > 0:
            item["eligible"] += 1
            item["duration_sum"] += duration
            item["duration_count"] += 1
        commits = as_int(row.get("gh_repo_num_commits"))
        if commits is not None:
            item["repo_commits"] = max(item["repo_commits"] or commits, commits)
        year = year_of(row.get("gh_build_started_at"))
        if year is not None:
            item["min_year"] = min(item["min_year"] or year, year)
            item["max_year"] = max(item["max_year"] or year, year)
    return stats


def normalize(
    manifest: dict[str, Any], jobs_output: Path, builds_output: Path, projects_output: Path,
    source_output: Path | None = None,
) -> list[dict[str, Any]]:
    csv_path = manifest_file_paths(manifest, ".csv.gz")[0]
    source_version = version_label(manifest)
    project_stats = _project_pass(csv_path)
    thresholds = quantile_thresholds([
        item["repo_commits"] for item in project_stats.values() if item["repo_commits"] is not None
    ])
    strata = {
        project: size_stratum(item["repo_commits"], thresholds)
        for project, item in project_stats.items()
    }

    jobs_output.parent.mkdir(parents=True, exist_ok=True)
    writer = pq.ParquetWriter(jobs_output, JOB_SCHEMA, compression="zstd")
    source_writer = (
        pq.ParquetWriter(source_output, SOURCE_SCHEMA, compression="zstd")
        if source_output is not None else None
    )
    batch: list[dict[str, Any]] = []
    source_batch: list[dict[str, Any]] = []
    build_acc: dict[str, dict[str, Any]] = {}
    rows = eligible_rows = 0
    try:
        for source_row_id, row in enumerate(iter_csv(csv_path), start=1):
            project = clean(row.get("gh_project_name"))
            duration = as_float(row.get("tr_duration"))
            reasons = []
            if not project:
                reasons.append("missing_project")
            if not clean(row.get("tr_build_id")):
                reasons.append("missing_build_id")
            if not clean(row.get("tr_job_id")):
                reasons.append("missing_job_id")
            if duration is None:
                reasons.append("missing_duration")
            elif duration <= 0:
                reasons.append("non_positive_duration")
            year = year_of(row.get("gh_build_started_at"))
            build_id = clean(row.get("tr_build_id"))
            normalized = {
                "source_dataset": "figshare:19314170", "source_version": source_version,
                "source_record_id": f"row-{source_row_id}", "source_row_id": source_row_id,
                "build_id": build_id, "job_id": clean(row.get("tr_job_id")), "project": project,
                "language": clean(row.get("gh_lang")), "is_pull_request": as_bool(row.get("gh_is_pr")),
                "pull_request_number": as_int(row.get("gh_pull_req_num")),
                "branch": clean(row.get("git_branch")), "trigger_commit": clean(row.get("git_trigger_commit")),
                "built_commit_count": as_int(row.get("git_num_all_built_commits")),
                "build_started_at": clean(row.get("gh_build_started_at")), "build_year": year,
                "era": era_of(year), "duration_seconds": duration,
                "log_build_duration_seconds": as_float(row.get("tr_log_buildduration")),
                "setup_duration_seconds": as_float(row.get("tr_log_setup_time")),
                "test_duration_seconds": as_float(row.get("tr_log_testduration")),
                "status": clean(row.get("tr_status")), "log_status": clean(row.get("tr_log_status")),
                "source_churn": as_float(row.get("git_diff_src_churn")),
                "test_churn": as_float(row.get("git_diff_test_churn")),
                "repository_sloc": as_float(row.get("gh_sloc")),
                "repository_commit_count": as_int(row.get("gh_repo_num_commits")),
                "eligible": not reasons, "exclusion_reason": ";".join(reasons) if reasons else None,
                "label_version": LABEL_VERSION,
            }
            batch.append(normalized)
            if source_writer is not None:
                source_batch.append({
                    "source_row_id": source_row_id,
                    "source_dataset": "figshare:19314170",
                    "source_version": source_version,
                    **{column: row.get(column) for column in RAW_COLUMNS},
                })
            rows += 1
            eligible_rows += int(not reasons)
            if build_id and clean(row.get("tr_job_id")) and project and duration is not None and duration > 0:
                item = build_acc.setdefault(build_id, {
                    "project": project, "language": normalized["language"],
                    "started": normalized["build_started_at"], "year": year, "era": normalized["era"],
                    "count": 0, "maximum": duration, "total": 0.0, "status": normalized["status"],
                })
                item["count"] += 1
                item["maximum"] = max(item["maximum"], duration)
                item["total"] += duration
            if len(batch) >= 25_000:
                writer.write_table(pa.Table.from_pylist(batch, schema=JOB_SCHEMA))
                batch.clear()
            if source_writer is not None and len(source_batch) >= 25_000:
                source_writer.write_table(pa.Table.from_pylist(source_batch, schema=SOURCE_SCHEMA))
                source_batch.clear()
        if batch:
            writer.write_table(pa.Table.from_pylist(batch, schema=JOB_SCHEMA))
        if source_writer is not None and source_batch:
            source_writer.write_table(pa.Table.from_pylist(source_batch, schema=SOURCE_SCHEMA))
    finally:
        writer.close()
        if source_writer is not None:
            source_writer.close()

    project_rows = []
    for project, item in sorted(project_stats.items()):
        project_rows.append({
            "source_dataset": "figshare:19314170", "source_version": source_version,
            "project": project, "language": item["language"], "job_rows": item["rows"],
            "eligible_job_rows": item["eligible"], "repository_commit_count_max": item["repo_commits"],
            "first_build_year": item["min_year"], "last_build_year": item["max_year"],
            "mean_duration_seconds": (
                item["duration_sum"] / item["duration_count"] if item["duration_count"] else None
            ),
            "project_size_stratum": strata[project], "label_version": LABEL_VERSION,
        })
    write_rows(projects_output, PROJECT_SCHEMA, project_rows)

    builds_output.parent.mkdir(parents=True, exist_ok=True)
    build_writer = pq.ParquetWriter(builds_output, BUILD_SCHEMA, compression="zstd")
    build_batch: list[dict[str, Any]] = []
    try:
        for build_id, item in sorted(build_acc.items()):
            build_batch.append({
                "source_dataset": "figshare:19314170", "source_version": source_version,
                "build_id": build_id, "project": item["project"], "language": item["language"],
                "build_started_at": item["started"], "build_year": item["year"], "era": item["era"],
                "job_count": item["count"], "duration_seconds_max": item["maximum"],
                "duration_seconds_sum": item["total"], "status": item["status"],
                "project_size_stratum": strata.get(item["project"], "unknown"), "eligible": True,
                "exclusion_reason": None, "label_version": LABEL_VERSION,
            })
            if len(build_batch) >= 25_000:
                build_writer.write_table(pa.Table.from_pylist(build_batch, schema=BUILD_SCHEMA))
                build_batch.clear()
        if build_batch:
            build_writer.write_table(pa.Table.from_pylist(build_batch, schema=BUILD_SCHEMA))
    finally:
        build_writer.close()

    jobs_record = output_record(jobs_output, rows, JOB_SCHEMA)
    jobs_record.update({"eligible_rows": eligible_rows, "excluded_rows": rows - eligible_rows})
    builds_record = output_record(builds_output, len(build_acc), BUILD_SCHEMA)
    builds_record["duration_rule"] = "max tr_duration across eligible job rows sharing tr_build_id"
    projects_record = output_record(projects_output, len(project_rows), PROJECT_SCHEMA)
    projects_record["size_thresholds_repository_commit_count"] = list(thresholds)
    records = [jobs_record, builds_record, projects_record]
    if source_output is not None:
        records.append(output_record(source_output, rows, SOURCE_SCHEMA))
    return records

