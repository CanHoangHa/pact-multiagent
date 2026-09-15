"""Partition-aware, bounded execution primitives for the full Merge-Bench source.

This module contains scheduling and accounting only. Repository work is supplied
by a handler so the engine remains independent of any language or Git strategy.
"""
from __future__ import annotations

import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Mapping, Protocol

from . import PIPELINE_VERSION, SCHEMA_VERSION, SOURCE_CASE_COUNT
from .git_cache import CachePolicy
from .provenance_pipeline import load_repository_candidates
from .resource_guard import GuardAction, ResourceGuard
from .runtime import repository_uid
from .supervisor import LeaseBook, ResourceSlots, SupervisorConfig


class ExecutionMode(str, Enum):
    DISCOVERY_ONLY = "DISCOVERY_ONLY"
    FULL_ONE_PASS = "FULL_ONE_PASS"


class PartitionState(str, Enum):
    PENDING = "PENDING"
    DISCOVERING = "DISCOVERING"
    PARTIAL = "PARTIAL"
    SOURCE_COMPLETE = "SOURCE_COMPLETE"
    FULL_COMPLETE = "FULL_COMPLETE"
    PAUSED = "PAUSED"
    FAILED = "FAILED"


class LanguageAdapter(Protocol):
    language: str
    source_extensions: tuple[str, ...]
    parser_config: Mapping[str, str]

    def ast_parser(self) -> str: ...
    def symbol_extractor(self) -> str: ...
    def import_extractor(self) -> str: ...
    def call_extractor(self) -> str: ...
    def test_discovery(self) -> str: ...
    def build_command(self) -> str: ...
    def coverage_command(self) -> str: ...


@dataclass(frozen=True)
class ToolingAdapter:
    language: str
    source_extensions: tuple[str, ...]
    parser_config: Mapping[str, str]
    ast_tool: str = "UNSUPPORTED"
    symbol_tool: str = "UNSUPPORTED"
    import_tool: str = "UNSUPPORTED"
    call_tool: str = "UNSUPPORTED"
    test_tool: str = "UNSUPPORTED"
    build_tool: str = "UNSUPPORTED"
    coverage_tool: str = "UNSUPPORTED"

    def _tool(self, value: str) -> str:
        return value or "UNSUPPORTED"
    def ast_parser(self) -> str: return self._tool(self.ast_tool)
    def symbol_extractor(self) -> str: return self._tool(self.symbol_tool)
    def import_extractor(self) -> str: return self._tool(self.import_tool)
    def call_extractor(self) -> str: return self._tool(self.call_tool)
    def test_discovery(self) -> str: return self._tool(self.test_tool)
    def build_command(self) -> str: return self._tool(self.build_tool)
    def coverage_command(self) -> str: return self._tool(self.coverage_tool)


@dataclass(frozen=True)
class PartitionSpec:
    partition_id: str
    language: str
    official_case_count: int
    source_filter: Mapping[str, str]
    builder_input: str
    builder_config: Mapping[str, str]
    file_extensions: tuple[str, ...]
    max_num_merges: int
    max_branches: int
    parser_config: Mapping[str, str]
    adapter: LanguageAdapter
    completion_target: str = "official_cases"

    def accepts(self, row: Mapping[str, str]) -> bool:
        return all(row.get(k) == v for k, v in self.source_filter.items())


@dataclass
class PartitionCheckpoint:
    partition_id: str
    state: PartitionState = PartitionState.PENDING
    next_repository_index: int = 0
    attempted_repositories: int = 0
    completed_repositories: int = 0
    official_target: int = 0
    exact_recovered: int = 0
    ambiguous: int = 0
    unresolved: int = 0
    complete: int = 0
    terminal_failure: int = 0
    pause_reason: str | None = None
    pause_rss_bytes: int = 0
    pause_disk_free_bytes: int = 0
    processed_repository_uids: set[str] = field(default_factory=set)
    completed_repository_indices: set[int] = field(default_factory=set)

    def update_cases(self, statuses: Iterable[str]) -> None:
        counts = {name: 0 for name in ("EXACT", "AMBIGUOUS", "UNRESOLVED", "COMPLETE", "TERMINAL_FAILURE")}
        for status in statuses:
            if status in counts: counts[status] += 1
        self.exact_recovered += counts["EXACT"]
        self.ambiguous += counts["AMBIGUOUS"]
        self.unresolved += counts["UNRESOLVED"]
        self.complete += counts["COMPLETE"]
        self.terminal_failure += counts["TERMINAL_FAILURE"]

    def source_complete(self) -> bool:
        accounted = self.exact_recovered + self.ambiguous + self.unresolved + self.complete + self.terminal_failure
        return accounted >= self.official_target


@dataclass(frozen=True)
class RepositoryJob:
    partition_id: str
    repository: str
    repository_uid: str
    index: int

    @staticmethod
    def make(partition_id: str, repository: str, index: int) -> "RepositoryJob":
        uid = repository_uid(repository.strip())
        return RepositoryJob(partition_id, repository.strip(), uid, index)


