from __future__ import annotations

from collections import Counter

from . import SOURCE_CASE_COUNT

def validate_source_accounting(source_case_ids: set[str], status_rows: list[dict]) -> dict:
    ids=[r["case_id"] for r in status_rows]
    if len(ids) != len(set(ids)): raise ValueError("source accounting duplicate case")
    if set(ids) != source_case_ids: raise ValueError("source accounting missing or extra cases")
    return {"source_cases":len(source_case_ids),"status_counts":dict(Counter(r["status"] for r in status_rows)),
            "accounting_passed":len(source_case_ids)==SOURCE_CASE_COUNT}

def reject_weights_without_formula(edges: list[dict]) -> None:
    if any("weight" in row for row in edges): raise ValueError("PACT edge weights require an explicit formula")

