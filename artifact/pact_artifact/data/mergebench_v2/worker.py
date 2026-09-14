from __future__ import annotations

import json, os, uuid
from dataclasses import dataclass
from pathlib import Path
from . import PIPELINE_VERSION, SCHEMA_VERSION
from .git_cache import FailureClass, TRANSIENT_FAILURES

TERMINAL_STATUSES = frozenset({"COMPLETE","UNRESOLVED_PROVENANCE","PROVENANCE_AMBIGUOUS","MISSING_GIT_OBJECT",
 "REPLAY_MISMATCH","AST_UNSUPPORTED","STATIC_ANALYSIS_FAILED","BUILD_UNAVAILABLE","TEST_FAILED",
 "COVERAGE_FAILED","TERMINAL_REPOSITORY","RESOURCE_BUDGET_EXCEEDED","OTHER_VERIFIED_TERMINAL"})

NON_TERMINAL_STATUSES = frozenset({"PENDING", "RUNNING", "RETRY_WAIT", "LEASED", "PAUSED_RESOURCE_GUARD"})

@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    backoff_seconds: tuple[float, ...] = (0.1, 0.5, 2.0)
    def can_retry(self, failure: FailureClass, attempt: int) -> bool:
        return failure in TRANSIENT_FAILURES and attempt < self.max_attempts

def run_id() -> str: return uuid.uuid4().hex

def write_json_atomic(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"); os.replace(temporary, path)

def begin_transaction(root: Path, repo_uid: str, current_run: str | None = None) -> Path:
    rid = current_run or run_id(); path = root / "staging" / repo_uid / rid
    path.mkdir(parents=True, exist_ok=False); return path

def promote_transaction(staging: Path, completed_root: Path, *, quality_gate_passed: bool, artifact_complete: bool) -> Path:
    if not (quality_gate_passed and artifact_complete): raise ValueError("G7 promotion requires all gates")
    destination = completed_root / staging.parent.name
    if destination.exists(): raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True); os.rename(staging, destination); return destination