class SharedHydrationCache:
    """Coordinates reusable hydration without suppressing partition evidence."""
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ready: set[str] = set()
        self.hydration_calls = 0

    def hydrate_once(self, repository_uid: str, hydrate: Callable[[], object]) -> object:
        with self._lock:
            if repository_uid in self._ready:
                return {"reused": True, "repository_uid": repository_uid}
            self.hydration_calls += 1
        result = hydrate()
        with self._lock: self._ready.add(repository_uid)
        return result


class PartitionScheduler:
    """Generic bounded scheduler; partition order is deterministic, jobs are not."""
    def __init__(self, config: SupervisorConfig = SupervisorConfig(), mode: ExecutionMode = ExecutionMode.DISCOVERY_ONLY,
                 resource_guard: ResourceGuard | None = None):
        self.config, self.mode = config, mode
        self.slots = ResourceSlots(config)
        self.leases = LeaseBook()
        self.cache = SharedHydrationCache()
        self.resource_guard = resource_guard or ResourceGuard(config)

    def run_partition(self, spec: PartitionSpec, repositories: list[str], checkpoint: PartitionCheckpoint,
                      handler: Callable[[RepositoryJob, PartitionSpec, ExecutionMode, ResourceSlots, SharedHydrationCache], Mapping],
                      on_result: Callable[[Mapping, PartitionCheckpoint], None] | None = None) -> list[Mapping]:
        checkpoint.state = PartitionState.DISCOVERING
        jobs = []
        seen_uids = set(checkpoint.processed_repository_uids)
        for i, repository in enumerate(repositories[checkpoint.next_repository_index:], checkpoint.next_repository_index):
            job = RepositoryJob.make(spec.partition_id, repository, i)
            if i not in checkpoint.completed_repository_indices and job.repository_uid not in seen_uids:
                jobs.append(job); seen_uids.add(job.repository_uid)
        jobs = jobs[: max(0, self.config.max_active_repositories * 1000)]
        results: list[Mapping] = []
        finished_indices: set[int] = set(checkpoint.completed_repository_indices)
        def one(job: RepositoryJob):
            owner = f"{spec.partition_id}:{job.repository_uid}"
            if not self.leases.acquire(job.repository_uid, owner):
                return {"partition_id": spec.partition_id, "repository_uid": job.repository_uid, "status": "DUPLICATE_REJECTED"}
            try:
                with self.slots.active_repositories:
                    result = dict(handler(job, spec, self.mode, self.slots, self.cache))
                    result.setdefault("index", job.index)
                    result.setdefault("repository_uid", job.repository_uid)
                    return result
            finally:
                self.leases.release(job.repository_uid, owner)
        def can_schedule() -> bool:
            result = self.resource_guard.check()
            if result.action is GuardAction.ALLOW:
                return True
            checkpoint.state = PartitionState.PAUSED
            checkpoint.pause_reason = result.reason
            checkpoint.pause_rss_bytes = result.snapshot.rss_bytes
            checkpoint.pause_disk_free_bytes = result.snapshot.disk_free_bytes
            return False
        with ThreadPoolExecutor(max_workers=self.config.max_logical_workers) as pool:
            iterator = iter(jobs)
            active = {}
            for _ in range(min(self.config.max_logical_workers, self.config.max_active_repositories)):
                if not can_schedule(): break
                try:
                    job = next(iterator); active[pool.submit(one, job)] = job
                except StopIteration: break
            while active:
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    active.pop(future)
                    result = future.result(); results.append(result)
                    result_index = int(result.get("index", 0))
                    checkpoint.attempted_repositories += 1
                    completed = bool(result.get("artifact_valid")) or result.get("status") in {"DISCOVERY_COMPLETE", "FULL_COMPLETE"}
                    if completed:
                        finished_indices.add(result_index)
                        checkpoint.completed_repository_indices.add(result_index)
                        checkpoint.processed_repository_uids.add(result.get("repository_uid", ""))
                        checkpoint.completed_repositories += 1
                    checkpoint.update_cases(result.get("case_statuses", []))
                    if on_result is not None:
                        on_result(result, checkpoint)
                if not checkpoint.source_complete() and checkpoint.state is not PartitionState.PAUSED:
                    while len(active) < min(self.config.max_logical_workers, self.config.max_active_repositories):
                        if not can_schedule(): break
                        try:
                            job = next(iterator); active[pool.submit(one, job)] = job
                        except StopIteration: break
        while checkpoint.next_repository_index in finished_indices:
            checkpoint.next_repository_index += 1
        if checkpoint.source_complete():
            checkpoint.state = PartitionState.SOURCE_COMPLETE
        elif checkpoint.state is not PartitionState.PAUSED:
            checkpoint.state = PartitionState.PARTIAL
        if checkpoint.complete >= checkpoint.official_target and checkpoint.official_target > 0:
            checkpoint.state = PartitionState.FULL_COMPLETE
        return results


