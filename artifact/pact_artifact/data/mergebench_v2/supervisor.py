from __future__ import annotations

import threading, time, uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from .git_cache import CachePolicy
from .worker import RetryPolicy


_SLOT_ORDER = {
    "active_repositories": 0,
    "git_network": 1,
    "heavy_filesystem": 2,
    "cpu_analysis": 3,
    "build_test": 4,
}
_slot_state = threading.local()


class _MeasuredSemaphore:
    def __init__(self, name: str, capacity: int):
        self.name = name
        self._semaphore = threading.Semaphore(capacity)
        self._lock = threading.Lock()
        self._wait_seconds = 0.0
        self._hold_seconds = 0.0
        self._acquisition_count = 0
        self._holds: dict[int, list[float]] = {}

    def acquire(self, blocking: bool = True, timeout: float | None = None) -> bool:
        stack = getattr(_slot_state, "stack", [])
        if stack and _SLOT_ORDER[self.name] < _SLOT_ORDER[stack[-1]]:
            raise RuntimeError(f"resource slot acquisition order violation: {stack[-1]} -> {self.name}")
        started = time.monotonic()
        if timeout is None:
            acquired = self._semaphore.acquire(blocking)
        else:
            acquired = self._semaphore.acquire(blocking, timeout)
        if not acquired:
            return False
        waited = time.monotonic() - started
        thread_id = threading.get_ident()
        with self._lock:
            self._wait_seconds += waited
            self._acquisition_count += 1
            self._holds.setdefault(thread_id, []).append(time.monotonic())
        stack = list(stack)
        stack.append(self.name)
        _slot_state.stack = stack
        return True

    def release(self) -> None:
        thread_id = threading.get_ident()
        with self._lock:
            starts = self._holds.get(thread_id)
            if not starts:
                raise RuntimeError(f"resource slot release without acquisition: {self.name}")
            started = starts.pop()
            if not starts:
                del self._holds[thread_id]
            self._hold_seconds += time.monotonic() - started
        stack = list(getattr(_slot_state, "stack", []))
        if not stack or stack[-1] != self.name:
            raise RuntimeError(f"resource slot release order violation: {self.name}")
        stack.pop()
        _slot_state.stack = stack
        self._semaphore.release()

    def held(self):
        return _SlotContext(self)

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError(f"resource slot acquisition failed: {self.name}")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.release()
        return False

    def snapshot(self) -> dict[str, float | int]:
        with self._lock:
            return {
                "wait_seconds": self._wait_seconds,
                "hold_seconds": self._hold_seconds,
                "acquisition_count": self._acquisition_count,
            }


class _SlotContext:
    def __init__(self, slot: _MeasuredSemaphore):
        self.slot = slot

    def __enter__(self):
        return self.slot.__enter__()

    def __exit__(self, exc_type, exc_value, traceback):
        return self.slot.__exit__(exc_type, exc_value, traceback)

