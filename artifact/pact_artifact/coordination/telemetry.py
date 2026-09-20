"""Diagnostic resource telemetry, deliberately separate from scientific events."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Mapping

try:
    import resource as _resource
except ModuleNotFoundError:  # Windows has no POSIX resource module.
    _resource = None

from .resource_contract import TELEMETRY_CONTRACT_VERSION


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _unavailable(reason: str) -> dict[str, Any]:
    return {"value": None, "unavailable_reason": reason}


def _proc_status(pid: int) -> dict[str, int]:
    raw = _read_text(Path("/proc") / str(pid) / "status")
    if raw is None:
        return {}
    values: dict[str, int] = {}
    for line in raw.splitlines():
        key, separator, value = line.partition(":")
        if not separator:
            continue
        token = value.strip().split(maxsplit=1)[0] if value.strip() else ""
        if token.isdigit():
            values[key] = int(token) * 1024  # Linux status memory values are kB.
    return values


def _descendant_pids(root_pid: int) -> tuple[int, ...]:
    proc = Path("/proc")
    if not proc.is_dir():
        return ()
    parent_map: dict[int, list[int]] = {}
    for candidate in proc.iterdir():
        if not candidate.name.isdigit():
            continue
        status = _read_text(candidate / "status")
        if status is None:
            continue
        ppid = None
        for line in status.splitlines():
            if line.startswith("PPid:"):
                token = line.split()[1]
                if token.isdigit():
                    ppid = int(token)
                break
        if ppid is not None:
            parent_map.setdefault(ppid, []).append(int(candidate.name))
    found: list[int] = []
    queue = list(parent_map.get(root_pid, ()))
    while queue:
        pid = queue.pop(0)
        found.append(pid)
        queue.extend(parent_map.get(pid, ()))
    return tuple(sorted(found))


def _proc_tree_cpu_seconds(pids: tuple[int, ...]) -> tuple[float | None, float | None]:
    user_ticks = 0
    system_ticks = 0
    seen = False
    for pid in pids:
        raw = _read_text(Path("/proc") / str(pid) / "stat")
        if raw is None or ")" not in raw:
            continue
        fields = raw.rsplit(")", 1)[1].split()
        if len(fields) <= 12:
            continue
        try:
            user_ticks += int(fields[11])
            system_ticks += int(fields[12])
            seen = True
        except ValueError:
            continue
    if not seen:
        return None, None
    hz = float(os.sysconf("SC_CLK_TCK"))
    return user_ticks / hz, system_ticks / hz


def _proc_tree_major_page_faults(pids: tuple[int, ...]) -> int | None:
    """Read major faults from the commanded process tree's ``/proc`` stats."""

    total = 0
    seen = False
    for pid in pids:
        raw = _read_text(Path("/proc") / str(pid) / "stat")
        if raw is None or ")" not in raw:
            continue
        fields = raw.rsplit(")", 1)[1].split()
        if len(fields) <= 11:
            continue
        try:
            total += int(fields[9])
            seen = True
        except ValueError:
            continue
    return total if seen else None


def _cgroup_value(*names: str) -> int | None:
    for base in (Path("/sys/fs/cgroup"), Path("/sys/fs/cgroup/memory")):
        for name in names:
            raw = _read_text(base / name)
            if raw is not None:
                token = raw.strip()
                if token.isdigit():
                    return int(token)
    return None


def _cgroup_counter(filename: str, key: str) -> int | None:
    for base in (Path("/sys/fs/cgroup"), Path("/sys/fs/cgroup/memory")):
        raw = _read_text(base / filename)
        if raw is None:
            continue
        for line in raw.splitlines():
            name, _, value = line.partition(" ")
            if name == key and value.strip().isdigit():
                return int(value.strip())
    return None


