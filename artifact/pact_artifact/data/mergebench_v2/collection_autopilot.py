"""Process-level continuation for the frozen Windows-native collection run.

This is deliberately an operational wrapper around the existing batch replay
CLI. It never starts or supervises target-100 until the supplied PID exits.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .runtime import repository_uid


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            # A missing/invalid PID means the watched process has exited.
            # Only access denial is treated as alive conservatively; otherwise
            # the watcher would wait forever after a normal process exit.
            return kernel32.GetLastError() == 5  # ERROR_ACCESS_DENIED
        exit_code = ctypes.c_ulong()
        try:
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except (OSError, ValueError):
        return False
    return True


@contextmanager
def _run_lock(path: Path, identity: dict):
    """Own one process-level autopilot run, recovering only dead owners."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"pid": os.getpid(), **identity}
    fd = None
    for attempt in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))
            break
        except FileExistsError:
            if attempt == 0:
                try:
                    owner = json.loads(path.read_text(encoding="utf-8")).get("pid")
                except (OSError, ValueError):
                    owner = None
                if isinstance(owner, int) and not _alive(owner):
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        pass
                    continue
            raise RuntimeError(f"autopilot run already active: {path}")
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
        try:
            owner = json.loads(path.read_text(encoding="utf-8")).get("pid")
        except (OSError, ValueError):
            owner = None
        if owner == os.getpid():
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def _git_valid(path: Path) -> bool:
    if not (path / ".git").exists():
        return False
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--verify", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    return result.returncode == 0


