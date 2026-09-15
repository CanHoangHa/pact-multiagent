from __future__ import annotations

import hashlib
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

from . import HARNESS_VERSION
from .models import ExperimentCell, WorkloadSpec
from .repository import materialize_repository
from .telemetry import ProcessTelemetrySampler, derive_timings, host_snapshot


def _code_commit_sha() -> str:
    configured = os.environ.get("PACT_CODE_COMMIT_SHA")
    if configured:
        return configured
    try:
        root = Path(__file__).resolve().parents[3]
        completed = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            text=True, encoding="ascii", errors="replace", capture_output=True, timeout=5, check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


class CapacityHarness:
    """Submit a batch together while allowing at most capacity_slots callbacks to run."""

    def __init__(self, capacity_slots: int):
        if int(capacity_slots) <= 0:
            raise ValueError("capacity_slots must be positive")
        self.capacity_slots = int(capacity_slots)

    def run(self, requests: Iterable[dict[str, Any]], executor: Callable[[dict[str, Any]], dict[str, Any]]) -> list[dict[str, Any]]:
        requests = list(requests)
        if len({request.get("run_id") for request in requests}) != len(requests):
            raise ValueError("request run_id values must be unique")
        lock = threading.Lock()
        state = {"running": 0, "queued": 0}

        def execute_one(request: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
            with lock:
                state["queued"] -= 1
                state["running"] += 1
                start_ts = time.time()
                start_monotonic = time.perf_counter()
                base.update({
                    "start_ts": start_ts,
                    "start_monotonic": start_monotonic,
                    "running_at_start": state["running"],
                    "queued_at_start": state["queued"],
                    "worker_id": threading.current_thread().name,
                    **host_snapshot("host_start"),
                })
            payload: dict[str, Any]
            try:
                payload = dict(executor(request))
            except BaseException as exc:  # retain execution failures as rows
                payload = {"status": "failed", "exit_code": None, "error_type": type(exc).__name__, "error": str(exc)}
            finish_ts = time.time()
            finish_monotonic = time.perf_counter()
            with lock:
                state["running"] -= 1
            row = {
                **base,
                **payload,
                "finish_ts": finish_ts,
                "finish_monotonic": finish_monotonic,
            }
            row.setdefault("status", "failed")
            row.setdefault("exit_code", None)
            row.setdefault("timeout", False)
            row.setdefault("cancellation", False)
            row.setdefault("process_id", os.getpid())
            row.update(host_snapshot("host_finish"))
            row.update(derive_timings(
                row["enqueue_monotonic"], row["start_monotonic"], row["finish_monotonic"]
            ))
            return row

        queued_requests: list[tuple[dict[str, Any], dict[str, Any]]] = []
        with lock:
            for request in requests:
                enqueue_ts = time.time()
                enqueue_monotonic = time.perf_counter()
                base = {
                    **request,
                    "enqueue_ts": enqueue_ts,
                    "enqueue_monotonic": enqueue_monotonic,
                    "running_at_enqueue": state["running"],
                    "queued_at_enqueue": state["queued"],
                    **host_snapshot("host_enqueue"),
                }
                state["queued"] += 1
                queued_requests.append((request, base))
        futures = []
        with ThreadPoolExecutor(max_workers=self.capacity_slots, thread_name_prefix="delay-pilot-worker") as pool:
            for request, base in queued_requests:
                futures.append(pool.submit(execute_one, request, base))
            rows = [future.result() for future in futures]
        return sorted(rows, key=lambda row: (int(row.get("request_index", 0)), int(row.get("attempt", 1))))


def _subprocess_executor(workload: WorkloadSpec, request: dict[str, Any]) -> dict[str, Any]:
    output_dir = Path(request["output_dir"])
    stdout_path = output_dir / "stdout.log"
    stderr_path = output_dir / "stderr.log"
    environment = os.environ.copy()
    environment.update(dict(workload.environment))
    environment.update({
        "PACT_PILOT_OUTPUT_DIR": str(output_dir),
        "PACT_PILOT_REPOSITORY_PATH": str(Path(request["repository_path"]).resolve()),
        "PACT_PILOT_ATTEMPT": str(request["attempt"]),
        "PACT_PILOT_REQUEST_INDEX": str(request["request_index"]),
        "PACT_PILOT_RUN_ID": str(request["run_id"]),
    })
    started = time.time()
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        process = subprocess.Popen(list(workload.command), cwd=request["working_dir"], env=environment, stdout=stdout, stderr=stderr)
        sampler = ProcessTelemetrySampler(process.pid)
        sampler.start()
        try:
            process.wait(timeout=workload.timeout_seconds)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            stale_process_detected = _terminate_process_tree(process)
        else:
            stale_process_detected = False
        process_telemetry = sampler.stop()
    return {
        "status": "timed_out" if timed_out else (
            "pass" if process.returncode in workload.expected_exit_codes else "failed"
        ),
        "exit_code": process.returncode,
        "timeout": timed_out,
        "cancellation": False,
        "stale_process_detected": stale_process_detected,
        "process_id": process.pid,
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
        "process_elapsed_seconds": time.time() - started,
        **process_telemetry,
    }


def _terminate_process_tree(process: subprocess.Popen[Any]) -> bool:
    """Kill descendants as well as the direct child after a timeout."""
    try:
        import psutil

        parent = psutil.Process(process.pid)
        children = parent.children(recursive=True)
        for child in children:
            child.kill()
        parent.kill()
        _, alive = psutil.wait_procs([*children, parent], timeout=5)
        stale = bool(alive)
    except Exception:
        process.kill()
        stale = False
    process.wait(timeout=10)
    return stale or process.poll() is None


def run_cell(cell: ExperimentCell, workload: WorkloadSpec, output_root: Path, *, max_attempts: int = 1) -> list[dict[str, Any]]:
    if max_attempts <= 0:
        raise ValueError("max_attempts must be positive")
    output_root = Path(output_root).expanduser().resolve()
    pending = list(cell.request_indices)
    all_rows: list[dict[str, Any]] = []
    for attempt in range(1, max_attempts + 1):
        requests: list[dict[str, Any]] = []
        for request_index in pending:
            logical_request_id = f"{cell.batch_id}:request:{request_index}"
            run_id = hashlib.sha256(f"{logical_request_id}:attempt:{attempt}".encode("utf-8")).hexdigest()[:24]
            safe_cell_id = hashlib.sha256(cell.batch_id.encode("utf-8")).hexdigest()[:16]
            request_dir = output_root / f"cell_{safe_cell_id}" / f"request_{request_index:02d}" / f"attempt_{attempt:02d}"
            if request_dir.exists():
                raise ValueError(f"output path collision: {request_dir}")
            request_dir.mkdir(parents=True, exist_ok=False)
            resolved = materialize_repository(workload, request_dir)
            working_dir = resolved.execution_path
            requests.append({
                "run_id": run_id,
                "logical_request_id": logical_request_id,
                "batch_id": cell.batch_id,
                "cell_id": cell.cell_id,
                "phase": cell.phase,
                "workload_id": cell.workload_id,
                "repository_id": cell.repository_id,
                "repository_commit": cell.repository_commit,
                "repository_locator": str(resolved.source_path),
                "repository_locator_mode": workload.locator_mode,
                "repository_source_kind": resolved.source_kind,
                "repository_path": str(resolved.execution_path),
                "resolved_revision": resolved.resolved_revision,
                "repository_materialized": resolved.materialized,
                "k_requested": cell.k_requested,
                "capacity_slots": cell.capacity_slots,
                "request_index": request_index,
                "repetition": cell.repetition,
                "attempt": attempt,
                "fold": cell.fold,
                "seed": cell.seed,
                "output_dir": str(request_dir),
                "working_dir": str(working_dir),
                "harness_version": HARNESS_VERSION,
                "code_commit_sha": _code_commit_sha(),
                "resource_class": workload.resource_class,
                "runtime_class": workload.runtime_class,
                "size_stratum": workload.size_stratum,
                "travis_profile_stratum": workload.travis_profile_stratum,
                "travis_runtime_quantile": workload.travis_runtime_quantile,
            })
        def execute(request: dict[str, Any]) -> dict[str, Any]:
            return _subprocess_executor(workload, request)

        rows = CapacityHarness(cell.capacity_slots).run(requests, execute)
        all_rows.extend(rows)
        pending = [row["request_index"] for row in rows if row.get("status") != "pass"]
        if not pending:
            break
    return sorted(all_rows, key=lambda row: (int(row["request_index"]), int(row["attempt"])))