def _cgroup_swap_bytes() -> int | None:
    current = _cgroup_value("memory.swap.current")
    if current is not None:
        return current

    # cgroup v1's memsw gauge is memory + swap, not swap alone.  memory.stat
    # exposes the actual hierarchical swap total without racing two gauges.
    for key in ("total_swap", "swap"):
        if (value := _cgroup_counter("memory.stat", key)) is not None:
            return value

    memsw = _cgroup_value("memory.memsw.usage_in_bytes")
    memory = _cgroup_value("memory.usage_in_bytes")
    if memsw is None or memory is None:
        return None
    return max(memsw - memory, 0)


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    """Boundary snapshot for cumulative process/cgroup accounting.

    Counters are intentionally not observations.  ``diff_resource_snapshots``
    turns them into a cell interval after the child has been reaped.  Gauges
    such as cgroup memory peak remain container-lifetime values and are never
    subtracted or used as per-cell failure evidence.
    """

    child_user_seconds: float | None = None
    child_system_seconds: float | None = None
    child_major_page_faults: int | None = None
    oom_events: int | None = None
    oom_kill_events: int | None = None
    resource_limit_events: int | None = None
    pid_limit_events: int | None = None
    cpu_throttled_periods: int | None = None
    cpu_throttled_seconds: float | None = None
    container_memory_peak_bytes: int | None = None
    swap_bytes: int | None = None


def capture_resource_snapshot() -> ResourceSnapshot:
    """Capture cumulative boundaries without treating them as cell results."""

    children = (
        None
        if _resource is None
        else _resource.getrusage(_resource.RUSAGE_CHILDREN)
    )
    return ResourceSnapshot(
        child_user_seconds=None if children is None else children.ru_utime,
        child_system_seconds=None if children is None else children.ru_stime,
        child_major_page_faults=None if children is None else children.ru_majflt,
        oom_events=_cgroup_counter("memory.events", "oom"),
        oom_kill_events=_cgroup_counter("memory.events", "oom_kill"),
        resource_limit_events=_cgroup_counter("memory.events", "max"),
        pid_limit_events=_cgroup_counter("pids.events", "max"),
        cpu_throttled_periods=_cgroup_counter("cpu.stat", "nr_throttled"),
        cpu_throttled_seconds=(
            None
            if (value := _cgroup_counter("cpu.stat", "throttled_usec")) is None
            else value / 1_000_000
        ),
        container_memory_peak_bytes=_cgroup_value(
            "memory.peak", "memory.max_usage_in_bytes"
        ),
        swap_bytes=_cgroup_swap_bytes(),
    )


def _counter_delta(
    before: int | float | None,
    after: int | float | None,
    field: str,
    reasons: dict[str, str],
) -> int | float | None:
    if before is None or after is None:
        reasons[field] = "cell boundary counter unavailable"
        return None
    if after < before:
        reasons[field] = "cell boundary counter moved backwards"
        return None
    return after - before


