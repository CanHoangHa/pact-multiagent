from __future__ import annotations

import hashlib
from dataclasses import dataclass

from . import PIPELINE_VERSION, SCHEMA_VERSION

def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ConflictHunk:
    """One Git conflict-marker block, retained before official case matching."""

    hunk_index: int
    ours_start: int
    ours_end: int
    theirs_start: int
    theirs_end: int
    ours_content: str
    theirs_content: str
    raw_conflict_content: str


def _line_range(start: int, end: int, *, empty_at: int) -> tuple[int, int]:
    if start >= end:
        return empty_at, empty_at
    return start + 1, end


def parse_conflict_hunks(
    conflict_content: str,
    *,
    repository: str,
    merge_commit: str,
    conflicted_file: str,
    resolved_content: str,
) -> list[dict]:
    """Parse Git marker blocks without discarding unmatched candidates.

    Line ranges are one-based and inclusive.  The parser deliberately keeps
    the marker lines in ``raw_conflict_content`` and does not attempt to
    interpret nested or malformed markers as valid hunks.
    """
    lines = conflict_content.splitlines(keepends=True)
    parsed: list[ConflictHunk] = []
    cursor = 0
    while cursor < len(lines):
        if not lines[cursor].startswith("<<<<<<<"):
            cursor += 1
            continue
        start = cursor
        separator = next(
            (idx for idx in range(start + 1, len(lines)) if lines[idx].startswith("=======")),
            None,
        )
        if separator is None:
            break
        end = next(
            (idx for idx in range(separator + 1, len(lines)) if lines[idx].startswith(">>>>>>>")),
            None,
        )
        if end is None:
            break
        ours = "".join(lines[start + 1 : separator])
        theirs = "".join(lines[separator + 1 : end])
        ours_start, ours_end = _line_range(start + 1, separator, empty_at=start + 1)
        theirs_start, theirs_end = _line_range(separator + 1, end, empty_at=separator + 1)
        parsed.append(
            ConflictHunk(
                hunk_index=len(parsed),
                ours_start=ours_start,
                ours_end=ours_end,
                theirs_start=theirs_start,
                theirs_end=theirs_end,
                ours_content=ours,
                theirs_content=theirs,
                raw_conflict_content="".join(lines[start : end + 1]),
            )
        )
        cursor = end + 1

    rows = []
    for hunk in parsed:
        candidate_key = f"{repository}:{merge_commit}:{conflicted_file}:{hunk.hunk_index}"
        rows.append(
            {
                "candidate_key": candidate_key,
                "hunk_key": candidate_key,
                "case_id": None,
                "conflicted_file": conflicted_file,
                "hunk_index": hunk.hunk_index,
                "ours_start": hunk.ours_start,
                "ours_end": hunk.ours_end,
                "theirs_start": hunk.theirs_start,
                "theirs_end": hunk.theirs_end,
                "ours_content": hunk.ours_content,
                "theirs_content": hunk.theirs_content,
                "raw_conflict_content": hunk.raw_conflict_content,
                "resolved_content": resolved_content,
                "ours_sha256": digest(hunk.ours_content),
                "theirs_sha256": digest(hunk.theirs_content),
                "raw_conflict_sha256": digest(hunk.raw_conflict_content),
                "resolved_sha256": digest(resolved_content),
                "schema_version": SCHEMA_VERSION,
                "pipeline_version": PIPELINE_VERSION,
            }
        )
    return rows

def validate_hunks(case_rows: list[dict], hunk_rows: list[dict]) -> None:
    cases = {r["case_id"] for r in case_rows}
    keys = set()
    counts = {cid: 0 for cid in cases}
    for row in hunk_rows:
        if row["hunk_key"] in keys: raise ValueError("G4 duplicate hunk_key")
        if row["case_id"] not in cases: raise ValueError("G4 hunk references unknown case")
        if row["hunk_index"] < 0 or row["ours_start"] < 0 or row["theirs_start"] < 0: raise ValueError("G4 invalid line range")
        keys.add(row["hunk_key"]); counts[row["case_id"]] += 1
        for field, hash_field in (("ours_content","ours_sha256"),("theirs_content","theirs_sha256"),
                                  ("raw_conflict_content","raw_conflict_sha256"),("resolved_content","resolved_sha256")):
            if row.get(hash_field) != digest(row.get(field, "")): raise ValueError("G4 content checksum mismatch")
    if any(v == 0 for v in counts.values()): raise ValueError("G4 COMPLETE case has no hunk")