def _adapter(language: str, extensions: tuple[str, ...]) -> ToolingAdapter:
    return ToolingAdapter(language, extensions, {"language": language, "status": "explicit_adapter"})


_PARTITIONS = (
    ("c", "c", 630, {"language": "c", "split": "test"}, "builder_input_repos_reaper_C_0_1000.csv", (".c", ".h")),
    ("cpp", "cpp", 787, {"language": "cpp", "split": "test"}, "builder_input_repos_reaper_C++_0_1000.csv", (".cc", ".cpp", ".cxx", ".h", ".hpp")),
    ("csharp", "csharp", 889, {"language": "csharp", "split": "test"}, "builder_input_repos_reaper_C#_0_1000.csv", (".cs",)),
    ("go", "go", 676, {"language": "go", "split": "test"}, "builder_input_repos_github_Go_0_1000.csv", (".go",)),
    ("javascript", "javascript", 759, {"language": "javascript", "split": "test"}, "builder_input_repos_github_Javascript_0_1000.csv", (".js", ".jsx",)),
    ("typescript", "typescript", 799, {"language": "typescript", "split": "test"}, "builder_input_repos_github_Typescript_0_1000.csv", (".ts", ".tsx",)),
    ("java_train", "java", 3424, {"language": "java", "split": "train"}, "builder_input_repos_reaper_Java_0_1000.csv", (".java",)),
    ("java_test", "java", 1663, {"language": "java", "split": "test"}, "builder_input_repos_reaper_Java_0_1000.csv", (".java",)),
    ("php", "php", 574, {"language": "php", "split": "test"}, "builder_input_repos_reaper_PHP_0_1000.csv", (".php",)),
    ("python", "python", 761, {"language": "python", "split": "test"}, "builder_input_repos_reaper_Python_0_1000.csv", (".py",)),
    ("ruby", "ruby", 653, {"language": "ruby", "split": "test"}, "builder_input_repos_reaper_Ruby_0_1000.csv", (".rb",)),
    ("rust", "rust", 716, {"language": "rust", "split": "test"}, "builder_input_repos_github_Rust_0_1000.csv", (".rs",)),
)


def official_partitions(builder_root: Path | str = Path("mergebench_v2/01_candidate_provenance")) -> tuple[PartitionSpec, ...]:
    root = Path(builder_root)
    return tuple(PartitionSpec(pid, lang, count, filt, str(root / filename), {"max_num_merges": "50", "max_branches": "2"}, ext, 50, 2, {"language": lang}, _adapter(lang, ext)) for pid, lang, count, filt, filename, ext in _PARTITIONS)


def load_partition_repositories(spec: PartitionSpec) -> list[str]:
    return load_repository_candidates(Path(spec.builder_input))


def partition_targets() -> dict[str, int]:
    return {spec.partition_id: spec.official_case_count for spec in official_partitions()}


def total_official_target() -> int:
    return sum(partition_targets().values())


def checkpoint_row(checkpoint: PartitionCheckpoint) -> dict:
    return {"partition_id": checkpoint.partition_id, "state": checkpoint.state.value, "next_repository_index": checkpoint.next_repository_index,
            "attempted_repositories": checkpoint.attempted_repositories, "completed_repositories": checkpoint.completed_repositories,
            "official_target": checkpoint.official_target, "exact_recovered": checkpoint.exact_recovered, "ambiguous": checkpoint.ambiguous,
            "unresolved": checkpoint.unresolved, "complete": checkpoint.complete, "terminal_failure": checkpoint.terminal_failure,
            "pause_reason": checkpoint.pause_reason, "pause_rss_bytes": checkpoint.pause_rss_bytes,
            "pause_disk_free_bytes": checkpoint.pause_disk_free_bytes,
            "completed_repository_indices": sorted(checkpoint.completed_repository_indices),
            "updated_at": datetime.now(timezone.utc).isoformat(), "schema_version": SCHEMA_VERSION, "pipeline_version": PIPELINE_VERSION}


def write_manifests(root: Path | str, partition_rows: Iterable[Mapping], repository_rows: Iterable[Mapping], case_rows: Iterable[Mapping]) -> None:
    """Persist resumable generic manifests; callers may add evidence columns."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    for name, rows in (("partition_status", partition_rows), ("repository_status", repository_rows), ("case_status", case_rows)):
        materialized = [dict(row) for row in rows]
        if not materialized:
            materialized = [{"status": "EMPTY", "schema_version": SCHEMA_VERSION, "pipeline_version": PIPELINE_VERSION}]
        columns = sorted({key for row in materialized for key in row})
        table = pa.Table.from_pylist([{key: row.get(key) for key in columns} for row in materialized])
        pq.write_table(table, root / f"{name}.parquet", compression="zstd")
