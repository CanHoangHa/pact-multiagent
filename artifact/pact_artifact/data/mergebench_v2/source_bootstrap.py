from __future__ import annotations

import hashlib, json, re, shutil, tarfile
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.ipc as ipc
import pyarrow.parquet as pq

from . import PIPELINE_VERSION, SCHEMA_VERSION, SOURCE_CASE_COUNT
from .source import case_id, content_hash, validate_source_rows

FENCE = re.compile(r"```([A-Za-z0-9_+#.-]*)\n(.*?)\n```", re.DOTALL)
LANGUAGES = {"php":"php", "rust":"rust", "javascript":"javascript", "java":"java", "go":"go",
             "python":"python", "csharp":"csharp", "c":"c", "typescript":"typescript", "cpp":"cpp", "ruby":"ruby"}
SOURCE_SCHEMA = pa.schema([
    ("case_id", pa.string()), ("content_hash", pa.string()), ("official_member", pa.string()),
    ("official_row_index", pa.int64()), ("language", pa.string()), ("split", pa.string()),
    ("question", pa.string()), ("answer", pa.string()), ("conflict_snippet", pa.string()),
    ("prompt_json", pa.string()), ("source_archive_sha256", pa.string()),
    ("schema_version", pa.string()), ("pipeline_version", pa.string()),
])

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _parts(member: str) -> tuple[str, str]:
    parts = Path(member).as_posix().split("/")
    family, split = parts[1], parts[-2]
    token = family.removeprefix("repos_").replace("reaper_", "").replace("github_", "")
    if token.endswith("_train"):
        token = token.removesuffix("_train")
    return LANGUAGES.get(token, token), split

def bootstrap(archive: Path, output_root: Path) -> dict:
    output_root.mkdir(parents=True, exist_ok=True)
    archive_sha = _sha256(archive)
    rows = []
    with tarfile.open(archive, "r:gz") as tar:
        members = sorted((m for m in tar.getmembers() if m.isfile() and m.name.endswith(".arrow")), key=lambda m: m.name)
        for member in members:
            language, split = _parts(member.name)
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError(f"cannot read official member: {member.name}")
            table = ipc.open_stream(stream).read_all()
            for index, source_row in enumerate(table.to_pylist()):
                question = source_row.get("question") or ""
                answer = source_row.get("answer") or ""
                digest = content_hash(question, answer)
                snippet_match = FENCE.search(question)
                snippet = snippet_match.group(2) if snippet_match else None
                rows.append({"case_id": case_id(member.name, index, digest), "content_hash": digest,
                    "official_member": member.name, "official_row_index": index, "language": language,
                    "split": split, "question": question, "answer": answer, "conflict_snippet": snippet,
                    "prompt_json": json.dumps(source_row.get("prompt"), ensure_ascii=False, separators=(",", ":")),
                    "source_archive_sha256": archive_sha, "schema_version": SCHEMA_VERSION,
                    "pipeline_version": PIPELINE_VERSION})
    validate_source_rows(rows)
    table = pa.Table.from_pylist(rows, schema=SOURCE_SCHEMA)
    output = output_root / "official_cases.parquet"
    pq.write_table(table, output, compression="zstd")
    def fp(row):
        return "\0".join(str(row.get(k) or "") for k in ("language", "question", "answer", "conflict_snippet", "split"))
    multiset = hashlib.sha256("\n".join(sorted(fp(row) for row in rows)).encode()).hexdigest()
    manifest = {"manifest_schema":"pact.mergebench-v2-source-manifest/1", "source_repository":"benedikt-schesch/Merge-Bench",
        "release_id":271864749, "tag":"main", "asset":"merges.tar.gz", "archive_sha256":archive_sha,
        "archive_bytes":archive.stat().st_size, "official_cases":len(rows), "parquet_path":output.as_posix(),
        "parquet_sha256":_sha256(output), "parquet_bytes":output.stat().st_size, "schema":{f.name:str(f.type) for f in SOURCE_SCHEMA},
        "split_counts":dict(Counter(r["split"] for r in rows)), "language_counts":dict(Counter(r["language"] for r in rows)),
        "semantic_multiset_sha256":multiset, "identity_algorithm":"sha256(member:row_index:sha256(question + NUL + answer))[:24]",
        "content_hash_algorithm":"sha256(question + NUL + answer)", "authoritative":True}
    (output_root / "source_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    audit = {"schema":"pact.mergebench-v2-source-audit/1", "g0_source":"PASS", "checks":{
        "rows_12331":len(rows)==SOURCE_CASE_COUNT, "case_ids_unique":len({r["case_id"] for r in rows})==len(rows),
        "content_hashes_recomputed":all(r["content_hash"]==content_hash(r["question"],r["answer"]) for r in rows),
        "case_ids_recomputed":all(r["case_id"]==case_id(r["official_member"],r["official_row_index"],r["content_hash"]) for r in rows),
        "train_3424":sum(r["split"]=="train" for r in rows)==3424, "test_8907":sum(r["split"]=="test" for r in rows)==8907,
        "semantic_multiset_known":multiset=="aaeeb4b13e2ba34699a2a8f64193bf39549793af68319556a3acc63bb38f1ccf",
        "archive_sha_known":archive_sha=="4f0b63409776c7d987b808dd85959c40a09160c6f155381b66a9ed8356ea6ff8"},
        "rows":len(rows), "source_manifest":"source_manifest.json"}
    audit["g0_source"] = "PASS" if all(audit["checks"].values()) else "FAIL"
    (output_root / "source_audit.json").write_text(json.dumps(audit, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    if audit["g0_source"] != "PASS": raise RuntimeError("G0_SOURCE failed")
    return audit

