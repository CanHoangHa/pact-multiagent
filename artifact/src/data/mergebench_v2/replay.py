from __future__ import annotations

def verify_replay(*, stored_conflict: str, replay_conflict: str,
                  resolution_commit: str | None, merge_exit_code: int) -> dict:
    if not resolution_commit:
        raise ValueError("historical resolution reference is required")
    if merge_exit_code == 0 or stored_conflict != replay_conflict:
        raise ValueError("G3_REPLAY replay mismatch")
    return {"merge_exit_code": merge_exit_code, "replay_verified": True}