@dataclass(frozen=True)
class SupervisorConfig:
    max_logical_workers: int = 8
    max_active_repositories: int = 4
    max_git_network_slots: int = 4
    max_cpu_analysis_slots: int = 4
    max_heavy_filesystem_slots: int = 2
    max_build_test_slots: int = 1
    cache_policy: CachePolicy = CachePolicy()
    retry_policy: RetryPolicy = RetryPolicy()
    ram_soft_limit_bytes: int = 12 * 1024**3
    ram_hard_limit_bytes: int = 14 * 1024**3
    duckdb_memory_limit_bytes: int = 1 * 1024**3
    disk_safety_floor_bytes: int = 25 * 1024**3
    telemetry_batch_repositories: int = 24

    def __post_init__(self) -> None:
        bounded = {
            "max_logical_workers": self.max_logical_workers,
            "max_active_repositories": self.max_active_repositories,
            "max_git_network_slots": self.max_git_network_slots,
            "max_cpu_analysis_slots": self.max_cpu_analysis_slots,
            "max_heavy_filesystem_slots": self.max_heavy_filesystem_slots,
            "max_build_test_slots": self.max_build_test_slots,
            "telemetry_batch_repositories": self.telemetry_batch_repositories,
        }
        if any(value < 0 for value in bounded.values()):
            raise ValueError("resource limits must be non-negative")
        if self.max_logical_workers == 0 or self.max_active_repositories == 0:
            raise ValueError("logical workers and active repositories must be positive")
        if self.ram_soft_limit_bytes <= 0 or self.ram_hard_limit_bytes <= self.ram_soft_limit_bytes:
            raise ValueError("RAM hard limit must be greater than the positive soft limit")
        if self.disk_safety_floor_bytes <= 0 or self.duckdb_memory_limit_bytes <= 0:
            raise ValueError("memory and disk limits must be positive")
        if self.telemetry_batch_repositories == 0:
            raise ValueError("telemetry batch must be positive")

    @classmethod
    def provenance_pass(cls, cache_root: Path | str) -> "SupervisorConfig":
        """Return the approved bounded profile for a 16 GiB host."""
        return cls(
            max_logical_workers=4,
            max_active_repositories=2,
            max_git_network_slots=2,
            max_cpu_analysis_slots=2,
            max_heavy_filesystem_slots=1,
            max_build_test_slots=0,
            cache_policy=CachePolicy(
                root=Path(cache_root),
                ceiling_bytes=60 * 1024**3,
                safety_floor_bytes=25 * 1024**3,
            ),
            ram_soft_limit_bytes=12 * 1024**3,
            ram_hard_limit_bytes=14 * 1024**3,
            duckdb_memory_limit_bytes=1 * 1024**3,
            disk_safety_floor_bytes=25 * 1024**3,
            telemetry_batch_repositories=24,
        )

    def as_dict(self) -> dict:
        return {
            "max_logical_workers": self.max_logical_workers,
            "max_active_repositories": self.max_active_repositories,
            "max_git_network_slots": self.max_git_network_slots,
            "max_cpu_analysis_slots": self.max_cpu_analysis_slots,
            "max_heavy_filesystem_slots": self.max_heavy_filesystem_slots,
            "max_build_test_slots": self.max_build_test_slots,
            "ram_soft_limit_bytes": self.ram_soft_limit_bytes,
            "ram_hard_limit_bytes": self.ram_hard_limit_bytes,
            "duckdb_memory_limit_bytes": self.duckdb_memory_limit_bytes,
            "disk_safety_floor_bytes": self.disk_safety_floor_bytes,
            "telemetry_batch_repositories": self.telemetry_batch_repositories,
            "cache_policy": {
                "root": str(self.cache_policy.root),
                "ceiling_bytes": self.cache_policy.ceiling_bytes,
                "safety_floor_bytes": self.cache_policy.safety_floor_bytes,
            },
        }

class LeaseBook:
    def __init__(self): self._lock = threading.Lock(); self._leases = {}
    def acquire(self, key: str, owner: str) -> bool:
        start=time.monotonic()
        with self._lock:
            if key in self._leases: return False
            self._leases[key]=(owner,time.monotonic()-start); return True
    def release(self, key: str, owner: str) -> None:
        with self._lock:
            if self._leases.get(key, (None,))[0] != owner: raise ValueError("lease owner mismatch")
            del self._leases[key]
    def snapshot(self):
        with self._lock: return dict(self._leases)

class ResourceSlots:
    """Short-lived stage slots; callers must hold them only around that stage."""
    def __init__(self, config: SupervisorConfig):
        self.active_repositories = _MeasuredSemaphore("active_repositories", config.max_active_repositories)
        self.git_network = _MeasuredSemaphore("git_network", config.max_git_network_slots)
        self.cpu_analysis = _MeasuredSemaphore("cpu_analysis", config.max_cpu_analysis_slots)
        self.heavy_filesystem = _MeasuredSemaphore("heavy_filesystem", config.max_heavy_filesystem_slots)
        self.build_test = _MeasuredSemaphore("build_test", config.max_build_test_slots)
        self._by_name = {
            "active_repositories": self.active_repositories,
            "git_network": self.git_network,
            "cpu_analysis": self.cpu_analysis,
            "heavy_filesystem": self.heavy_filesystem,
            "build_test": self.build_test,
        }

    def held(self, name: str):
        try:
            return self._by_name[name].held()
        except KeyError as exc:
            raise ValueError(f"unknown resource slot: {name}") from exc

    def telemetry(self) -> dict[str, dict[str, float | int]]:
        return {name: slot.snapshot() for name, slot in self._by_name.items()}

def run_bounded(repository_uids: list[str], handler, config: SupervisorConfig = SupervisorConfig()) -> list:
    if len(repository_uids) > config.max_active_repositories * 1000: raise ValueError("bounded plan rejected")
    leases=LeaseBook(); owner=uuid.uuid4().hex; results=[]
    def one(repo_uid):
        if not leases.acquire(repo_uid, owner): return {"repository_uid":repo_uid,"status":"LEASE_SKIPPED"}
        try: return handler(repo_uid, config)
        finally: leases.release(repo_uid, owner)
    with ThreadPoolExecutor(max_workers=config.max_logical_workers) as pool:
        futures=[pool.submit(one, r) for r in repository_uids]
        for future in as_completed(futures): results.append(future.result())
    return results
