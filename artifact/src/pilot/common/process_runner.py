"""Cross-platform subprocess execution and process-tree cleanup for P0."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path
import signal
import subprocess
import time
from collections.abc import Mapping

from ..p0_types import CommandResult
from .validation import AdapterError, argv, positive, require


TERMINATION_GRACE_SECONDS = 5.0


class WindowsJob:
    """Keep descendants in a kill-on-close job, also if the adapter is killed."""

    def __init__(self) -> None:
        self.handle = None
        if os.name != "nt":
            return
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in
                        ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                         "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                       ctypes.c_void_p, wintypes.DWORD]
        self.kernel.SetInformationJobObject.restype = wintypes.BOOL
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.handle = self.kernel.CreateJobObjectW(None, None)
        require(bool(self.handle), "Cannot create Windows process cleanup job")
        limits = Extended()
        limits.BasicLimitInformation.LimitFlags = 0x2000
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits),
                                                   ctypes.sizeof(limits)):
            self.close()
            raise AdapterError("Cannot configure Windows process cleanup job")

    def assign(self, process: subprocess.Popen[bytes]) -> None:
        """Attach a child so closing the job terminates its complete descendant tree."""
        if self.handle and not self.kernel.AssignProcessToJobObject(self.handle, process._handle):
            process.kill()
            process.wait()
            raise AdapterError("Cannot attach child process to Windows cleanup job")

    def close(self) -> None:
        """Close the job handle and trigger kill-on-close when it exists."""
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def run_command(command: list[str], cwd: Path, env: Mapping[str, str], timeout: int | float,
                prefix: Path, input_bytes: bytes | None = None) -> CommandResult:
    """Run argv without a shell, bound its lifetime, and persist stdout/stderr."""
    positive(timeout, "command timeout")
    argv(command, "command")
    before = time.monotonic()
    result: CommandResult = {
        "command": command,
        "timeout_seconds": timeout,
        "exit_code": None,
        "timed_out": False,
        "launch_error": None,
        "stdout_path": str(prefix.with_suffix(".stdout")),
        "stderr_path": str(prefix.with_suffix(".stderr")),
        "duration_seconds": 0.0,
    }
    process: subprocess.Popen[bytes] | None = None
    job = WindowsJob()
    try:
        with Path(result["stdout_path"]).open("xb") as out, \
                Path(result["stderr_path"]).open("xb") as err:
            options = {"start_new_session": True} if os.name != "nt" else {
                "creationflags": subprocess.CREATE_NO_WINDOW}
            try:
                process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                           stdout=out, stderr=err, shell=False, **options)
                job.assign(process)
                try:
                    process.communicate(input=input_bytes, timeout=timeout)
                except subprocess.TimeoutExpired:
                    result["timed_out"] = True
            except OSError as exc:
                result["launch_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if process is not None:
            if os.name == "nt":
                job.close()
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if process.poll() is None:
                process.kill()
            try:
                process.wait(timeout=TERMINATION_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                # A Docker/CLI process can occasionally remain unwaitable on
                # Windows even after its kill-on-close job is terminated. Do
                # not let that cleanup defect consume the adapter's outer
                # deadline and erase the diagnostic observation.
                result["launch_error"] = (
                    f"Process did not exit within {TERMINATION_GRACE_SECONDS:g}s "
                    "after forced termination"
                )
            result["exit_code"] = process.poll()
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
        job.close()
    result["duration_seconds"] = round(time.monotonic() - before, 6)
    return result
