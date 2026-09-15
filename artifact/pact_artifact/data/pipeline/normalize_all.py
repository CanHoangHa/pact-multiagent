from __future__ import annotations

import argparse
import platform
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..sources.mergebench import normalize as mergebench
from ..sources.swesmith import normalize as swesmith
from ..sources.travistorrent import normalize as travistorrent
from ..sources.travistorrent.schema import NORMALIZATION_VERSION
from ..sources.travistorrent.sample import make_sample as make_travis_sample
from ..common import sha256_file, utc_now, write_json
from ..normalize_common import (
    LABEL_VERSION, current_manifest, output_record, version_label, write_rows,
)


REPOSITORY_SCHEMA = pa.schema([
    ("repository_id", pa.string()), ("repository_owner", pa.string()),
    ("repository_name", pa.string()), ("source_datasets", pa.list_(pa.string())),
    ("source_record_count", pa.int64()), ("languages", pa.list_(pa.string())),
    ("required_for_clone", pa.bool_()), ("required_commits", pa.list_(pa.string())),
    ("eligibility", pa.string()), ("label_version", pa.string()),
])

COMMIT_SCHEMA = pa.schema([
    ("repository_id", pa.string()), ("commitish", pa.string()),
    ("commitish_kind", pa.string()), ("source_dataset", pa.string()),
    ("source_record_count", pa.int64()), ("resolution_status", pa.string()),
    ("label_version", pa.string()),
])


def build_registries(
    swe_path: Path, travis_projects_path: Path, repositories_path: Path, commits_path: Path
) -> list[dict[str, Any]]:
    repos: dict[str, dict[str, Any]] = {}
    commits: defaultdict[tuple[str, str], int] = defaultdict(int)
    swe = pq.read_table(swe_path, columns=[
        "repository_id", "repository_owner", "repository_name", "base_commit_short",
        "language", "eligible",
    ]).to_pylist()
    for row in swe:
        repository_id = row["repository_id"]
        if not repository_id:
            continue
        item = repos.setdefault(repository_id, {
            "owner": row["repository_owner"], "name": row["repository_name"],
            "sources": set(), "count": 0, "languages": set(), "commits": set(),
            "required": False,
        })
        item["sources"].add("SWE-bench/SWE-smith")
        item["count"] += 1
        if row["language"] and row["language"] != "unknown":
            item["languages"].add(row["language"])
        if row["eligible"] and row["base_commit_short"]:
            item["required"] = True
            item["commits"].add(row["base_commit_short"])
            commits[(repository_id, row["base_commit_short"])] += 1

    projects = pq.read_table(travis_projects_path).to_pylist()
    for row in projects:
        repository_id = row["project"]
        if not repository_id:
            continue
        owner, separator, name = repository_id.partition("/")
        item = repos.setdefault(repository_id, {
            "owner": owner if separator else None, "name": name if separator else repository_id,
            "sources": set(), "count": 0, "languages": set(), "commits": set(),
            "required": False,
        })
        item["sources"].add("figshare:19314170")
        item["count"] += row["job_rows"]
        if row["language"]:
            item["languages"].add(row["language"].lower())

    repository_rows = []
    for repository_id, item in sorted(repos.items()):
        repository_rows.append({
            "repository_id": repository_id, "repository_owner": item["owner"],
            "repository_name": item["name"], "source_datasets": sorted(item["sources"]),
            "source_record_count": item["count"], "languages": sorted(item["languages"]),
            "required_for_clone": item["required"], "required_commits": sorted(item["commits"]),
            "eligibility": "selected_source_candidate" if item["required"] else "metadata_only",
            "label_version": LABEL_VERSION,
        })
    commit_rows = [{
        "repository_id": repository_id, "commitish": commit,
        "commitish_kind": "short_git_sha", "source_dataset": "SWE-bench/SWE-smith",
        "source_record_count": count, "resolution_status": "pending_full_sha_resolution",
        "label_version": LABEL_VERSION,
    } for (repository_id, commit), count in sorted(commits.items())]
    write_rows(repositories_path, REPOSITORY_SCHEMA, repository_rows)
    write_rows(commits_path, COMMIT_SCHEMA, commit_rows)
    return [
        output_record(repositories_path, len(repository_rows), REPOSITORY_SCHEMA),
        output_record(commits_path, len(commit_rows), COMMIT_SCHEMA),
    ]


