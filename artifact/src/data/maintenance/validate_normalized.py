from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json
from ..normalize_common import read_json


def distinct_count(path: Path, column: str) -> int:
    values = pq.read_table(path, columns=[column])[column]
    return int(pc.count_distinct(values).as_py())


def validate(metadata_root: Path) -> Path:
    manifest_path = metadata_root / "normalization_manifest.json"
    manifest = read_json(manifest_path)
    checks: list[dict[str, Any]] = []
    output_by_name: dict[str, dict[str, Any]] = {}
    for record in manifest["outputs"]:
        path = Path(record["path"])
        output_by_name[path.name] = record
        observed_rows = pq.ParquetFile(path).metadata.num_rows
        observed_sha = sha256_file(path)
        checks.extend([
            {"name": f"{path.name}:row_count", "passed": observed_rows == record["rows"],
             "expected": record["rows"], "observed": observed_rows},
            {"name": f"{path.name}:sha256", "passed": observed_sha == record["sha256"],
             "expected": record["sha256"], "observed": observed_sha},
        ])

    identities = {
        "swe_smith_instances.parquet": "instance_id",
        "merge_bench_cases.parquet": "case_id",
        "travis_jobs.parquet": "source_row_id",
        "travis_builds.parquet": "build_id",
    }
    for filename, column in identities.items():
        record = output_by_name[filename]
        observed = distinct_count(Path(record["path"]), column)
        checks.append({
            "name": f"{filename}:{column}_unique", "passed": observed == record["rows"],
            "expected": record["rows"], "observed": observed,
        })

    repo_path = Path(output_by_name["repositories.parquet"]["path"])
    commit_path = Path(output_by_name["required_commits.parquet"]["path"])
    repositories = pq.read_table(repo_path).to_pylist()
    commits = pq.read_table(commit_path).to_pylist()
    repo_ids = {row["repository_id"] for row in repositories}
    commit_keys = {(row["repository_id"], row["commitish"]) for row in commits}
    checks.extend([
        {"name": "repositories:repository_id_unique", "passed": len(repo_ids) == len(repositories),
         "expected": len(repositories), "observed": len(repo_ids)},
        {"name": "required_commits:compound_key_unique", "passed": len(commit_keys) == len(commits),
         "expected": len(commits), "observed": len(commit_keys)},
        {"name": "required_commits:repository_foreign_key", "passed": all(
            row["repository_id"] in repo_ids for row in commits
        )},
    ])

    merge_path = Path(output_by_name["merge_bench_cases.parquet"]["path"])
    merge_labels = pq.read_table(
        merge_path, columns=["normalization_eligible", "replay_eligible", "exclusion_reason", "language", "split"]
    ).to_pylist()
    project_path = Path(output_by_name["travis_projects.parquet"]["path"])
    project_rows = pq.read_table(project_path).to_pylist()
    report = {
        "schema": "pact.normalization-audit/v1",
        "generated_at": utc_now(),
        "normalization_manifest": manifest_path.as_posix(),
        "normalization_manifest_sha256": sha256_file(manifest_path),
        "all_checks_pass": all(check["passed"] for check in checks),
        "checks": checks,
        "summaries": {
            "merge_bench": {
                "normalization_eligible": sum(row["normalization_eligible"] for row in merge_labels),
                "replay_eligible": sum(row["replay_eligible"] for row in merge_labels),
                "exclusion_reasons": dict(Counter(row["exclusion_reason"] for row in merge_labels)),
                "languages": dict(Counter(row["language"] for row in merge_labels)),
                "splits": dict(Counter(row["split"] for row in merge_labels)),
            },
            "travis_projects": {
                "size_strata": dict(Counter(row["project_size_stratum"] for row in project_rows)),
                "first_year": min(row["first_build_year"] for row in project_rows if row["first_build_year"]),
                "last_year": max(row["last_build_year"] for row in project_rows if row["last_build_year"]),
            },
            "repository_registry": {
                "rows": len(repositories),
                "required_for_clone": sum(row["required_for_clone"] for row in repositories),
                "required_commits": len(commits),
            },
        },
    }
    output = metadata_root / "normalization_audit.json"
    write_json(output, report)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate normalized PACT Parquet datasets")
    parser.add_argument("--metadata-root", type=Path, default=Path("data/metadata"))
    args = parser.parse_args()
    print(validate(args.metadata_root))


if __name__ == "__main__":
    main()

