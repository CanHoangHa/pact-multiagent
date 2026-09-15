from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import os
import shutil

class FailureClass(str, Enum):
    TRANSIENT_NETWORK="TRANSIENT_NETWORK"; GITHUB_RATE_LIMIT="GITHUB_RATE_LIMIT"
    STALE_CACHE="STALE_CACHE"; CORRUPT_CACHE="CORRUPT_CACHE"; CACHE_IO_ERROR="CACHE_IO_ERROR"
    MISSING_GIT_OBJECT="MISSING_GIT_OBJECT"; REPOSITORY_UNAVAILABLE="REPOSITORY_UNAVAILABLE"
    PROVENANCE_NOT_FOUND="PROVENANCE_NOT_FOUND"; PROVENANCE_AMBIGUOUS="PROVENANCE_AMBIGUOUS"
    REPLAY_MISMATCH="REPLAY_MISMATCH"; AST_UNSUPPORTED="AST_UNSUPPORTED"; AST_PARSE_FAILED="AST_PARSE_FAILED"
    BUILD_UNAVAILABLE="BUILD_UNAVAILABLE"; BUILD_FAILED="BUILD_FAILED"; TEST_FAILED="TEST_FAILED"
    COVERAGE_FAILED="COVERAGE_FAILED"; TERMINAL_REPOSITORY="TERMINAL_REPOSITORY"
    RESOURCE_BUDGET_EXCEEDED="RESOURCE_BUDGET_EXCEEDED"
    INTERNAL_PIPELINE_ERROR="INTERNAL_PIPELINE_ERROR"

TRANSIENT_FAILURES = frozenset({FailureClass.TRANSIENT_NETWORK, FailureClass.GITHUB_RATE_LIMIT,
                                FailureClass.STALE_CACHE, FailureClass.CACHE_IO_ERROR})

@dataclass(frozen=True)
class CachePolicy:
    root: Path = Path("artifact/mergebench_v2/cache")
    ceiling_bytes: int = 60 * 1024**3
    safety_floor_bytes: int = 25 * 1024**3

    @property
    def namespaces(self) -> dict[str, Path]:
        return {name: self.root / name for name in ("git", "worktrees", "build", "parser")}

def ensure_cache_layout(policy: CachePolicy) -> dict[str, Path]:
    """Create only the explicit ephemeral cache namespaces."""
    for path in policy.namespaces.values():
        path.mkdir(parents=True, exist_ok=True)
    return policy.namespaces

class CacheManager:
    """Lifecycle guard for ephemeral cache entries; no implicit cleanup."""
    def __init__(self, policy: CachePolicy):
        self.policy = policy
        self.namespaces = ensure_cache_layout(policy)

    def evict(self, cache_path: Path, *, lease_free: bool, artifact_complete: bool,
              quality_gate_passed: bool, checksums_exist: bool,
              git_evidence_materialized: bool, cache_safe_to_evict: bool) -> Path:
        if not lease_free:
            raise ValueError("cache eviction blocked by active lease")
        if not can_evict(artifact_complete=artifact_complete,
                         quality_gate_passed=quality_gate_passed,
                         checksums_exist=checksums_exist,
                         git_evidence_materialized=git_evidence_materialized,
                         cache_safe_to_evict=cache_safe_to_evict):
            raise ValueError("cache eviction safety gate failed")
        if not cache_path.exists():
            return cache_path
        quarantine = cache_path.with_name(cache_path.name + ".quarantine")
        if quarantine.exists():
            raise FileExistsError(quarantine)
        os.replace(cache_path, quarantine)
        shutil.rmtree(quarantine)
        return cache_path

def can_evict(*, artifact_complete: bool, quality_gate_passed: bool,
              checksums_exist: bool, git_evidence_materialized: bool,
              cache_safe_to_evict: bool) -> bool:
    return all((artifact_complete, quality_gate_passed, checksums_exist,
                git_evidence_materialized, cache_safe_to_evict))
