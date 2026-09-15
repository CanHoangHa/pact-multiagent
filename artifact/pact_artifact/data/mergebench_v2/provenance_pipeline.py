"""Source-locked accounting and plan generation for Merge-Bench provenance.

This module deliberately does not perform Git hydration or replay. It owns the
control-plane invariants that make those operations resumable and auditable.
"""
from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

from . import PIPELINE_VERSION, SCHEMA_VERSION, SOURCE_CASE_COUNT


TERMINAL_CASE_STATUSES = frozenset(
    {
        "COMPLETE",
        "UNRESOLVED_PROVENANCE",
        "PROVENANCE_AMBIGUOUS",
        "MISSING_GIT_OBJECT",
        "REPLAY_MISMATCH",
        "AST_UNSUPPORTED",
        "STATIC_ANALYSIS_FAILED",
        "BUILD_UNAVAILABLE",
        "TEST_FAILED",
        "COVERAGE_FAILED",
        "TERMINAL_REPOSITORY",
        "RESOURCE_BUDGET_EXCEEDED",
        "OTHER_VERIFIED_TERMINAL",
    }
)

_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9_.-]+$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class SourceLedger:
    """One mutable terminal status per authoritative source case."""

    source_rows: dict[str, dict]
    expected_count: int = SOURCE_CASE_COUNT
    run_id: str = ""
    statuses: dict[str, dict] | None = None

    def __post_init__(self) -> None:
        self.statuses = {} if self.statuses is None else dict(self.statuses)

    @classmethod
    def from_rows(
        cls,
        rows: Iterable[Mapping],
        *,
        expected_count: int = SOURCE_CASE_COUNT,
        run_id: str = "",
    ) -> "SourceLedger":
        source_rows: dict[str, dict] = {}
        count = 0
        for raw in rows:
            row = dict(raw)
            case_id = row.get("case_id")
            if not case_id:
                raise ValueError("source ledger row is missing case_id")
            if case_id in source_rows:
                raise ValueError(f"source ledger duplicate case_id: {case_id}")
            source_rows[case_id] = row
            count += 1
        if count != expected_count:
            raise ValueError(f"source ledger row count {count} != {expected_count}")
        return cls(source_rows, expected_count, run_id)

    @classmethod
    def from_parquet(
        cls,
        path: Path,
        *,
        expected_count: int = SOURCE_CASE_COUNT,
        batch_size: int = 1024,
        run_id: str = "",
    ) -> "SourceLedger":
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise RuntimeError("pyarrow is required to load the source Parquet ledger") from exc

        rows = []
        for batch in pq.ParquetFile(path).iter_batches(batch_size=batch_size):
            rows.extend(batch.to_pylist())
        return cls.from_rows(rows, expected_count=expected_count, run_id=run_id)

    def record(
        self,
        case_id: str,
        status: str,
        *,
        repository_uid: str | None = None,
        failure_class: str | None = None,
        stage: str = "provenance",
        attempt: int = 1,
        updated_at: str | None = None,
    ) -> None:
        if case_id not in self.source_rows:
            raise ValueError(f"case_id is not in authoritative source: {case_id}")
        if case_id in self.statuses:
            raise ValueError(f"case_id already has a terminal status: {case_id}")
        if status not in TERMINAL_CASE_STATUSES:
            raise ValueError(f"status is not an explicit terminal status: {status}")
        if attempt < 1:
            raise ValueError("attempt must be positive")
        self.statuses[case_id] = {
            "case_id": case_id,
            "repository_uid": repository_uid,
            "language": self.source_rows[case_id].get("language"),
            "split": self.source_rows[case_id].get("split"),
            "status": status,
            "failure_class": failure_class,
            "stage": stage,
            "attempt": attempt,
            "terminal": True,
            "updated_at": updated_at or _now(),
            "run_id": self.run_id,
            "schema_version": SCHEMA_VERSION,
            "pipeline_version": PIPELINE_VERSION,
        }

    def assert_complete(self) -> dict:
        missing = set(self.source_rows) - set(self.statuses)
        if missing:
            sample = sorted(missing)[:5]
            raise ValueError(f"source accounting incomplete: {len(missing)} cases missing; sample={sample}")
        extra = set(self.statuses) - set(self.source_rows)
        if extra:
            raise ValueError(f"source accounting contains extra cases: {sorted(extra)[:5]}")
        non_terminal = [row for row in self.statuses.values() if not row.get("terminal")]
        if non_terminal:
            raise ValueError("source accounting contains non-terminal status rows")
        counts = dict(sorted(Counter(row["status"] for row in self.statuses.values()).items()))
        return {
            "source_cases": self.expected_count,
            "accounted_cases": len(self.statuses),
            "status_counts": counts,
            "accounting_passed": len(self.statuses) == self.expected_count,
        }

    def status_rows(self) -> list[dict]:
        self.assert_complete()
        return [self.statuses[case_id] for case_id in sorted(self.statuses)]

    def write_status_parquet(self, path: Path) -> None:
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
            from .schemas import CASE_STATUS
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise RuntimeError("pyarrow is required to write the case status ledger") from exc

        rows = self.status_rows()
        path.parent.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pylist(rows, schema=CASE_STATUS)
        temporary = path.with_name(path.name + ".tmp")
        pq.write_table(table, temporary, compression="zstd")
        os.replace(temporary, path)


