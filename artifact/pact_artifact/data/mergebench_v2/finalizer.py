from __future__ import annotations

from collections import defaultdict

from .ordering import assert_fingerprint_multiplicity, builder_order
from .streaming import fingerprint

def _fingerprint(row: dict) -> str:
    return row.get("question_answer_fingerprint") or fingerprint(row["question"], row["answer"])

def assign_official_identity(generated: list[dict], official: list[dict], *, ordering_proven: bool = True) -> list[dict]:
    """Join exact question/answer fingerprints after deterministic ordering.

    Duplicate groups are assigned only when multiplicity and order are both
    available; no fuzzy or arbitrary content-only selection is permitted.
    """
    if not ordering_proven: raise ValueError("duplicate identity is ambiguous without ordering proof")
    generated = [{**row, "question_answer_fingerprint": _fingerprint(row)} for row in generated]
    official = [{**row, "question_answer_fingerprint": _fingerprint(row)} for row in official]
    assert_fingerprint_multiplicity(generated, official)
    official_groups=defaultdict(list)
    for row in official: official_groups[row["question_answer_fingerprint"]].append(row)
    generated_groups=defaultdict(list)
    for row in builder_order(generated): generated_groups[row["question_answer_fingerprint"]].append(row)
    output=[]
    for fp, grows in generated_groups.items():
        orows=official_groups[fp]
        if len(grows) != len(orows): raise ValueError("duplicate group count mismatch")
        for grow, orow in zip(grows, orows):
            output.append({**grow, "case_id":orow["case_id"], "content_hash":orow["content_hash"],
                           "split":orow["split"], "official_member":orow["official_member"],
                           "official_row_index":orow["official_row_index"]})
    return builder_order(output)

def finalize_without_git(completed_records: list[dict], official_rows: list[dict]) -> dict:
    """Finalize only materialized completed records; never accepts a Git handle."""
    joined=assign_official_identity(completed_records,official_rows)
    if len(joined) != len(official_rows): raise ValueError("official source accounting mismatch")
    return {"cases":joined,"git_accessed":False,"enrichment_required":False,
            "source_cases":len(official_rows),"generated_cases":len(joined)}
