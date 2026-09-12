from __future__ import annotations

import math
import os
import time
from typing import Any


def derive_timings(enqueue_ts: float, start_ts: float, finish_ts: float) -> dict[str, float]:
    values = (float(enqueue_ts), float(start_ts), float(finish_ts))
    if not all(math.isfinite(value) for value in values):
        raise ValueError("timestamps must be finite")
    enqueue, start, finish = values
    if start < enqueue or finish < start:
        raise ValueError("timestamps must satisfy finish >= start >= enqueue")
    return {
        "queue_seconds": start - enqueue,
        "service_seconds": finish - start,
        "turnaround_seconds": finish - enqueue,
    }


def host_snapshot(prefix: str) -> dict[str, Any]:
    """Capture best-effort host state without making optional metrics a gate dependency."""
    result: dict[str, Any] = {f"{prefix}_telemetry_available": False}
    try:
        import psutil

        memory = psutil.virtual_memory()
        result.update({
            f"{prefix}_cpu_percent": psutil.cpu_percent(interval=None),
            f"{prefix}_memory_used_bytes": memory.used,
            f"{prefix}_memory_available_bytes": memory.available,
            f"{prefix}_load_1m": (os.getloadavg()[0] if hasattr(os, "getloadavg") else None),
            f"{prefix}_telemetry_available": True,
        })
        io = psutil.disk_io_counters()
        if io is not None:
            result.update({
                f"{prefix}_disk_read_bytes": io.read_bytes,
                f"{prefix}_disk_write_bytes": io.write_bytes,
            })
    except Exception as exc:  # optional telemetry must not erase an execution row
        result[f"{prefix}_telemetry_error"] = type(exc).__name__
    return result

