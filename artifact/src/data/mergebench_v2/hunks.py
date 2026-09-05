from __future__ import annotations

import hashlib

def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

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

