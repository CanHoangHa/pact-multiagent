from __future__ import annotations

COMPARISON_FIELDS = ("repository", "merge_commit", "parent_1", "parent_2",
                     "conflicted_file", "hunk_count", "conflict_hashes",
                     "resolved_hashes", "history_used", "cochange_features")

def compare_legacy(v2: dict, legacy: dict) -> dict:
    differences = [field for field in COMPARISON_FIELDS if v2.get(field) != legacy.get(field)]
    if not legacy: outcome = "V2_ONLY"
    elif not v2: outcome = "LEGACY_ONLY"
    elif differences: outcome = "DISAGREE"
    else: outcome = "AGREE"
    return {"outcome": outcome, "differences": differences, "fields": list(COMPARISON_FIELDS)}

