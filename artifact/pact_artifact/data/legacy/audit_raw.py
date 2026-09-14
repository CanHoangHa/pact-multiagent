from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
import tarfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from ..common import md5_file, sha256_file, utc_now, write_json
from ..sources.travistorrent.schema import validate_header


def read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def resolve_manifests(raw_root: Path) -> list[Path]:
    index_path = raw_root / "dataset_index.json"
    if index_path.exists():
        index = read_json(index_path)
        return [raw_root / relative for relative in index["manifests"]]
    # A source-specific repair may be run before fetch_all has emitted the
    # aggregate index. Discover only manifest files under dataset directories.
    manifests = sorted(
        path for path in raw_root.glob("*/**/manifest.json") if path.parent.parent == raw_root / path.parent.parent.name
    )
    if manifests:
        return manifests
    raise FileNotFoundError(f"No dataset_index.json or dataset manifests under {raw_root}")


def audit_integrity(manifest_path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    results = []
    for record in manifest.get("files", []):
        path = Path(record["path"])
        if not path.is_absolute():
            path = Path.cwd() / path
        exists = path.is_file()
        observed_sha256 = sha256_file(path) if exists else None
        item = {
            "path": record["path"],
            "exists": exists,
            "expected_bytes": record.get("bytes"),
            "observed_bytes": path.stat().st_size if exists else None,
            "expected_sha256": record.get("sha256"),
            "observed_sha256": observed_sha256,
            "sha256_ok": exists and observed_sha256 == record.get("sha256"),
        }
        if record.get("source_md5") and exists:
            item["source_md5_ok"] = md5_file(path).lower() == record["source_md5"].lower()
        results.append(item)
    return {
        "manifest": manifest_path.as_posix(),
        "files": results,
        "all_files_valid": bool(results) and all(
            item["exists"]
            and item["sha256_ok"]
            and item["expected_bytes"] == item["observed_bytes"]
            and item.get("source_md5_ok", True)
            for item in results
        ),
    }


def audit_swesmith(manifest: dict[str, Any]) -> dict[str, Any]:
    try:
        import pyarrow.dataset as ds
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RuntimeError("PyArrow is required to audit SWE-Smith Parquet files") from exc

    paths = [Path(item["path"]) for item in manifest["files"] if item["path"].endswith(".parquet")]
    row_counts = {path.name: pq.ParquetFile(path).metadata.num_rows for path in paths}
    dataset = ds.dataset([str(path) for path in paths], format="parquet")
    fields = {field.name: str(field.type) for field in dataset.schema}
    identity_columns = [name for name in ("instance_id", "repo", "image_name") if name in fields]
    identity_table = dataset.scanner(columns=identity_columns).to_table().to_pydict()
    repositories = sorted(set(identity_table.get("repo", [])))
    images = set(identity_table.get("image_name", []))
    return {
        "format": "parquet",
        "shards": len(paths),
        "rows": sum(row_counts.values()),
        "rows_by_shard": row_counts,
        "schema": fields,
        "distinct_repositories": len(repositories),
        "distinct_images": len(images),
        "repository_examples": repositories[:10],
        "label_readiness": {
            "repository": "repo" in fields,
            "instance": "instance_id" in fields,
            "tests": "FAIL_TO_PASS" in fields and "PASS_TO_PASS" in fields,
            "patch": "patch" in fields,
            "base_commit": "base_commit" in fields,
        },
    }


def audit_mergebench(manifest: dict[str, Any]) -> dict[str, Any]:
    archives = [Path(item["path"]) for item in manifest["files"] if item["path"].endswith(".tar.gz")]
    if len(archives) != 1:
        raise RuntimeError(f"Expected one Merge-Bench tar.gz asset, found {len(archives)}")
    with tarfile.open(archives[0], "r:gz") as archive:
        members = [member for member in archive.getmembers() if member.isfile()]
        unsafe = [
            member.name
            for member in members
            if PurePosixPath(member.name).is_absolute() or ".." in PurePosixPath(member.name).parts
        ]
        suffixes = Counter("".join(PurePosixPath(member.name).suffixes) or "<none>" for member in members)
        top_levels = Counter(PurePosixPath(member.name).parts[0] for member in members)
        examples = [member.name for member in members[:25]]
        unpacked_bytes = sum(member.size for member in members)
    return {
        "format": "tar.gz",
        "archive_files": len(members),
        "unpacked_bytes": unpacked_bytes,
        "unsafe_member_count": len(unsafe),
        "unsafe_member_examples": unsafe[:10],
        "suffix_counts": dict(sorted(suffixes.items())),
        "top_level_counts": dict(top_levels.most_common()),
        "member_examples": examples,
    }


def _is_missing(value: str) -> bool:
    return not value.strip() or value.strip().lower() in {"na", "nan", "null", "none", "\\n"}


def audit_travistorrent(manifest: dict[str, Any]) -> dict[str, Any]:
    files = [Path(item["path"]) for item in manifest["files"] if item["path"].endswith(".csv.gz")]
    if len(files) != 1:
        raise RuntimeError(f"Expected one TravisTorrent csv.gz, found {len(files)}")
    csv.field_size_limit(min(sys.maxsize, 16 * 1024 * 1024))
    rows = malformed = missing_duration = 0
    projects: set[str] = set()
    with gzip.open(files[0], "rt", encoding="utf-8-sig", errors="strict", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = reader.fieldnames or []
        validate_header(columns)
        duration_column = "tr_duration" if "tr_duration" in columns else None
        project_column = "gh_project_name" if "gh_project_name" in columns else None
        for row in reader:
            rows += 1
            if None in row:
                malformed += 1
            if duration_column and _is_missing(row.get(duration_column, "")):
                missing_duration += 1
            if project_column and not _is_missing(row.get(project_column, "")):
                projects.add(row[project_column])
    return {
        "format": "csv.gz",
        "rows": rows,
        "columns": columns,
        "column_count": len(columns),
        "duration_column": duration_column,
        "missing_duration_rows": missing_duration if duration_column else None,
        "eligible_duration_rows": rows - missing_duration if duration_column else None,
        "missing_duration_fraction": missing_duration / rows if rows and duration_column else None,
        "distinct_projects": len(projects),
        "malformed_rows": malformed,
    }


def audit(raw_root: Path, metadata_root: Path) -> Path:
    reports: list[dict[str, Any]] = []
    for manifest_path in resolve_manifests(raw_root):
        manifest = read_json(manifest_path)
        dataset_id = manifest["dataset_id"]
        integrity = audit_integrity(manifest_path, manifest)
        if "SWE-smith" in dataset_id:
            content = audit_swesmith(manifest)
        elif "Merge-Bench" in dataset_id:
            content = audit_mergebench(manifest)
        elif dataset_id.startswith("figshare:"):
            content = audit_travistorrent(manifest)
        else:
            raise RuntimeError(f"No auditor registered for {dataset_id}")
        reports.append({
            "dataset_id": dataset_id,
            "version": manifest["version"],
            "labels": manifest.get("labels", {"raw_status": "unfiltered"}),
            "curation": manifest["curation"],
            "integrity": integrity,
            "content": content,
        })
    report = {
        "schema": "pact.raw-data-audit/v1",
        "generated_at": utc_now(),
        "raw_root": raw_root.as_posix(),
        "all_datasets_valid": all(item["integrity"]["all_files_valid"] for item in reports),
        "datasets": reports,
    }
    output = metadata_root / "raw_data_audit.json"
    write_json(output, report)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit downloaded PACT datasets and emit derived metadata")
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--metadata-root", type=Path, default=Path("data/metadata"))
    args = parser.parse_args()
    print(audit(args.raw_root, args.metadata_root))


if __name__ == "__main__":
    main()
