from __future__ import annotations

def verify_git_evidence(evidence: dict) -> dict:
    """Validate evidence produced by an external, bounded Git hydrator.

    This function never clones, fetches, checks out, scans, or deletes. The
    caller supplies already-materialized evidence from the repository worker.
    """
    required = ("repository_reachable", "merge_commit_exists", "parent_1_exists",
                "parent_2_exists", "historical_trees_available")
    missing = [key for key in required if evidence.get(key) is not True]
    if missing:
        raise ValueError("G2_GIT_VERIFY failed: " + ",".join(missing))
    return {"git_verified": True, "required_evidence": list(required)}

