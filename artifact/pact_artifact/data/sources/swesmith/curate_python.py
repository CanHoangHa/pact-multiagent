from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from ...common import sha256_file, utc_now, write_json
from ...normalize_common import LABEL_VERSION


CURATION_VERSION = "pact.swesmith-python/v1"

CLONE_PLAN_SCHEMA = pa.schema([
    ("repository_id", pa.string()), ("repo_source", pa.string()),
    ("primary_clone_url", pa.string()), ("fallback_clone_url", pa.string()),
    ("short_commit", pa.string()), ("instance_count", pa.int64()),
    ("language", pa.string()), ("clone_required", pa.bool_()),
    ("curation_version", pa.string()),
])


def build_clone_plan(table: pa.Table) -> list[dict]:
    grouped: dict[tuple[str, str, str], int] = Counter()
    for row in table.select([
        "repository_id", "repo_source", "base_commit_short"
    ]).to_pylist():
        grouped[(row["repository_id"], row["repo_source"], row["base_commit_short"])] += 1
    rows = []
    for (repository_id, repo_source, short_commit), count in sorted(grouped.items()):
        rows.append({
            "repository_id": repository_id,
            "repo_source": repo_source,
            "primary_clone_url": f"https://github.com/{repo_source}.git",
            "fallback_clone_url": f"https://github.com/{repository_id}.git",
            "short_commit": short_commit,
            "instance_count": count,
            "language": "python",
            "clone_required": True,
            "curation_version": CURATION_VERSION,
        })
    return rows


def curate(source: Path, output_root: Path, metadata_root: Path) -> Path:
    source_table = pq.read_table(source)
    python_table = source_table.filter(pc.equal(source_table["language"], "python"))
    if len(python_table) == 0:
        raise RuntimeError("SWE-Smith normalization contains no Python instances")
    output_root.mkdir(parents=True, exist_ok=True)
    metadata_root.mkdir(parents=True, exist_ok=True)
    instances_path = output_root / "swe_smith_python_instances.parquet"
    plan_path = output_root / "swe_smith_python_clone_plan.parquet"
    pq.write_table(python_table, instances_path, compression="zstd")
    plan_rows = build_clone_plan(python_table)
    pq.write_table(pa.Table.from_pylist(plan_rows, schema=CLONE_PLAN_SCHEMA), plan_path, compression="zstd")
    manifest = {
        "schema": "pact.curation-manifest/v1",
        "curation_version": CURATION_VERSION,
        "generated_at": utc_now(),
        "source": {
            "path": source.as_posix(), "sha256": sha256_file(source),
            "rows": len(source_table), "normalization_version": LABEL_VERSION,
        },
        "rule": "language == python, where language is derived from patch target-file extensions",
        "outputs": [
            {"path": instances_path.as_posix(), "rows": len(python_table),
             "bytes": instances_path.stat().st_size, "sha256": sha256_file(instances_path)},
            {"path": plan_path.as_posix(), "rows": len(plan_rows),
             "bytes": plan_path.stat().st_size, "sha256": sha256_file(plan_path)},
        ],
        "observed_population": {
            "python_instances": len(python_table),
            "repositories": len({row["repository_id"] for row in plan_rows}),
            "repository_commits": len(plan_rows),
        },
        "proposal_reconciliation": {
            "decision": "accept_as_matching_python_population",
            "proposal_approximation": "approximately 50,000 instances / 128 repositories",
            "observed": f"{len(python_table)} instances / {len(plan_rows)} repositories",
        },
    }
    manifest_path = metadata_root / "swe_smith_python_curation.json"
    write_json(manifest_path, manifest)
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Curate the Python-only SWE-Smith population")
    parser.add_argument("--source", type=Path, default=Path("data/normalized/swe_smith_instances.parquet"))
    parser.add_argument("--output-root", type=Path, default=Path("data/curated"))
    parser.add_argument("--metadata-root", type=Path, default=Path("data/metadata"))
    args = parser.parse_args()
    print(curate(args.source, args.output_root, args.metadata_root))


if __name__ == "__main__":
    main()

