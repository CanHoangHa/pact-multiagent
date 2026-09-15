"""Bounded RAM and disk checks for the repository-scoped provenance pass."""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

from .supervisor import SupervisorConfig


class GuardAction(str, Enum):
    ALLOW = "ALLOW"
    STOP_SCHEDULING = "STOP_SCHEDULING"
    PAUSE_ACTIVE = "PAUSE_ACTIVE"


@dataclass(frozen=True)
class ResourceSnapshot:
    rss_bytes: int
    disk_free_bytes: int


@dataclass(frozen=True)
class GuardResult:
    action: GuardAction
    reason: str
    snapshot: ResourceSnapshot


class ResourceGuardError(RuntimeError):
    """Raised when a caller tries to schedule work beyond a hard limit."""


def process_rss_bytes() -> int:
    """Return current process RSS without adding a mandatory dependency."""
    try:
        import psutil  # type: ignore

        return int(psutil.Process(os.getpid()).memory_info().rss)
    except ImportError:
        pass

    try:
        import resource

        value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return value if sys.platform == "darwin" else value * 1024
    except (ImportError, AttributeError):
        return 0


def disk_free_bytes(path: Path) -> int:
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return int(shutil.disk_usage(probe).free)


class ResourceGuard:
    """Check resource limits before scheduling another repository.

    Readers are injectable so boundary behavior can be tested without relying
    on the host machine's live memory or filesystem state.
    """

    def __init__(
        self,
        config: SupervisorConfig,
        *,
        path: Path | None = None,
        rss_reader: Callable[[], int] = process_rss_bytes,
        disk_reader: Callable[[Path], int] | Callable[[], int] | None = None,
    ) -> None:
        self.config = config
        self.path = path or config.cache_policy.root
        self.rss_reader = rss_reader
        self.disk_reader = disk_reader or (lambda target: disk_free_bytes(target))

    def _read_disk(self) -> int:
        try:
            return int(self.disk_reader(self.path))  # type: ignore[misc]
        except TypeError:
            return int(self.disk_reader())  # type: ignore[call-arg]

    def snapshot(self) -> ResourceSnapshot:
        return ResourceSnapshot(int(self.rss_reader()), self._read_disk())

    def check(self) -> GuardResult:
        snapshot = self.snapshot()
        if snapshot.rss_bytes >= self.config.ram_hard_limit_bytes:
            return GuardResult(GuardAction.PAUSE_ACTIVE, "RAM_HARD_LIMIT", snapshot)
        if snapshot.disk_free_bytes <= self.config.disk_safety_floor_bytes:
            return GuardResult(GuardAction.STOP_SCHEDULING, "DISK_SAFETY_FLOOR", snapshot)
        if snapshot.rss_bytes >= self.config.ram_soft_limit_bytes:
            return GuardResult(GuardAction.STOP_SCHEDULING, "RAM_SOFT_LIMIT", snapshot)
        return GuardResult(GuardAction.ALLOW, "WITHIN_BUDGET", snapshot)

    def assert_can_schedule(self) -> GuardResult:
        result = self.check()
        if result.action is not GuardAction.ALLOW:
            raise ResourceGuardError(result.reason)
        return result
