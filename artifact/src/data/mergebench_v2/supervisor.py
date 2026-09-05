from __future__ import annotations

import threading, time, uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from .git_cache import CachePolicy
from .worker import RetryPolicy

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
        import threading
        self.active_repositories=threading.Semaphore(config.max_active_repositories)
        self.git_network=threading.Semaphore(config.max_git_network_slots)
        self.cpu_analysis=threading.Semaphore(config.max_cpu_analysis_slots)
        self.heavy_filesystem=threading.Semaphore(config.max_heavy_filesystem_slots)
        self.build_test=threading.Semaphore(config.max_build_test_slots)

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
