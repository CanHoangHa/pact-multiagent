"""Restore the pinned SWE-smith snapshot and run the existing normalizer."""
from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

from ...common import download_file, http_json, sha256_file, write_json
from .normalize import normalize

REVISION = "ea6d7173829c7ec8fa16c22055699ff2e9188091"
DATASET = "SWE-bench/SWE-smith"
EXPECTED_ROWS = 59136


def restore(root: Path = Path("data")) -> dict:
    api = http_json(f"https://huggingface.co/api/datasets/{DATASET}/revision/{REVISION}")
    if api.get("sha") != REVISION: raise RuntimeError("pinned SWE-smith revision mismatch")
    siblings = [item["rfilename"] for item in api.get("siblings", []) if item.get("rfilename", "").endswith(".parquet")]
    if len(siblings) != 11: raise RuntimeError(f"expected 11 SWE-smith parquet shards, found {len(siblings)}")
    raw_root = root / "raw" / "swe_smith" / REVISION
    raw_root.mkdir(parents=True, exist_ok=True)
    files = []
    for name in siblings:
        encoded = urllib.parse.quote(name, safe="/")
        url = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/{encoded}?download=true"
        files.append(download_file(url, raw_root / name, force=False))
    manifest = {"manifest_schema": "pact.dataset-manifest/v1", "dataset_id": DATASET, "source_url": f"https://huggingface.co/datasets/{DATASET}", "version": {"kind": "huggingface_git_revision", "revision": REVISION, "immutable": True}, "files": files, "curation": {"planned_sample_size": 3000, "planned_repository_count": 64, "sampling": "stratified_by_repository_size", "required_labels": ["repository", "target_files", "tests", "base_commit"]}}
    manifest_path = raw_root / "manifest.json"; write_json(manifest_path, manifest)
    normalized_path = root / "normalized" / "swe_smith_instances.parquet"
    record = normalize(manifest, normalized_path)
    if record["rows"] != EXPECTED_ROWS: raise RuntimeError(f"normalized row count mismatch: {record['rows']} != {EXPECTED_ROWS}")
    audit = {"dataset": DATASET, "revision": REVISION, "raw_shards": len(files), "raw_bytes": sum(item["bytes"] for item in files), "normalized": {"path": normalized_path.as_posix(), "rows": record["rows"], "eligible_rows": record["eligible_rows"], "bytes": normalized_path.stat().st_size, "sha256": sha256_file(normalized_path)}, "expected": {"rows": EXPECTED_ROWS, "curated_repositories": 131}, "normalization_semantics": "existing src/data/swesmith.py unchanged"}
    write_json(root / "metadata" / "swe_smith_restore_audit.json", audit)
    return audit


if __name__ == "__main__": print(json.dumps(restore(), indent=2))
