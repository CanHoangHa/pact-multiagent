from __future__ import annotations

import csv, hashlib, json
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import PIPELINE_VERSION, SCHEMA_VERSION

CASE_SCHEMA = pa.schema([
    ("case_id", pa.string()), ("content_hash", pa.string()), ("repository", pa.string()),
    ("merge_commit", pa.string()), ("parent_1", pa.string()), ("parent_2", pa.string()),
    ("conflicted_file", pa.string()), ("conflict_fingerprint", pa.string()),
    ("resolution_fingerprint", pa.string()), ("evidence_source", pa.string()),
    ("match_status", pa.string()), ("rejection_reason", pa.string()),
    ("schema_version", pa.string()), ("pipeline_version", pa.string()),
])
REPO_SCHEMA = pa.schema([
    ("repository", pa.string()), ("language", pa.string()), ("source_file", pa.string()),
    ("source_row_count", pa.int32()), ("evidence_source", pa.string()),
    ("match_status", pa.string()), ("repository_uid", pa.string()),
    ("schema_version", pa.string()), ("pipeline_version", pa.string()),
])

def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def build(source_parquet: Path, builder_input_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    source_rows = pq.read_table(source_parquet, columns=["case_id", "content_hash"]).to_pylist()
    case_rows = [{"case_id":r["case_id"], "content_hash":r["content_hash"], "repository":None,
        "merge_commit":None, "parent_1":None, "parent_2":None, "conflicted_file":None,
        "conflict_fingerprint":None, "resolution_fingerprint":None,
        "evidence_source":"official prebuilt release; Builder repository inspected; no case metadata artifact",
        "match_status":"REJECTED", "rejection_reason":"no deterministic case-level provenance bridge available",
        "schema_version":SCHEMA_VERSION, "pipeline_version":PIPELINE_VERSION} for r in source_rows]
    repos = {}
    for path in sorted(builder_input_dir.glob("builder_input_*.csv")):
        if path.stat().st_size < 100 or not path.read_text(encoding="utf-8", errors="replace").startswith(("repository,", "idx,")):
            continue
        with path.open(newline="", encoding="utf-8", errors="replace") as stream:
            rows=list(csv.DictReader(stream))
        for row in rows:
            repository=(row.get("repository") or "").strip()
            if not repository: continue
            language=(row.get("language") or "").strip().lower()
            key=(repository,language)
            repos[key]={"repository":repository,"language":language,"source_file":path.name,
                "source_row_count":len(rows),"evidence_source":"Merge-Bench-Builder main input_data repository-selection CSV",
                "match_status":"CANDIDATE","repository_uid":_sha(repository)[:24],
                "schema_version":SCHEMA_VERSION,"pipeline_version":PIPELINE_VERSION}
    pq.write_table(pa.Table.from_pylist(case_rows,schema=CASE_SCHEMA),output_dir/"candidate_provenance.parquet",compression="zstd")
    pq.write_table(pa.Table.from_pylist(sorted(repos.values(),key=lambda r:(r["repository"],r["language"])),schema=REPO_SCHEMA),output_dir/"candidate_repository_index.parquet",compression="zstd")
    audit={"schema":"pact.mergebench-v2-candidate-audit/1","source_cases":len(case_rows),
        "candidate_cases":0,"metadata_verified_cases":0,"ambiguous_cases":0,"rejected_cases":len(case_rows),
        "repository_candidates":len(repos),"candidate_languages":dict(Counter(r["language"] for r in repos.values())),
        "builder_repository":"https://github.com/benedikt-schesch/Merge-Bench-Builder",
        "builder_commit":"75efa749a7afb9612d0689dd4abe88a037de140d",
        "provenance_stages":["src/find_merges.py:get_merges","src/get_conflict_files.py:process_merge","src/extract_conflict_blocks.py:process_conflict_file","src/build_dataset.py:load_conflict_dataset"],
        "provenance_fields_created_in_intermediate":["repository","merge_commit","parent_1","parent_2","conflicts"],
        "provenance_disappearance":"build_dataset.py:load_conflict_dataset retains only question/answer; Dataset.save_to_disk has no repository/merge/file mapping",
        "deterministic_bridge_possible_without_builder_run":False,
        "notes":["input_data CSVs are repository-selection metadata, not case-level merge metadata","one C# input CSV endpoint returned 404 and was excluded"]}
    (output_dir/"candidate_audit.json").write_text(json.dumps(audit,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return audit