def _create_kill_on_close_job(process):
    """Put a clone and inherited Git descendants in a kill-on-close job."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [("ReadOperationCount", ctypes.c_ulonglong), ("WriteOperationCount", ctypes.c_ulonglong),
                    ("OtherOperationCount", ctypes.c_ulonglong), ("ReadTransferCount", ctypes.c_ulonglong),
                    ("WriteTransferCount", ctypes.c_ulonglong), ("OtherTransferCount", ctypes.c_ulonglong)]

    class ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimitInformation), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel32 = ctypes.windll.kernel32
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = ExtendedLimitInformation()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        return None
    if not kernel32.AssignProcessToJobObject(job, process._handle):
        kernel32.CloseHandle(job)
        return None
    return job


def _terminate_clone_tree(process, job):
    if job is not None and os.name == "nt":
        import ctypes
        process.kill()
        ctypes.windll.kernel32.CloseHandle(job)
        process.wait(timeout=30)
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    else:
        process.kill()
    process.wait(timeout=30)


def _run_clone(url: str, partial: Path, timeout: int):
    process = subprocess.Popen(
        ["git", "clone", "--no-tags", url, str(partial)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    job = _create_kill_on_close_job(process)
    try:
        output, _ = process.communicate(timeout=timeout)
        return process.returncode, output
    except subprocess.TimeoutExpired:
        _terminate_clone_tree(process, job)
        raise
    finally:
        if job is not None and process.poll() is not None:
            # The handle is normally closed on timeout; close it on success.
            import ctypes
            try:
                ctypes.windll.kernel32.CloseHandle(job)
            except AttributeError:
                pass


def _validate_target100(root: Path, target100_result: Path, target100_checkpoint: Path) -> dict:
    if not target100_result.exists() or not target100_checkpoint.exists():
        raise RuntimeError("target100 result/checkpoint missing")
    result = json.loads(target100_result.read_text(encoding="utf-8"))
    checkpoint = json.loads(target100_checkpoint.read_text(encoding="utf-8"))
    if result.get("schema") != "pact.mergebench-v2-git-replay-batch/3":
        raise RuntimeError("target100 result schema mismatch")
    if checkpoint.get("schema") != "pact.mergebench-v2-git-replay-checkpoint/1":
        raise RuntimeError("target100 checkpoint schema mismatch")
    identity = result.get("run_identity") or {}
    for key in ("manifest_hash", "effective_config_hash", "pipeline_version", "schema_version"):
        if checkpoint.get(key) != identity.get(key):
            raise RuntimeError(f"target100 checkpoint/result identity mismatch: {key}")
    if checkpoint.get("state") == "PAUSED":
        raise RuntimeError("target100 paused by resource guard")
    free = shutil.disk_usage(Path("F:/")).free
    if free < 25 * 1024**3:
        raise RuntimeError(f"disk safety floor reached: {free} bytes free")
    return {
        "batch_status": result.get("status"),
        "counts": result.get("counts", {}),
        "checkpoint_state": checkpoint.get("state"),
        "manifest_hash": identity.get("manifest_hash"),
        "effective_config_hash": identity.get("effective_config_hash"),
        "disk_free_bytes": free,
    }


def _materialize_target200(selection_path: Path, materialization_path: Path, replay_manifest_path: Path, git_root: Path,
                            *, target_label: str = "target_200", batch_id: str | None = None) -> dict:
    selected = json.loads(selection_path.read_text(encoding="utf-8"))["repositories"]
    rows = []
    failures = []
    git_root.mkdir(parents=True, exist_ok=True)
    for index, item in enumerate(selected):
        uid = str(item["repository_uid"])
        destination = git_root / uid
        record = {"selection_index": index, "repository": item["repository"], "uid": uid, "path": str(destination)}
        if not _git_valid(destination):
            url = "https://" + str(item["canonical_repository_identity"]) + ".git"
            partial = git_root / ("." + uid + ".partial-" + uuid.uuid4().hex)
            try:
                returncode, clone_output = _run_clone(url, partial, 900)
                record["clone_output"] = clone_output[-2000:]
                if returncode == 0 and _git_valid(partial):
                    if destination.exists():
                        shutil.rmtree(destination)
                    os.replace(partial, destination)
            except (OSError, subprocess.TimeoutExpired) as exc:
                record["clone_output"] = str(exc)
            finally:
                if partial.exists():
                    shutil.rmtree(partial, ignore_errors=True)
        if _git_valid(destination):
            record["status"] = "READY"
            rows.append({
                "selection_index": index,
                "repository": item["repository"],
                "language": item["partition_id"].split("/", 1)[0],
                "repo_path": str(destination),
                "max_merges": 100,
                "repository_uid": uid,
                "selection_partition": item["partition_id"],
            })
        else:
            record["status"] = "TERMINAL_FAILURE"
            failures.append(record)
        _write(materialization_path, {"target": target_label, "repositories": rows, "failures": failures})
    manifest = {
        "schema": "pact.mergebench-v2-git-replay-manifest/1",
        "batch_id": batch_id or "selection_v1_target_200_windows_native_20260910",
        "selection_design_id": "PACT_MERGEBENCH_REPOSITORY_SELECTION_V1",
        "selection_target": target_label,
        "primary_selected_count": len(selected),
        "materialization_failures": failures,
        "repositories": rows,
    }
    _write(replay_manifest_path, manifest)
    return {"selected": len(selected), "replayable": len(rows), "materialization_failures": len(failures)}


def _run_unlocked(args: argparse.Namespace) -> int:
    output = Path(args.output_root)
    status_path = output / "autopilot_status.json"
    log_path = output / "autopilot.log"
    output.mkdir(parents=True, exist_ok=True)
    _write(status_path, {"state": "WAITING_FOR_TARGET_100", "target100_pid": args.target100_pid})
    while _alive(args.target100_pid):
        time.sleep(15)
    try:
        target100 = _validate_target100(output.parent.parent, Path(args.target100_result), Path(args.target100_checkpoint))
        _write(status_path, {"state": "TARGET100_VALIDATED", "target100": target100})
        materialization = _materialize_target200(
            Path(args.target200_selection),
            output / "target_200_materialization.json",
            output / "replay_target_200_windows_native.json",
            Path(args.git_root),
        )
        _write(status_path, {"state": "TARGET200_MATERIALIZED", "target100": target100, "materialization": materialization})
        command = [
            sys.executable, "-m", "pact_artifact.data.mergebench_v2.cli", "batch-replay",
            "--manifest", str(output / "replay_target_200_windows_native.json"),
            "--output-root", str(output / "target_200_replay"),
            "--git-root", str(args.git_root), "--worktree-root", str(args.worktree_root),
            "--max-merges", "100", "--timeout-seconds", "300",
            "--source-parquet", str(args.source_parquet),
            "--reuse-source-batch-result", str(args.target100_result),
            "--reuse-source-checkpoint", str(args.target100_checkpoint),
            "--reuse-source-effective-config-hash", "0243470d3805ab1fec5546338420189de1c69e92faff916cba0e00643edf2187",
            "--reuse-source-semantic-config-hash", "47d9bf858b407e07e361801a3f2458dd02f939ffff04d163f915f0938fe1f528",
            "--max-logical-workers", "4", "--max-active-repositories", "2",
            "--max-git-network-slots", "2", "--max-heavy-filesystem-slots", "1",
        ]
        result_path = output / "target_200_replay" / "batch_result.json"
        completed = None
        for attempt in range(1, 4):
            with log_path.open("a", encoding="utf-8") as log:
                log.write("START_TARGET200_ATTEMPT " + str(attempt) + " " + json.dumps(command) + "\n")
                log.flush()
                completed = subprocess.run(command, cwd=Path(args.artifact_root), stdout=log, stderr=subprocess.STDOUT, check=False)
            if completed.returncode == 0 or result_path.exists():
                break
            time.sleep(5)
        final = {"state": "TARGET200_COMPLETE" if result_path.exists() else "TARGET200_INTERRUPTED", "returncode": completed.returncode if completed else None, "attempts": attempt, "materialization": materialization}
        _write(status_path, final)
        return completed.returncode
    except Exception as exc:  # hard-stop record; no target200 is started
        _write(status_path, {"state": "HARD_STOP", "reason": type(exc).__name__ + ": " + str(exc)})
        return 2


def run(args: argparse.Namespace) -> int:
    output = Path(args.output_root)
    with _run_lock(
        output / ".autopilot.lock",
        {"batch_id": Path(args.target200_selection).stem, "target100_pid": args.target100_pid},
    ):
        return _run_unlocked(args)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target100-pid", type=int, required=True)
    parser.add_argument("--target100-result", required=True)
    parser.add_argument("--target100-checkpoint", required=True)
    parser.add_argument("--target200-selection", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--artifact-root", required=True)
    parser.add_argument("--source-parquet", required=True)
    parser.add_argument("--git-root", required=True)
    parser.add_argument("--worktree-root", required=True)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
