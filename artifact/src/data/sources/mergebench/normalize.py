from __future__ import annotations

import hashlib
import json
import re
import tarfile
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.ipc as ipc

from ...normalize_common import LABEL_VERSION, manifest_file_paths, output_record, version_label, write_rows


FENCE = re.compile(r"```([A-Za-z0-9_+#.-]*)\n(.*?)\n```", re.DOTALL)
OTHER_SIDE = re.compile(r"^>>>>>>>\s+([^\s]+)\s*$", re.MULTILINE)
LANGUAGE_NAMES = {
    "php": "php", "rust": "rust", "javascript": "javascript", "java": "java",
    "go": "go", "python": "python", "csharp": "csharp", "c": "c",
    "typescript": "typescript", "cpp": "cpp", "ruby": "ruby",
}

SCHEMA = pa.schema([
    ("source_dataset", pa.string()), ("source_version", pa.string()),
    ("source_record_id", pa.string()), ("case_id", pa.string()),
    ("source_member", pa.string()), ("dataset_family", pa.string()),
    ("split", pa.string()), ("source_row_index", pa.int64()),
    ("language", pa.string()), ("question", pa.string()), ("answer", pa.string()),
    ("prompt_json", pa.string()), ("conflict_snippet", pa.string()),
    ("other_side_ref", pa.string()), ("conflict_marker_count", pa.int32()),
    ("content_hash", pa.string()), ("duplicate_count", pa.int32()),
    ("normalization_eligible", pa.bool_()), ("replay_eligible", pa.bool_()),
    ("exclusion_reason", pa.string()), ("repository_id", pa.string()),
    ("merge_commit", pa.string()), ("conflicted_file", pa.string()),
    ("label_version", pa.string()),
])


def family_parts(member: str) -> tuple[str, str, str]:
    parts = Path(member).as_posix().split("/")
    family = parts[1]
    split = parts[-2]
    token = family.removeprefix("repos_").replace("reaper_", "").replace("github_", "")
    if token.endswith("_train"):
        token = token.removesuffix("_train")
    return family, split, LANGUAGE_NAMES.get(token, token)


def normalize(manifest: dict[str, Any], output: Path) -> dict[str, Any]:
    archive_path = manifest_file_paths(manifest, ".tar.gz")[0]
    raw_rows: list[dict[str, Any]] = []
    source_version = version_label(manifest)
    with tarfile.open(archive_path, "r:gz") as archive:
        members = sorted(member for member in archive.getmembers() if member.isfile() and member.name.endswith(".arrow"))
        for member in members:
            family, split, language = family_parts(member.name)
            stream = archive.extractfile(member)
            if stream is None:
                continue
            table = ipc.open_stream(stream).read_all()
            for index, row in enumerate(table.to_pylist()):
                question = row.get("question") or ""
                answer = row.get("answer") or ""
                fenced = FENCE.search(question)
                snippet = fenced.group(2) if fenced else None
                refs = OTHER_SIDE.findall(snippet or question)
                digest = hashlib.sha256((question + "\0" + answer).encode("utf-8")).hexdigest()
                case_id = hashlib.sha256(f"{member.name}:{index}:{digest}".encode()).hexdigest()[:24]
                raw_rows.append({
                    "source_dataset": "github:benedikt-schesch/Merge-Bench",
                    "source_version": source_version, "source_record_id": case_id,
                    "case_id": case_id, "source_member": member.name, "dataset_family": family,
                    "split": split, "source_row_index": index, "language": language,
                    "question": question, "answer": answer,
                    "prompt_json": json.dumps(row.get("prompt"), ensure_ascii=False, separators=(",", ":")),
                    "conflict_snippet": snippet, "other_side_ref": refs[-1] if refs else None,
                    "conflict_marker_count": (snippet or question).count("<<<<<<<"),
                    "content_hash": digest, "normalization_eligible": bool(question and answer),
                    "replay_eligible": False,
                    "exclusion_reason": "release_omits_repository_file_and_merge_provenance",
                    "repository_id": None, "merge_commit": None, "conflicted_file": None,
                    "label_version": LABEL_VERSION,
                })
    counts = Counter(row["content_hash"] for row in raw_rows)
    for row in raw_rows:
        row["duplicate_count"] = counts[row["content_hash"]]
    write_rows(output, SCHEMA, raw_rows)
    record = output_record(output, len(raw_rows), SCHEMA)
    record.update({
        "normalization_eligible_rows": sum(row["normalization_eligible"] for row in raw_rows),
        "replay_eligible_rows": 0,
        "distinct_content_rows": len(counts),
        "duplicate_rows": sum(count - 1 for count in counts.values()),
    })
    return record

