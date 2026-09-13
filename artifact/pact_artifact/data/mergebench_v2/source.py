from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Iterable

from . import SOURCE_CASE_COUNT

SOURCE_COLUMNS = ("case_id", "content_hash", "official_member", "official_row_index",
                  "language", "split", "question", "answer", "conflict_snippet")

def content_hash(question: str, answer: str) -> str:
    return hashlib.sha256((question + "\0" + answer).encode("utf-8")).hexdigest()

def case_id(official_member: str, official_row_index: int, digest: str) -> str:
    return hashlib.sha256(f"{official_member}:{official_row_index}:{digest}".encode()).hexdigest()[:24]

def validate_source_rows(rows: Iterable[dict], expected_count: int = SOURCE_CASE_COUNT) -> list[dict]:
    result = list(rows)
    if len(result) != expected_count:
        raise ValueError(f"G0_SOURCE row count {len(result)} != {expected_count}")
    seen = set()
    for row in result:
        # Empty question/answer/snippet values are source facts; only absent
        # fields violate source identity. Downstream completeness gates decide
        # whether a case can be COMPLETE.
        missing = [key for key in SOURCE_COLUMNS if row.get(key) is None]
        if missing:
            raise ValueError(f"G0_SOURCE missing fields: {missing}")
        digest = content_hash(row["question"], row["answer"])
        if row["content_hash"] != digest or row["case_id"] != case_id(row["official_member"], row["official_row_index"], digest):
            raise ValueError(f"G0_SOURCE identity mismatch: {row['case_id']}")
        if row["case_id"] in seen:
            raise ValueError(f"G0_SOURCE duplicate case_id: {row['case_id']}")
        seen.add(row["case_id"])
    return result

def source_summary(rows: Iterable[dict]) -> dict:
    rows = list(rows)
    return {"rows": len(rows), "languages": dict(Counter(r["language"] for r in rows)),
            "splits": dict(Counter(r["split"] for r in rows)), "case_ids_unique": len({r["case_id"] for r in rows}) == len(rows)}
