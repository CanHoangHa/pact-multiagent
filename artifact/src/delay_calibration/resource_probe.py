from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


MIN_MEMORY_BYTES = 1 * 1024**3
MIN_DISK_BYTES = 5 * 1024**3


def probe_resources(output_root: Path, *, psutil_module: Any = ...,
                    disk_usage_fn=shutil.disk_usage) -> dict[str, Any]:
    """Check execution safety while keeping host/thermal telemetry optional.

    Event timestamps, worker counts, queue counts, and literal capacity are
    produced by the harness and remain required gate fields. Host telemetry is
    best effort; thermal telemetry is deliberately never a hard requirement.
    """
    if psutil_module is ...:
        try:
            import psutil as psutil_module  # type: ignore[no-redef]
        except Exception:
            psutil_module = None
    result: dict[str, Any] = {
        "safe": False,
        "measured_execution_allowed": False,
        "resource_probe_status": "FAIL",
        "required_checks": {
            "memory_available": False,
            "disk_free": False,
            "process_inventory": False,
        },
        "required_harness_telemetry": [
            "enqueue_ts", "start_ts", "finish_ts", "running_at_enqueue",
            "queued_at_enqueue", "running_at_start", "queued_at_start", "capacity_slots",
        ],
        "optional_host_telemetry": {
            "psutil_available": psutil_module is not None,
            "thermal_available": False,
            "thermal_required": False,
        },
        "mergebench_processes": [],
    }
    if psutil_module is None:
        result["reason"] = "psutil is unavailable; install declared artifact/requirements-data.txt dependencies"
        result["mergebench_load_warning"] = False
        return result
    try:
        virtual = psutil_module.virtual_memory()
        disk = disk_usage_fn(Path(output_root).resolve().parent)
        result.update({
            "memory_available_bytes": int(virtual.available),
            "disk_free_bytes": int(disk.free),
        })
        result["required_checks"].update({
            "memory_available": int(virtual.available) >= MIN_MEMORY_BYTES,
            "disk_free": int(disk.free) >= MIN_DISK_BYTES,
            "process_inventory": True,
        })
        for process in psutil_module.process_iter(["pid", "name", "cmdline"]):
            try:
                command = " ".join(process.info.get("cmdline") or [])
                if "mergebench" in command.lower():
                    result["mergebench_processes"].append({"pid": process.info.get("pid"), "command": command[:500]})
            except (psutil_module.AccessDenied, psutil_module.NoSuchProcess):
                continue
    except Exception as exc:
        result["reason"] = f"resource probe failed: {type(exc).__name__}"
        result["optional_host_telemetry"]["probe_error"] = type(exc).__name__
        result["mergebench_load_warning"] = False
        return result
    result["safe"] = all(result["required_checks"].values())
    result["measured_execution_allowed"] = result["safe"] and not result["mergebench_processes"]
    result["resource_probe_status"] = "PASS" if result["safe"] else "FAIL"
    result["mergebench_load_warning"] = bool(result["mergebench_processes"])
    if not result["safe"]:
        result["reason"] = "required memory or disk safety check failed"
    elif result["mergebench_processes"]:
        result["reason"] = "Merge-Bench process detected; measured execution is contaminated"
    return result