def apply_resource_snapshot_deltas(
    telemetry: "TelemetrySample",
    before: ResourceSnapshot,
    after: ResourceSnapshot,
) -> "TelemetrySample":
    """Bind cumulative accounting to one sequential cell interval."""

    from dataclasses import replace

    reasons = dict(telemetry.unavailable_reasons)
    child_user = _counter_delta(
        before.child_user_seconds,
        after.child_user_seconds,
        "process_cpu_user_seconds",
        reasons,
    )
    child_system = _counter_delta(
        before.child_system_seconds,
        after.child_system_seconds,
        "process_cpu_system_seconds",
        reasons,
    )
    major_faults = _counter_delta(
        before.child_major_page_faults,
        after.child_major_page_faults,
        "major_page_faults",
        reasons,
    )
    memory_peak = after.container_memory_peak_bytes
    if memory_peak is not None:
        # memory.peak is a cgroup-lifetime gauge.  It cannot be attributed to
        # this cell without a privileged reset, so process RSS remains the
        # authoritative cell-local memory evidence.
        memory_peak = None
        reasons["container_memory_peak_bytes"] = (
            "container-lifetime peak is not cell-attributable; use process RSS"
        )
    if after.swap_bytes is None:
        reasons.setdefault("swap_bytes", "cgroup swap gauge unavailable")
    return replace(
        telemetry,
        process_cpu_user_seconds=(
            child_user if child_user is not None else telemetry.process_cpu_user_seconds
        ),
        process_cpu_system_seconds=(
            child_system
            if child_system is not None
            else telemetry.process_cpu_system_seconds
        ),
        major_page_faults=(
            major_faults if major_faults is not None else telemetry.major_page_faults
        ),
        container_memory_peak_bytes=memory_peak,
        swap_bytes=after.swap_bytes,
        oom_events=_counter_delta(
            before.oom_events, after.oom_events, "oom_events", reasons
        ),
        oom_kill_events=_counter_delta(
            before.oom_kill_events,
            after.oom_kill_events,
            "oom_kill_events",
            reasons,
        ),
        resource_limit_events=_counter_delta(
            before.resource_limit_events,
            after.resource_limit_events,
            "resource_limit_events",
            reasons,
        ),
        pid_limit_events=_counter_delta(
            before.pid_limit_events,
            after.pid_limit_events,
            "pid_limit_events",
            reasons,
        ),
        cpu_throttled_periods=_counter_delta(
            before.cpu_throttled_periods,
            after.cpu_throttled_periods,
            "cpu_throttled_periods",
            reasons,
        ),
        cpu_throttled_seconds=_counter_delta(
            before.cpu_throttled_seconds,
            after.cpu_throttled_seconds,
            "cpu_throttled_seconds",
            reasons,
        ),
        unavailable_reasons=reasons,
        host_container_metadata={
            **dict(telemetry.host_container_metadata),
            "attribution_scope": "one_sequential_cell",
        },
    )


