from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from ...normalize_common import LABEL_VERSION, manifest_file_paths, output_record, version_label


DIFF_FILE = re.compile(r"^diff --git a/(.*?) b/(.*?)$", re.MULTILINE)
EXTENSIONS = {
    ".py": "python", ".go": "go", ".rs": "rust", ".java": "java",
    ".js": "javascript", ".jsx": "javascript", ".ts": "typescript",
    ".tsx": "typescript", ".php": "php", ".c": "c", ".h": "c",
    ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp",
    ".rb": "ruby", ".cs": "csharp",
}

SCHEMA = pa.schema([
    ("source_dataset", pa.string()), ("source_version", pa.string()),
    ("source_record_id", pa.string()), ("instance_id", pa.string()),
    ("repo_source", pa.string()), ("repository_id", pa.string()),
    ("repository_owner", pa.string()), ("repository_name", pa.string()),
    ("base_commit_short", pa.string()), ("image_name", pa.string()),
    ("language", pa.string()), ("target_files", pa.list_(pa.string())),
    ("target_file_count", pa.int32()), ("fail_to_pass", pa.list_(pa.string())),
    ("pass_to_pass", pa.list_(pa.string())), ("test_files", pa.list_(pa.string())),
    ("patch", pa.string()), ("problem_statement", pa.string()),
    ("eligible", pa.bool_()), ("exclusion_reason", pa.string()),
    ("repository_size_stratum", pa.string()), ("label_version", pa.string()),
])


def parse_repository(value: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    if not value:
        return None, None, None, None
    encoded = value.split("/", 1)[-1]
    repo_part, dot, commit = encoded.rpartition(".")
    if not dot or "__" not in repo_part:
        return None, None, None, None
    owner, name = repo_part.split("__", 1)
    return f"{owner}/{name}", owner, name, commit or None


def target_files(patch: str | None) -> list[str]:
    if not patch:
        return []
    return list(dict.fromkeys(match[1] for match in DIFF_FILE.findall(patch)))


def infer_language(files: list[str]) -> str:
    languages = {EXTENSIONS.get(Path(name).suffix.lower()) for name in files}
    languages.discard(None)
    if not languages:
        return "unknown"
    return next(iter(languages)) if len(languages) == 1 else "mixed"


def normalize_row(row: dict[str, Any], source_version: str) -> dict[str, Any]:
    repository_id, owner, name, commit = parse_repository(row.get("repo"))
    files = target_files(row.get("patch"))
    fail = row.get("FAIL_TO_PASS") or []
    passed = row.get("PASS_TO_PASS") or []
    tests = list(dict.fromkeys(test.split("::", 1)[0] for test in fail + passed if test))
    reasons = []
    if not repository_id:
        reasons.append("missing_repository")
    if not commit:
        reasons.append("missing_base_commit")
    if not files:
        reasons.append("missing_target_files")
    if not fail:
        reasons.append("missing_fail_to_pass_tests")
    return {
        "source_dataset": "SWE-bench/SWE-smith", "source_version": source_version,
        "source_record_id": row.get("instance_id"), "instance_id": row.get("instance_id"),
        "repo_source": row.get("repo"), "repository_id": repository_id,
        "repository_owner": owner, "repository_name": name, "base_commit_short": commit,
        "image_name": row.get("image_name"), "language": infer_language(files),
        "target_files": files, "target_file_count": len(files), "fail_to_pass": fail,
        "pass_to_pass": passed, "test_files": tests, "patch": row.get("patch"),
        "problem_statement": row.get("problem_statement"), "eligible": not reasons,
        "exclusion_reason": ";".join(reasons) if reasons else None,
        "repository_size_stratum": "pending_git_measurement", "label_version": LABEL_VERSION,
    }


def normalize(manifest: dict[str, Any], output: Path) -> dict[str, Any]:
    inputs = manifest_file_paths(manifest, ".parquet")
    source = ds.dataset([str(path) for path in inputs], format="parquet")
    output.parent.mkdir(parents=True, exist_ok=True)
    writer = pq.ParquetWriter(output, SCHEMA, compression="zstd")
    row_count = eligible_count = 0
    try:
        for batch in source.scanner(batch_size=256).to_batches():
            rows = [normalize_row(row, version_label(manifest)) for row in batch.to_pylist()]
            writer.write_table(pa.Table.from_pylist(rows, schema=SCHEMA))
            row_count += len(rows)
            eligible_count += sum(bool(row["eligible"]) for row in rows)
    finally:
        writer.close()
    record = output_record(output, row_count, SCHEMA)
    record.update({"eligible_rows": eligible_count, "excluded_rows": row_count - eligible_count})
    return record

