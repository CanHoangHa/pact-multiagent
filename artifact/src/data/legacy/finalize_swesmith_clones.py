from __future__ import annotations

import argparse
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from ..common import sha256_file, utc_now, write_json


def finalize(root: Path) -> dict:
    curated = root / "data/curated/swe_smith_python_instances.parquet"
    resolved = root / "data/metadata/resolved_python_original_repositories.parquet"
    output = root / "data/curated/swe_smith_python_instances_resolved.parquet"
    instances = pq.read_table(curated)
    repos = pq.read_table(resolved).to_pylist()
    by_repo = {r["repository_id"]: r for r in repos}
    rows = instances.to_pylist()
    missing = []
    for row in rows:
        r = by_repo.get(row["repository_id"])
        if not r or r.get("status") != "resolved_and_checked_out":
            missing.append(row["repository_id"])
            continue
        row.update(
            full_commit=r["full_commit"],
            repository_local_path=r["local_path"],
            commit_resolution_status=r["status"],
            git_history_available=bool(r.get("history_commit_count", 0) > 0),
            clone_source=r["clone_url"],
            clone_version=r.get("clone_version"),
        )
    if missing:
        raise RuntimeError(f"Unresolved repositories: {sorted(set(missing))}")
    output.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), output, compression="zstd")
    manifest = {
        "manifest_schema": "pact.dataset-manifest/v1",
        "dataset_id": "swe-smith-python-resolved",
        "created_at": utc_now(),
        "source": {"path": curated.as_posix(), "sha256": sha256_file(curated)},
        "repository_resolution": {"path": resolved.as_posix(), "sha256": sha256_file(resolved)},
        "output": {"path": output.as_posix(), "rows": len(rows), "sha256": sha256_file(output), "bytes": output.stat().st_size},
        "resolved_repositories": len(by_repo),
        "rule": "Only instances whose original repository was fully cloned and checked out at the resolved full commit are retained.",
    }
    write_json(root / "data/metadata/swesmith_python_resolved_manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    print(json.dumps(finalize(args.root), indent=2))


if __name__ == "__main__":
    main()
