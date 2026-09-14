from __future__ import annotations

def validate_history(rows: list[dict]) -> None:
    for row in rows:
        if row["history_requested"] != 50: raise ValueError("G4 history_requested must be 50")
        if row["history_used"] > 50 or row["history_used"] != len(row["historical_commits"]): raise ValueError("G4 history count mismatch")
        if row["future_leakage"]: raise ValueError("G4 temporal leakage")
        if len(row["commit_timestamps"]) != row["history_used"]: raise ValueError("G4 timestamp count mismatch")

def make_cochange(hunk_key: str, case_id: str, files: list[str], commits: list[str], cutoff_timestamp: str) -> list[dict]:
    return [{"hunk_key":hunk_key,"case_id":case_id,"cochanged_file":f,"cochange_frequency":len(commits),
             "evidence_commits":commits,"cutoff_timestamp":cutoff_timestamp,"future_leakage":False} for f in sorted(set(files))]

