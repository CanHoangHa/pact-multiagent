from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from .common import sha256_file


LABEL_VERSION = "pact.normalization/v1"


def read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def current_manifest(raw_root: Path, dataset_dir: str) -> tuple[Path, dict[str, Any]]:
    latest = read_json(raw_root / dataset_dir / "LATEST.json")
    manifest_path = raw_root / latest["manifest"]
    return manifest_path, read_json(manifest_path)


def version_label(manifest: dict[str, Any]) -> str:
    version = manifest["version"]
    if "revision" in version:
        return str(version["revision"])
    if "release_id" in version:
        return f"release-{version['release_id']}"
    if "article_id" in version:
        return f"article-{version['article_id']}-v{version['version']}"
    return json.dumps(version, sort_keys=True, separators=(",", ":"))


def manifest_file_paths(manifest: dict[str, Any], suffix: str) -> list[Path]:
    return [Path(record["path"]) for record in manifest["files"] if record["path"].endswith(suffix)]


def write_rows(path: Path, schema: pa.Schema, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path, compression="zstd")


def output_record(path: Path, rows: int, schema: pa.Schema) -> dict[str, Any]:
    return {
        "path": path.as_posix(),
        "rows": rows,
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "schema": {field.name: str(field.type) for field in schema},
    }

