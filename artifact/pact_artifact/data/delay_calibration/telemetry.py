from __future__ import annotations

import math
import os
import threading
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


class ProcessTelemetrySampler:
    """Collect best-effort peak process-tree resource usage during one attempt."""

    def __init__(self, process_id: int, interval_seconds: float = 0.2):
        self.process_id = int(process_id)
        self.interval_seconds = max(0.05, float(interval_seconds))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples = 0
        self._peak_rss = 0
        self._cpu_seconds = 0.0
        self._read_bytes = 0
        self._write_bytes = 0
        self._error: str | None = None

    def start(self) -> None:
        try:
            import psutil

            root = psutil.Process(self.process_id)
        except Exception as exc:
            self._error = type(exc).__name__
            return

        def sample_once() -> None:
            try:
                processes = [root, *root.children(recursive=True)]
                rss = cpu = reads = writes = 0
                for process in processes:
                    try:
                        rss += int(process.memory_info().rss)
                        times = process.cpu_times()
                        cpu += float(times.user + times.system)
                        io = process.io_counters()
                        reads += int(io.read_bytes)
                        writes += int(io.write_bytes)
                    except (psutil.AccessDenied, psutil.NoSuchProcess, AttributeError):
                        continue
                self._samples += 1
                self._peak_rss = max(self._peak_rss, rss)
                self._cpu_seconds = max(self._cpu_seconds, cpu)
                self._read_bytes = max(self._read_bytes, reads)
                self._write_bytes = max(self._write_bytes, writes)
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                pass

        sample_once()

        def sample() -> None:
            while not self._stop.wait(self.interval_seconds):
                try:
                    sample_once()
                except Exception as exc:
                    self._error = type(exc).__name__

        self._thread = threading.Thread(
            target=sample, name=f"telemetry-{self.process_id}", daemon=True
        )
        self._thread.start()

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self.interval_seconds * 3))
        return {
            "process_telemetry_available": self._samples > 0,
            "process_telemetry_samples": self._samples,
            "process_peak_rss_bytes": self._peak_rss or None,
            "process_cpu_seconds": self._cpu_seconds if self._samples else None,
            "process_read_bytes": self._read_bytes if self._samples else None,
            "process_write_bytes": self._write_bytes if self._samples else None,
            "process_telemetry_error": self._error,
        }