class CheckpointStore:
    """Atomic JSON checkpoints keyed by run and partition."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, run_id: str, partition_id: str) -> Path:
        if not _SAFE_COMPONENT.fullmatch(run_id) or not _SAFE_COMPONENT.fullmatch(partition_id):
            raise ValueError("checkpoint identifiers must be path-safe")
        return self.root / run_id / f"{partition_id}.json"

    def save(self, checkpoint: Mapping) -> Path:
        run_id = str(checkpoint.get("run_id", ""))
        partition_id = str(checkpoint.get("partition_id", ""))
        path = self._path(run_id, partition_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(dict(checkpoint), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
        return path

    def load(self, run_id: str, partition_id: str) -> dict:
        return json.loads(self._path(run_id, partition_id).read_text(encoding="utf-8"))


def build_provenance_plan(*, run_id: str, partition_specs: Iterable, repository_counts: Mapping[str, int], config) -> dict:
    """Create a deterministic plan description; it never invokes a handler."""
    specs = list(partition_specs)
    partition_ids = [spec.partition_id for spec in specs]
    if len(partition_ids) != len(set(partition_ids)):
        raise ValueError("duplicate partition in provenance plan")
    official_case_count = sum(int(spec.official_case_count) for spec in specs)
    if official_case_count != SOURCE_CASE_COUNT:
        raise ValueError(f"official partition count {official_case_count} != {SOURCE_CASE_COUNT}")
    missing_counts = set(partition_ids) - set(repository_counts)
    if missing_counts:
        raise ValueError(f"repository count missing for partitions: {sorted(missing_counts)}")
    partitions = [
        {
            "partition_id": spec.partition_id,
            "language": spec.language,
            "official_case_count": int(spec.official_case_count),
            "repository_count": int(repository_counts[spec.partition_id]),
            "state": "PENDING",
            "execution": "REPOSITORY_STREAM",
        }
        for spec in specs
    ]
    return {
        "schema": "pact.mergebench-v2-provenance-plan/1",
        "run_id": run_id,
        "pipeline_version": PIPELINE_VERSION,
        "schema_version": SCHEMA_VERSION,
        "source_cases": SOURCE_CASE_COUNT,
        "official_case_count": official_case_count,
        "partition_count": len(partitions),
        "partitions": partitions,
        "execution": "PLAN_ONLY",
        "production_run_started": False,
        "accounting_invariant": "12331 = COMPLETE + every explicit terminal status",
        "resource_profile": config.as_dict(),
    }


def load_repository_candidates(path: Path) -> list[str]:
    """Load and validate one Builder repository-selection CSV.

    A missing/placeholder download is an input error, never an empty
    candidate set. Repeated rows are collapsed only within this CSV; the
    caller retains partition-level counts separately.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        if "repository" not in fields:
            raise ValueError(f"invalid Builder input {path}: repository column is missing")
        repositories = {
            str(row.get("repository") or "").strip()
            for row in reader
            if str(row.get("repository") or "").strip()
        }
    if not repositories:
        raise ValueError(f"invalid Builder input {path}: no repository rows")
    return sorted(repositories)


def write_plan(path: Path, plan: Mapping) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(dict(plan), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return path