def normalize(raw_root: Path, output_root: Path, metadata_root: Path) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)
    source_manifests = {}
    for key, directory in (
        ("swe_smith", "swe_smith"), ("merge_bench", "merge_bench"),
        ("travis_torrent", "travis_torrent"),
    ):
        path, manifest = current_manifest(raw_root, directory)
        source_manifests[key] = (path, manifest)

    outputs: list[dict[str, Any]] = []
    swe_path = output_root / "swe_smith_instances.parquet"
    merge_path = output_root / "merge_bench_cases.parquet"
    jobs_path = output_root / "travis_jobs.parquet"
    builds_path = output_root / "travis_builds.parquet"
    projects_path = output_root / "travis_projects.parquet"
    source_rows_path = output_root / "travis_source_rows.parquet"
    delay_sample_path = output_root / "travis_delay_sample.parquet"
    repositories_path = output_root / "repositories.parquet"
    commits_path = output_root / "required_commits.parquet"

    outputs.append(swesmith.normalize(source_manifests["swe_smith"][1], swe_path))
    outputs.append(mergebench.normalize(source_manifests["merge_bench"][1], merge_path))
    outputs.extend(travistorrent.normalize(
        source_manifests["travis_torrent"][1], jobs_path, builds_path, projects_path,
        source_rows_path,
    ))
    delay_sample_metadata = make_travis_sample(
        builds_path,
        delay_sample_path,
        metadata_root / "travis_delay_sample.json",
    )
    outputs.append({
        "path": delay_sample_path.as_posix(),
        "rows": delay_sample_metadata["sample"]["rows"],
        "bytes": delay_sample_path.stat().st_size,
        "sha256": delay_sample_metadata["sample"]["sha256"],
        "schema": "pact.travistorrent.sample/v1",
    })
    outputs.extend(build_registries(swe_path, projects_path, repositories_path, commits_path))

    source_records = []
    for key, (path, manifest) in source_manifests.items():
        source_records.append({
            "key": key, "dataset_id": manifest["dataset_id"],
            "version": version_label(manifest), "manifest_path": path.as_posix(),
            "manifest_sha256": sha256_file(path),
        })
    normalization_manifest = {
        "schema": "pact.normalization-manifest/v2",
        "normalization_version": NORMALIZATION_VERSION,
        "generated_at": utc_now(),
        "runtime": {"python": platform.python_version(), "pyarrow": pa.__version__},
        "sources": source_records,
        "outputs": outputs,
        "rules": {
            "swe_smith_eligibility": "repository + short base commit + target files + FAIL_TO_PASS",
            "swe_smith_target_files": "b-side paths from diff --git headers",
            "merge_bench_replay_eligibility": "false when release lacks repository/file/merge provenance",
            "travis_job_eligibility": "non-missing project, build_id, job_id, and positive tr_duration",
            "travis_source_rows": "all 66 raw columns preserved as strings with source_row_id",
            "travis_delay_sample": "50,000 builds, proportional 3x3 stratification, deterministic SHA256 rank, project-level folds and inverse-probability weights",
            "travis_build_duration": "maximum tr_duration across eligible rows sharing tr_build_id",
            "travis_era": "early<=2014, middle=2015, late>=2016",
            "travis_project_size": "tertiles of maximum gh_repo_num_commits",
        },
        "warnings": [
            "SWE-Smith contains short commit identifiers encoded in repo/image names, not a base_commit column.",
            "Repository-size strata for SWE-Smith remain pending until Git repositories are cloned.",
            "Merge-Bench release records cannot support historical replay without rebuilding provenance.",
            "Travis build aggregation is derived; travis_source_rows is the lossless raw normalized source.",
        ],
        "derived_samples": [delay_sample_metadata],
    }
    manifest_path = metadata_root / "normalization_manifest.json"
    write_json(manifest_path, normalization_manifest)
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize all pinned PACT source datasets")
    parser.add_argument("--raw-root", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-root", type=Path, default=Path("data/normalized"))
    parser.add_argument("--metadata-root", type=Path, default=Path("data/metadata"))
    args = parser.parse_args()
    print(normalize(args.raw_root, args.output_root, args.metadata_root))


if __name__ == "__main__":
    main()