@dataclass(frozen=True, slots=True)
class TelemetrySample:
    """One diagnostic sample; unavailable quantities remain null with a reason."""

    monotonic_wall_time: float | None = None
    process_cpu_user_seconds: float | None = None
    process_cpu_system_seconds: float | None = None
    effective_worker_count: int | None = None
    container_memory_peak_bytes: int | None = None
    parent_rss_bytes: int | None = None
    descendant_rss_bytes: int | None = None
    swap_bytes: int | None = None
    major_page_faults: int | None = None
    oom_events: int | None = None
    oom_kill_events: int | None = None
    resource_limit_events: int | None = None
    pid_limit_events: int | None = None
    cpu_throttled_periods: int | None = None
    cpu_throttled_seconds: float | None = None
    process_task_peak: int | None = None
    model_build_seconds: float | None = None
    solver_seconds: float | None = None
    process_seconds: float | None = None
    resource_profile_identity: str | None = None
    host_container_metadata: Mapping[str, Any] = field(default_factory=dict)
    unavailable_reasons: Mapping[str, str] = field(default_factory=dict)
    telemetry_contract_version: str = TELEMETRY_CONTRACT_VERSION

    @property
    def identity(self) -> str:
        return hashlib.sha256(
            json.dumps(
                self.to_payload(), sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "telemetry_contract_version": self.telemetry_contract_version,
            "monotonic_wall_time": self.monotonic_wall_time,
            "process_cpu_user_seconds": self.process_cpu_user_seconds,
            "process_cpu_system_seconds": self.process_cpu_system_seconds,
            "effective_worker_count": self.effective_worker_count,
            "container_memory_peak_bytes": self.container_memory_peak_bytes,
            "parent_rss_bytes": self.parent_rss_bytes,
            "descendant_rss_bytes": self.descendant_rss_bytes,
            "swap_bytes": self.swap_bytes,
            "major_page_faults": self.major_page_faults,
            "oom_events": self.oom_events,
            "oom_kill_events": self.oom_kill_events,
            "resource_limit_events": self.resource_limit_events,
            "pid_limit_events": self.pid_limit_events,
            "cpu_throttled_periods": self.cpu_throttled_periods,
            "cpu_throttled_seconds": self.cpu_throttled_seconds,
            "process_task_peak": self.process_task_peak,
            "model_build_seconds": self.model_build_seconds,
            "solver_seconds": self.solver_seconds,
            "process_seconds": self.process_seconds,
            "resource_profile_identity": self.resource_profile_identity,
            "host_container_metadata": dict(self.host_container_metadata),
        }
        scalar_fields = tuple(
            field_name
            for field_name, value in payload.items()
            if field_name != "telemetry_contract_version"
            and field_name != "host_container_metadata"
            and not field_name.endswith("_unavailable_reason")
            and value is None
        )
        for field_name in scalar_fields:
            reason = self.unavailable_reasons.get(
                field_name, "quantity was not available from the runtime source"
            )
            payload[f"{field_name}_unavailable_reason"] = reason
        return payload


def collect_telemetry(
    *,
    root_pid: int | None = None,
    effective_worker_count: int | None = None,
    resource_profile_identity: str | None = None,
) -> TelemetrySample:
    """Collect inexpensive best-effort diagnostics from the current container."""

    pid = root_pid or os.getpid()
    status = _proc_status(pid)
    descendants = _descendant_pids(pid)
    tree_pids = (pid, *descendants)
    tree_user, tree_system = _proc_tree_cpu_seconds(tree_pids)
    tree_major_faults = _proc_tree_major_page_faults(tree_pids)
    descendant_rss = sum(_proc_status(child).get("VmRSS", 0) for child in descendants)
    reasons: dict[str, str] = {}
    parent_rss = status.get("VmRSS")
    if parent_rss is None:
        reasons["parent_rss_bytes"] = "/proc/<pid>/status unavailable"
    if effective_worker_count is None:
        reasons["effective_worker_count"] = "worker count not supplied by caller"
    if not descendants:
        reasons["descendant_rss_bytes"] = "no descendant process sample available"
    if not Path("/sys/fs/cgroup").is_dir():
        for name in (
            "container_memory_peak_bytes",
            "swap_bytes",
            "oom_events",
            "oom_kill_events",
            "resource_limit_events",
            "pid_limit_events",
        ):
            reasons[name] = "cgroup filesystem unavailable"
    memory_peak = _cgroup_value("memory.peak", "memory.max_usage_in_bytes")
    swap = _cgroup_swap_bytes()
    oom = _cgroup_counter("memory.events", "oom")
    oom_kill = _cgroup_counter("memory.events", "oom_kill")
    resource_limit = _cgroup_counter("memory.events", "max")
    pid_limit = _cgroup_counter("pids.events", "max")
    throttled_periods = _cgroup_counter("cpu.stat", "nr_throttled")
    throttled_usec = _cgroup_counter("cpu.stat", "throttled_usec")
    if memory_peak is None:
        reasons.setdefault("container_memory_peak_bytes", "cgroup memory peak unavailable")
    if swap is None:
        reasons.setdefault("swap_bytes", "cgroup swap counter unavailable")
    if oom is None:
        reasons.setdefault("oom_events", "cgroup OOM counter unavailable")
    if oom_kill is None:
        reasons.setdefault("oom_kill_events", "cgroup OOM-kill counter unavailable")
    if resource_limit is None:
        reasons.setdefault(
            "resource_limit_events", "cgroup resource-limit counter unavailable"
        )
    if pid_limit is None:
        reasons.setdefault("pid_limit_events", "cgroup PID-limit counter unavailable")
    if throttled_periods is None:
        reasons.setdefault("cpu_throttled_periods", "cgroup CPU throttling counter unavailable")
    if throttled_usec is None:
        reasons.setdefault("cpu_throttled_seconds", "cgroup CPU throttling counter unavailable")
    return TelemetrySample(
        monotonic_wall_time=time.monotonic(),
        process_cpu_user_seconds=tree_user,
        process_cpu_system_seconds=tree_system,
        effective_worker_count=effective_worker_count,
        container_memory_peak_bytes=memory_peak,
        parent_rss_bytes=parent_rss,
        descendant_rss_bytes=descendant_rss if descendants else None,
        swap_bytes=swap,
        major_page_faults=tree_major_faults,
        oom_events=oom,
        oom_kill_events=oom_kill,
        resource_limit_events=resource_limit,
        pid_limit_events=pid_limit,
        cpu_throttled_periods=throttled_periods,
        cpu_throttled_seconds=(None if throttled_usec is None else throttled_usec / 1_000_000),
        process_task_peak=len(descendants) + 1,
        resource_profile_identity=resource_profile_identity,
        host_container_metadata={
            "pid": pid,
            "platform": os.name,
            "cpu_count": os.cpu_count(),
        },
        unavailable_reasons=reasons,
    )


def aggregate_telemetry(samples: list[TelemetrySample]) -> TelemetrySample:
    """Collapse process-tree samples into one diagnostic, null-safe observation."""

    if not samples:
        raise ValueError("at least one telemetry sample is required")

    def last_non_null(field_name: str):
        for sample in reversed(samples):
            value = getattr(sample, field_name)
            if value is not None:
                return value
        return None

    def maximum(field_name: str):
        values = [getattr(sample, field_name) for sample in samples]
        values = [value for value in values if value is not None]
        return max(values) if values else None

    unavailable: dict[str, str] = {}
    for sample in samples:
        unavailable.update(sample.unavailable_reasons)
    for field_name in (
        "monotonic_wall_time",
        "process_cpu_user_seconds",
        "process_cpu_system_seconds",
        "effective_worker_count",
        "container_memory_peak_bytes",
        "parent_rss_bytes",
        "descendant_rss_bytes",
        "swap_bytes",
        "major_page_faults",
        "oom_events",
        "oom_kill_events",
        "resource_limit_events",
        "pid_limit_events",
        "cpu_throttled_periods",
        "cpu_throttled_seconds",
        "process_task_peak",
        "resource_profile_identity",
    ):
        if last_non_null(field_name) is None:
            unavailable.setdefault(field_name, "no usable sample was observed")

    first = samples[0]
    last = samples[-1]
    return TelemetrySample(
        monotonic_wall_time=last_non_null("monotonic_wall_time"),
        process_cpu_user_seconds=last_non_null("process_cpu_user_seconds"),
        process_cpu_system_seconds=last_non_null("process_cpu_system_seconds"),
        effective_worker_count=last_non_null("effective_worker_count"),
        container_memory_peak_bytes=maximum("container_memory_peak_bytes"),
        parent_rss_bytes=maximum("parent_rss_bytes"),
        descendant_rss_bytes=maximum("descendant_rss_bytes"),
        swap_bytes=maximum("swap_bytes"),
        major_page_faults=last_non_null("major_page_faults"),
        oom_events=last_non_null("oom_events"),
        oom_kill_events=last_non_null("oom_kill_events"),
        resource_limit_events=last_non_null("resource_limit_events"),
        pid_limit_events=last_non_null("pid_limit_events"),
        cpu_throttled_periods=last_non_null("cpu_throttled_periods"),
        cpu_throttled_seconds=last_non_null("cpu_throttled_seconds"),
        process_task_peak=maximum("process_task_peak"),
        model_build_seconds=last_non_null("model_build_seconds"),
        solver_seconds=last_non_null("solver_seconds"),
        process_seconds=last_non_null("process_seconds"),
        resource_profile_identity=last_non_null("resource_profile_identity"),
        host_container_metadata={**dict(first.host_container_metadata), **dict(last.host_container_metadata)},
        unavailable_reasons=unavailable,
        telemetry_contract_version=last.telemetry_contract_version,
    )


__all__ = [
    "ResourceSnapshot",
    "TelemetrySample",
    "aggregate_telemetry",
    "apply_resource_snapshot_deltas",
    "capture_resource_snapshot",
    "collect_telemetry",
]
