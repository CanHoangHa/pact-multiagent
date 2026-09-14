from __future__ import annotations

import csv, hashlib, json, os, tempfile
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from . import PIPELINE_VERSION, SCHEMA_VERSION
from .runtime import repository_uid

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


def recover_csharp_source(release_scope_dir: Path, destination: Path, *, expected_rows: int = 1000) -> dict:
    """Reconstruct the missing C# input from the frozen release-scope ledger.

    The pinned raw URL currently returns 404.  The release-scope audit was
    generated when that URL was available and retains all 1,000 repository
    identities and their original input ranks.  This recovery therefore
    preserves the original source order/identity set without selecting from
    runtime state or replay outcomes.  Only fields consumed by this pipeline
    are emitted; no unavailable metadata is fabricated.
    """
    scope = Path(release_scope_dir)
    table = pq.read_table(scope / "selected_repositories_by_language.parquet")
    rows = [row for row in table.to_pylist()
            if row.get("language") == "csharp"
            and row.get("source_csv") == "builder_input_repos_reaper_C#_0_1000.csv"]
    rows.sort(key=lambda row: int(row["selection_rank"]))
    identities = [str(row.get("normalized_repository") or "").strip().lower() for row in rows]
    repositories = [str(row.get("repository") or "").strip() for row in rows]
    if len(rows) != expected_rows or len(set(identities)) != len(rows) or any(not value for value in repositories):
        raise ValueError(f"release scope does not contain the verified {expected_rows} unique C# source rows")
    if [int(row["selection_rank"]) for row in rows] != list(range(expected_rows)):
        raise ValueError(f"C# release source ranks are not the complete deterministic 0..{expected_rows - 1} sequence")

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=destination.name + ".partial-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["idx", "repository", "language"])
            for index, repository in enumerate(repositories):
                writer.writerow([index, repository, "CSharp"])
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, destination)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    return {
        "source_origin": "release_scope_001/selected_repositories_by_language.parquet",
        "source_url": "https://raw.githubusercontent.com/benedikt-schesch/Merge-Bench-Builder/75efa749a7afb9612d0689dd4abe88a037de140d/input_data/repos_reaper_C%23_0_1000.csv",
        "source_checksum": digest,
        "source_rows": len(rows),
        "rows_written": len(rows),
        "recovery_method": "release-derived identity/order reconstruction; no unavailable metadata fabricated",
        "builder_commit": "75efa749a7afb9612d0689dd4abe88a037de140d",
    }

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
                "match_status":"CANDIDATE","repository_uid":repository_uid(repository),
                "schema_version":SCHEMA_VERSION,"pipeline_version":PIPELINE_VERSION}
    pq.write_table(pa.Table.from_pylist(case_rows,schema=CASE_SCHEMA),output_dir/"candidate_provenance.parquet",compression="zstd")
    pq.write_table(pa.Table.from_pylist(sorted(repos.values(),key=lambda r:(r["repository"],r["language"])),schema=REPO_SCHEMA),output_dir/"candidate_repository_index.parquet",compression="zstd")
    source_files = []
    for path in sorted(builder_input_dir.glob("builder_input_*.csv")):
        if path.stat().st_size >= 100 and path.read_text(encoding="utf-8", errors="replace").startswith(("repository,", "idx,")):
            source_files.append({"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    audit={"schema":"pact.mergebench-v2-candidate-audit/1","source_cases":len(case_rows),
        "candidate_cases":0,"metadata_verified_cases":0,"ambiguous_cases":0,"rejected_cases":len(case_rows),
        "repository_candidates":len(repos),"candidate_languages":dict(Counter(r["language"] for r in repos.values())),
        "builder_repository":"https://github.com/benedikt-schesch/Merge-Bench-Builder",
        "builder_commit":"75efa749a7afb9612d0689dd4abe88a037de140d",
        "provenance_stages":["src/find_merges.py:get_merges","src/get_conflict_files.py:process_merge","src/extract_conflict_blocks.py:process_conflict_file","src/build_dataset.py:load_conflict_dataset"],
        "provenance_fields_created_in_intermediate":["repository","merge_commit","parent_1","parent_2","conflicts"],
        "provenance_disappearance":"build_dataset.py:load_conflict_dataset retains only question/answer; Dataset.save_to_disk has no repository/merge/file mapping",
        "deterministic_bridge_possible_without_builder_run":False,
        "source_files": source_files,
        "notes":["input_data CSVs are repository-selection metadata, not case-level merge metadata",
                 "C# source recovered from release_scope_001 identity/order ledger after pinned raw endpoint returned 404"]}
    (output_dir/"candidate_audit.json").write_text(json.dumps(audit,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    return audit

