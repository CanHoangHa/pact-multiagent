#!/usr/bin/env python3
"""Local-Git P0 adapter for a trusted, patch-producing agent driver (Python 3.10+, Git).

    python -m pact_artifact.pilot.p0_adapter sample --output adapter_config.json
    # PowerShell:
    $env:P0_ADAPTER_CONFIG = 'A:\\workspace\\pact\\adapter_config.json'
    python -m pact_artifact.pilot.p0 run --config real.json --adapter artifact/pact_artifact/pilot/p0_adapter.py --output real.jsonl

With no arguments, read one ``local_git`` p0.py request from stdin and emit one observation.
Diagnostics and subprocess output are saved under artifacts_root. The source
repository is read through Git plumbing; its checkout/index are never changed.
Each evaluation has its own fresh copy of the exact commit and independent setup.
Symlinks, submodules and paths unsafe on Windows are explicitly unsupported.

Driver stdin is {protocol_version: 1, request: {...}, files: {path: UTF-8 text},
binary_files: [path]}. The request contains task id/prompt/commit, allowed writes,
model/prompt version, seed and budget, but no source/workspace filesystem paths.
All source text is available under the same read policy for each footprint.
Driver stdout must be exactly one JSON object:
    {"status": "completed", "edits": [{"path": "src/calc.py",
      "content": "def add(a, b): return a + b\\n"}],
     "tokens_used": 100, "tool_calls": 1}
content=null deletes an existing file; creation/replacement requires UTF-8 text.
Other driver statuses: timeout, budget_exceeded. Those must return no edits.
The driver must implement model/seed/prompt selection and enforce the TOTAL token
budget while making model calls, reporting actual usage. This adapter enforces
wall time and rejects reported over-budget output; it cannot independently meter
or cancel a remote provider's already submitted request.

Only the adapter applies edits. It rejects edits outside the exact allowlist,
path traversal, symlinks, Git metadata, and protected evaluation files. A rejected
proposal is an invalid footprint_violation, not a measured task failure. Allowed
file deletions are supported. Actual paths contain only changes really applied.
Task/full tests run independently even when one fails. Nonzero test exits mean
test failure; launch errors/timeouts mean invalid environment_error. A baseline
task test must fail first; inspect its report to distinguish a task assertion
failure from an import/dependency failure before accepting research results.

This adapter intentionally rejects ``source.kind='swe_smith'``. That source must
be handled by the bundled ``swe_smith_adapter.py``. This is a
patch-only integration bridge, NOT an OS security sandbox. Driver,
setup commands and repository tests must be trusted; they run with the current
user's permissions. For untrusted agents/repos, wrap the entire process in an
external container/VM with read-only source and appropriate network isolation.
Tests are protected by conventional test names, their explicit command-file
arguments and environment.protected_paths. List any nonstandard evaluation
helpers/configuration explicitly in protected_paths. No automatic dependency
installation, real model driver, or credentials are supplied here.

All artifacts are retained; the adapter never recursively deletes directories.
Keep p0.py --adapter-timeout above Git/setup + agent + baseline + both evaluation
deadlines. POSIX process groups and Windows kill-on-close Job Objects clean up
local descendant processes after each command, including timeout/interruption.
"""

from __future__ import annotations

import argparse
import ctypes
import difflib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from typing import cast

if __package__:
    from . import p0
    from .p0_types import (
        AdapterConfig,
        AdapterEnvironment,
        CommandResult,
        DriverEdit,
        DriverInput,
        DriverResponse,
        LocalGitTask,
        Observation,
        ObservationStatus,
        RunRequest,
        Task,
        TestReport,
    )
else:  # ``p0.py`` invokes an adapter by file path in a separate Python process.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from pact_artifact.pilot import p0
    from pact_artifact.pilot.p0_types import (
        AdapterConfig,
        AdapterEnvironment,
        CommandResult,
        DriverEdit,
        DriverInput,
        DriverResponse,
        LocalGitTask,
        Observation,
        ObservationStatus,
        RunRequest,
        Task,
        TestReport,
    )


class AdapterError(ValueError):
    def __init__(self, message: str, status: ObservationStatus = "environment_error") -> None:
        """Lưu status P0 đi cùng lỗi để caller phân loại đúng infrastructure/task error."""
        super().__init__(message)
        self.status = status


def require(condition: object, message: str,
            status: ObservationStatus = "environment_error") -> None:
    """Ném ``AdapterError`` với status P0 khi điều kiện an toàn/thực thi không đạt."""
    if not condition:
        raise AdapterError(message, status)


def positive(value: object, label: str) -> int | float:
    """Xác thực timeout hoặc giới hạn số dương hữu hạn rồi trả lại giá trị đã ép type."""
    require(type(value) in (int, float) and math.isfinite(value) and value > 0,
            f"{label} must be a positive finite number")
    return cast(int | float, value)


def argv(value: object, label: str) -> list[str]:
    """Xác thực command là argv list; adapter không bao giờ chạy shell string."""
    require(isinstance(value, list) and value and
            all(isinstance(item, str) and item and "\x00" not in item for item in value),
            f"{label} must be a nonempty argv list (shell strings are not supported)")
    return cast(list[str], value)


def safe_path(value: object) -> str:
    """Xác thực path edit an toàn cho repo, kể cả quy tắc riêng của Windows và Git."""
    try:
        p0.relative_file(value)
    except p0.P0Error as exc:
        raise AdapterError(str(exc), "footprint_violation") from exc
    parts = value.split("/")
    require(not any(part.casefold() == ".git" for part in parts),
            "Git metadata is not an editable repository file", "footprint_violation")
    require(not any(re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)
                    for part in parts), "Windows device paths are unsupported", "footprint_violation")
    return value


class WindowsJob:
    """Keep descendants in a kill-on-close job, also if the adapter is killed."""

    def __init__(self):
        """Tạo Windows Job Object kill-on-close; trên POSIX không cần handle."""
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
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits),
                                                  ctypes.sizeof(limits)):
            self.close()
            raise AdapterError("Cannot configure Windows process cleanup job")

    def assign(self, process):
        """Gắn process con vào Job Object để mọi descendant bị dọn khi adapter kết thúc."""
        if self.handle and not self.kernel.AssignProcessToJobObject(self.handle, process._handle):
            process.kill()
            process.wait()
            raise AdapterError("Cannot attach child process to Windows cleanup job")

    def close(self):
        """Đóng Job Object và kích hoạt kill-on-close nếu nó đang tồn tại."""
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def run_command(command: list[str], cwd: Path, env: Mapping[str, str], timeout: int | float,
                prefix: Path, input_bytes: bytes | None = None) -> CommandResult:
    """Chạy argv không qua shell, giới hạn thời gian và lưu stdout/stderr thành artifact."""
    positive(timeout, "command timeout")
    argv(command, "command")
    before = time.monotonic()
    result: CommandResult = {"command": command, "timeout_seconds": timeout, "exit_code": None,
              "timed_out": False, "launch_error": None,
              "stdout_path": str(prefix.with_suffix(".stdout")),
              "stderr_path": str(prefix.with_suffix(".stderr"))}
    process = None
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
            process.wait()
            result["exit_code"] = process.returncode
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
        job.close()
    result["duration_seconds"] = round(time.monotonic() - before, 6)
    return result


def sample_config() -> AdapterConfig:
    """Trả về template cấu hình cho local-Git adapter và patch-producing driver."""
    return {
        "schema_version": 1,
        "artifacts_root": str((Path.cwd() / "results" / "p0_artifacts").resolve()),
        "git_command": ["git"],
        "driver_command": [sys.executable, "/absolute/path/to/your_patch_driver.py"],
        "git_timeout_seconds": 60,
        "max_snapshot_bytes": 33554432,
        "max_driver_output_bytes": 16777216,
        "environments": {
            "python-local-v1": {
                "setup_commands": [],
                "setup_timeout_seconds": 120,
                "test_timeout_seconds": 120,
                "env": {"PYTHONDONTWRITEBYTECODE": "1"},
                "protected_paths": ["tests", "conftest.py", "pyproject.toml", "pytest.ini"]
            }
        },
    }


def validate_adapter_config(config: object, base_directory: Path) -> AdapterConfig:
    """Xác thực config adapter, chuẩn hóa artifacts_root thành đường dẫn tuyệt đối."""
    require(isinstance(config, dict), "Adapter config must be an object")
    required = set(sample_config())
    require(set(config) == required, f"Adapter config fields must be {sorted(required)}")
    config = cast(AdapterConfig, config)
    require(type(config["schema_version"]) is int and config["schema_version"] == 1,
            "Unsupported adapter schema_version")
    for name in ("git_command", "driver_command"):
        argv(config[name], name)
    positive(config["git_timeout_seconds"], "git_timeout_seconds")
    for name in ("max_snapshot_bytes", "max_driver_output_bytes"):
        require(type(config[name]) is int and config[name] > 0, f"{name} must be a positive integer")
    require(isinstance(config["artifacts_root"], str) and config["artifacts_root"],
            "artifacts_root is required")
    root = Path(config["artifacts_root"])
    config = cast(AdapterConfig, dict(config, artifacts_root=str((base_directory / root).resolve())))
    require(isinstance(config["environments"], dict) and config["environments"],
            "environments must be a nonempty object")
    for name, environment in config["environments"].items():
        require(isinstance(environment, dict) and set(environment) == {
            "setup_commands", "setup_timeout_seconds", "test_timeout_seconds", "env", "protected_paths"},
            f"Invalid environment {name}")
        require(isinstance(environment["setup_commands"], list), "setup_commands must be a list")
        for command in environment["setup_commands"]:
            argv(command, "setup command")
        for key in ("setup_timeout_seconds", "test_timeout_seconds"):
            positive(environment[key], key)
        require(isinstance(environment["env"], dict) and
                all(isinstance(key, str) and key and "=" not in key and "\x00" not in key
                    and isinstance(value, str) and "\x00" not in value
                    for key, value in environment["env"].items()), "env must map names to strings")
        require(isinstance(environment["protected_paths"], list), "protected_paths must be a list")
        for path in environment["protected_paths"]:
            safe_path(path)
    return config


def git_snapshot(request: RunRequest, config: AdapterConfig, artifact_dir: Path,
                 log: list[dict[str, object]]) -> tuple[Path, dict[str, str], list[str]]:
    """Xuất commit Git bất biến ra snapshot mới và tách source text khỏi binary files."""
    task = local_git_task(request["task"])
    source = Path(task["repo_path"])
    commit = task["base_commit"]
    require(source.is_absolute() and source.is_dir(), "repo_path must be an existing absolute directory")
    require(re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", commit) is not None,
            "base_commit must be a full immutable Git commit hash")
    git = config["git_command"] + ["-C", str(source), "--no-replace-objects"]
    env = os.environ.copy()
    # Ignore ambient Git overrides so the supplied repository and commit identify the data.
    env = {key: value for key, value in env.items() if not key.upper().startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"

    def call(args: list[str], label: str, input_bytes: bytes | None = None) -> Path:
        """Chạy một Git plumbing command, ghi log và trả đường dẫn stdout khi thành công."""
        result = run_command(git + args, artifact_dir, env, config["git_timeout_seconds"],
                             artifact_dir / label, input_bytes)
        log.append(dict(stage=label, **result))
        require(not result["timed_out"] and not result["launch_error"] and result["exit_code"] == 0,
                f"{label} failed; see local artifact logs")
        return Path(result["stdout_path"])

    resolved = call(["rev-parse", "--verify", commit + "^{commit}"], "git-commit")
    require(resolved.read_text(encoding="ascii").strip().casefold() == commit.casefold(),
            "base_commit does not resolve to that exact commit")
    listing = call(["ls-tree", "-r", "-z", "--full-tree", commit], "git-tree").read_bytes()
    entries: list[tuple[str, bytes, bytes]] = []
    seen: set[str] = set()
    for record in listing.split(b"\0"):
        if not record:
            continue
        meta, raw_path = record.split(b"\t", 1)
        mode, kind, oid = meta.split(b" ")
        require(mode in (b"100644", b"100755") and kind == b"blob",
                "Repository has symlinks/submodules or unsupported entries; use an external adapter")
        try:
            path = safe_path(raw_path.decode("utf-8"))
        except (UnicodeError, AdapterError) as exc:
            raise AdapterError(f"Unsupported Git source path: {exc}") from exc
        require(path.casefold() not in seen, "Case-colliding source paths are unsupported")
        seen.add(path.casefold())
        entries.append((path, mode, oid))
    require(entries, "Source commit has no regular files")
    batch = b"".join(oid + b"\n" for _, _, oid in entries)
    size_file = call(["cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
                     "git-sizes", batch)
    sizes = [line.split() for line in size_file.read_bytes().splitlines()]
    require(len(sizes) == len(entries) and all(len(row) == 3 and row[1] == b"blob" for row in sizes),
            "Cannot read source blob sizes")
    require(sum(int(row[2]) for row in sizes) <= config["max_snapshot_bytes"],
            "Repository exceeds max_snapshot_bytes; raise the explicit limit or use another adapter")
    blobs = call(["cat-file", "--batch"], "git-blobs", batch)
    snapshot = artifact_dir / "source"
    snapshot.mkdir()
    files: dict[str, str] = {}
    binary_files: list[str] = []
    with blobs.open("rb") as stream:
        for (path, mode, oid), size_info in zip(entries, sizes):
            header = stream.readline().split()
            require(header == [oid, b"blob", size_info[2]], "Git blob header mismatch")
            content = stream.read(int(size_info[2]))
            require(len(content) == int(size_info[2]) and stream.read(1) == b"\n", "Truncated Git blob")
            target = snapshot.joinpath(*path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            if mode == b"100755":
                target.chmod(target.stat().st_mode | 0o111)
            try:
                files[path] = content.decode("utf-8")
            except UnicodeError:
                binary_files.append(path)
        require(not stream.read(1), "Unexpected trailing Git blob data")
    return snapshot, files, binary_files


def protected(path: str, environment: AdapterEnvironment, task: Task) -> bool:
    """Trả về true nếu path là test/evaluation/config nên agent không được sửa."""
    parts = path.casefold().split("/")
    name = parts[-1]
    if any(part in ("tests", "test", "__tests__") for part in parts[:-1]):
        return True
    if name.startswith("test_") or name.endswith(("_test.py", ".test.js", ".test.ts", ".spec.js", ".spec.ts")):
        return True
    if name in ("conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml",
                "package.json", "package-lock.json", "jest.config.js", "jest.config.ts"):
        return True
    explicit = [value.casefold() for value in environment["protected_paths"]]
    if "source" not in task:
        local_task = cast(LocalGitTask, task)
        for key in ("task_test_command", "full_test_command"):
            explicit.extend(value.replace("\\", "/").removeprefix("./").casefold()
                            for value in local_task[key][1:] if not value.startswith("-"))
    return any(path.casefold() == item or path.casefold().startswith(item + "/") for item in explicit)


def local_git_task(task: Task) -> LocalGitTask:
    """Ép task về local Git hoặc báo rõ phải dùng native adapter cho SWE-smith."""
    require("source" not in task,
            "p0_adapter only supports local_git tasks; use swe_smith_adapter.py for source.kind='swe_smith'")
    return cast(LocalGitTask, task)


def prepare_evaluation(snapshot: Path, name: str, environment: AdapterEnvironment,
                       artifact_dir: Path, log: list[dict[str, object]]) -> tuple[Path, dict[str, str]]:
    """Copy snapshot, chạy setup riêng và trả workspace/env cho một lượt evaluation."""
    workspace = artifact_dir / name
    shutil.copytree(snapshot, workspace, symlinks=False)
    env = os.environ.copy()
    env.update(environment["env"])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for index, command in enumerate(environment["setup_commands"]):
        result = run_command(command, workspace, env, environment["setup_timeout_seconds"],
                             artifact_dir / f"{name}-setup-{index}")
        log.append(dict(stage=f"{name}-setup", **result))
        require(not result["timed_out"] and not result["launch_error"] and result["exit_code"] == 0,
                f"{name}: environment setup failed; see logs")
    return workspace, env


def validate_edits(response: object, request: RunRequest, snapshot: Path,
                   environment: AdapterEnvironment) -> list[DriverEdit]:
    """Kiểm tra patch driver và chỉ trả edit thật, hợp lệ, nằm đúng write-footprint."""
    require(isinstance(response, dict) and set(response) == {"status", "edits", "tokens_used", "tool_calls"},
            "Driver response must have status, edits, tokens_used, tool_calls", "agent_error")
    require(response["status"] in ("completed", "timeout", "budget_exceeded"),
            "Unsupported driver status", "agent_error")
    for key in ("tokens_used", "tool_calls"):
        require(type(response[key]) is int and response[key] >= 0,
                f"Driver {key} must be a nonnegative integer", "agent_error")
    require(isinstance(response["edits"], list), "Driver edits must be a list", "agent_error")
    require(response["status"] == "completed" or not response["edits"],
            "Non-completed driver responses must have no edits", "agent_error")
    response = cast(DriverResponse, response)
    allowed = request["footprint"]["allowed_write_paths"]
    require(len({path.casefold() for path in allowed}) == len(allowed),
            "Footprint has case-colliding paths")
    for path in allowed:
        safe_path(path)
    seen = set()
    changed: list[DriverEdit] = []
    for edit in response["edits"]:
        require(isinstance(edit, dict) and set(edit) == {"path", "content"},
                "Each edit must contain exactly path and content", "agent_error")
        path = safe_path(edit["path"])
        require(path not in seen, "Duplicate proposed edit", "agent_error")
        seen.add(path)
        require(path in allowed, f"Proposed path is outside the footprint: {path}", "footprint_violation")
        require(not protected(path, environment, request["task"]),
                f"Evaluation file is protected: {path}", "footprint_violation")
        target = snapshot.joinpath(*path.split("/"))
        # Keep exact-path semantics identical on case-sensitive and Windows hosts.
        ancestor = snapshot
        for component in path.split("/"):
            if ancestor.is_dir():
                aliases = [entry.name for entry in ancestor.iterdir()
                           if entry.name.casefold() == component.casefold()]
                require(not aliases or aliases == [component],
                        "Edit spelling differs from an existing source path", "footprint_violation")
            ancestor = ancestor / component
        require(not any(parent.is_symlink() for parent in [target, *target.parents]),
                "Symlink edits are not supported", "footprint_violation")
        require(target.resolve().is_relative_to(snapshot.resolve()),
                "Proposed path leaves the snapshot", "footprint_violation")
        require(not target.exists() or target.is_file(), "Cannot edit a directory", "footprint_violation")
        content = edit["content"]
        require(content is None or isinstance(content, str), "Edit content must be text or null", "agent_error")
        require(content is not None or target.is_file(), "Cannot delete a nonexistent file", "agent_error")
        if content is None or not target.exists() or target.read_bytes() != content.encode("utf-8"):
            changed.append(edit)
    return changed


def apply_edits(workspace: Path, edits: list[DriverEdit]) -> None:
    """Áp danh sách edit đã xác thực vào một evaluation workspace độc lập."""
    for edit in edits:
        target = workspace.joinpath(*edit["path"].split("/"))
        require(not any(parent.is_symlink() for parent in [target, *target.parents]),
                "Setup created a symlink at an edited path")
        require(target.resolve().is_relative_to(workspace.resolve()), "Edited path leaves evaluation workspace")
        if edit["content"] is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(edit["content"].encode("utf-8"))


def check_protected_files(snapshot: Path, workspace: Path, environment: AdapterEnvironment,
                          task: Task) -> None:
    """Bảo đảm setup không làm thay đổi file evaluation trước khi patch được áp dụng."""
    for original in snapshot.rglob("*"):
        if original.is_file():
            relative = original.relative_to(snapshot).as_posix()
            if protected(relative, environment, task):
                copy = workspace / relative
                require(copy.is_file() and not copy.is_symlink() and copy.read_bytes() == original.read_bytes(),
                        f"Setup changed a protected evaluation file: {relative}")


def patch_text(snapshot: Path, edits: list[DriverEdit]) -> str:
    """Tạo unified diff audit artifact giữa snapshot gốc và patch agent đề xuất."""
    chunks: list[str] = []
    for edit in edits:
        original = snapshot / edit["path"]
        old = original.read_text(encoding="utf-8", errors="replace") if original.exists() else ""
        new = edit["content"] or ""
        chunks.extend(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                          fromfile="a/" + edit["path"] if original.exists() else "/dev/null",
                                          tofile="b/" + edit["path"] if edit["content"] is not None else "/dev/null"))
    return "".join(chunks)


def execute(request: object, config: AdapterConfig) -> Observation:
    """Thực hiện đầy đủ một local-Git P0 run và luôn trả observation chuẩn có artifact."""
    request = p0.validate_run_request(request)
    task = local_git_task(request["task"])
    root = Path(config["artifacts_root"]).resolve()
    source_path = Path(task["repo_path"]).resolve()
    require(not root.is_relative_to(source_path),
            "artifacts_root must be outside the source repository to keep its checkout unchanged")
    root.mkdir(parents=True, exist_ok=True)
    prefix = "run-" + hashlib.sha256(request["run_id"].encode("utf-8")).hexdigest()[:16] + "-"
    artifact_dir = Path(tempfile.mkdtemp(prefix=prefix, dir=root)).resolve()
    log: list[dict[str, object]] = []
    report: TestReport = {"data_kind": request["data_kind"], "baseline": None,
                          "task": None, "full_suite": None, "observation_status": "environment_error"}
    obs = p0.observation("environment_error")
    obs["artifacts"] = {"patch_path": str(artifact_dir / "patch.diff"),
                        "log_path": str(artifact_dir / "adapter_log.json"),
                        "test_report_path": str(artifact_dir / "test_report.json")}
    (artifact_dir / "patch.diff").write_text("", encoding="utf-8")
    (artifact_dir / "request.json").write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        require(task["environment_id"] in config["environments"], "Unknown environment_id")
        environment = config["environments"][task["environment_id"]]
        snapshot, files, binary_files = git_snapshot(request, config, artifact_dir, log)
        baseline, baseline_env = prepare_evaluation(snapshot, "baseline", environment, artifact_dir, log)
        check_protected_files(snapshot, baseline, environment, task)
        baseline_result = run_command(task["task_test_command"], baseline, baseline_env,
                                      environment["test_timeout_seconds"], artifact_dir / "baseline-test")
        report["baseline"] = baseline_result
        require(not baseline_result["timed_out"] and not baseline_result["launch_error"],
                "Baseline task test could not complete; see report")
        require(baseline_result["exit_code"] != 0,
                "Baseline task test already passes; the task does not reproduce at the supplied commit")
        driver_request: DriverInput = {
            "protocol_version": 1,
            "request": {"run_id": request["run_id"], "seed": request["seed"], "data_kind": request["data_kind"],
                        "task": {key: task[key] for key in ("task_id", "repo_id", "base_commit", "prompt")},
                        "footprint": request["footprint"], "agent": request["agent"], "budget": request["budget"]},
            "files": files, "binary_files": binary_files,
        }
        driver_dir = artifact_dir / "driver"
        driver_dir.mkdir()
        driver_env = os.environ.copy()
        driver_env["P0_RUN_SEED"] = str(request["seed"])
        driver_env["PYTHONHASHSEED"] = str(request["seed"] % 4294967296)
        result = run_command(config["driver_command"], driver_dir, driver_env,
                             request["budget"]["timeout_seconds"], artifact_dir / "driver-call",
                             json.dumps(driver_request, ensure_ascii=False).encode("utf-8"))
        log.append(dict(stage="driver", **result))
        obs["actual_write_paths"] = []  # Driver proposals never directly change evaluation files.
        if result["timed_out"]:
            obs.update(status="timeout", error="Driver wall-time budget expired before a proposal was applied")
            return obs
        require(not result["launch_error"] and result["exit_code"] == 0,
                "Agent driver failed; see local logs", "agent_error")
        stdout = Path(result["stdout_path"])
        require(stdout.stat().st_size <= config["max_driver_output_bytes"],
                "Driver output exceeds max_driver_output_bytes", "agent_error")
        try:
            response = p0.parse_json(stdout.read_text(encoding="utf-8"), "driver stdout")
        except (p0.P0Error, UnicodeError) as exc:
            raise AdapterError(f"Invalid driver JSON: {exc}", "agent_error") from exc
        edits = validate_edits(response, request, snapshot, environment)
        obs["tokens_used"], obs["tool_calls"] = response["tokens_used"], response["tool_calls"]
        if response["tokens_used"] > request["budget"]["max_tokens"] or response["status"] == "budget_exceeded":
            obs.update(status="budget_exceeded", error="Driver reported exceeding total token budget")
            return obs
        if response["status"] == "timeout":
            obs.update(status="timeout", error="Driver reported its agent deadline expired")
            return obs
        (artifact_dir / "edits.json").write_text(json.dumps(edits, ensure_ascii=False, indent=2), encoding="utf-8")
        (artifact_dir / "patch.diff").write_text(patch_text(snapshot, edits), encoding="utf-8", newline="")
        infrastructure_errors: list[str] = []
        for name, command_key, outcome_key in (("task", "task_test_command", "task_test_passed"),
                                               ("full_suite", "full_test_command", "full_suite_passed")):
            try:
                workspace, test_env = prepare_evaluation(snapshot, name, environment, artifact_dir, log)
                check_protected_files(snapshot, workspace, environment, task)
                apply_edits(workspace, edits)
                obs["actual_write_paths"] = sorted(edit["path"] for edit in edits)
                test_env["P0_RUN_SEED"] = str(request["seed"])
                test_env["PYTHONHASHSEED"] = str(request["seed"] % 4294967296)
                tested = run_command(task[command_key], workspace, test_env,
                                     environment["test_timeout_seconds"], artifact_dir / f"{name}-test")
                report[name] = tested
                require(not tested["timed_out"] and not tested["launch_error"],
                        f"{name} evaluation timed out or could not start")
                obs[outcome_key] = tested["exit_code"] == 0
            except (AdapterError, OSError) as exc:
                infrastructure_errors.append(f"{name}: {exc}")
        require(not infrastructure_errors, "; ".join(infrastructure_errors))
        obs.update(status="completed", error=None)
    except AdapterError as exc:
        obs.update(status=exc.status, error=str(exc))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        obs.update(status="environment_error", error=f"{type(exc).__name__}: {exc}")
    finally:
        report["observation_status"] = obs["status"]
        Path(obs["artifacts"]["log_path"]).write_text(json.dumps({
            "adapter_config_sha256": p0.digest(config), "run_id": request["run_id"],
            "data_kind": request["data_kind"], "stages": log, "error": obs["error"],
            "limitations": ["Trusted driver/setup/tests; no OS sandbox",
                            "Total model token accounting is supplied by the driver",
                            "Baseline failure requires checking assertion versus environment failures"],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        Path(obs["artifacts"]["test_report_path"]).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                             encoding="utf-8")
    return p0.validate_observation(obs)


def main(argv_: Sequence[str] | None = None) -> int:
    """Điểm vào CLI/stdin của adapter: in đúng một observation JSON ra stdout."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command")
    sample = commands.add_parser("sample", help="Print a template adapter configuration")
    sample.add_argument("--output")
    args = parser.parse_args(argv_)
    if args.command == "sample":
        p0.emit(sample_config(), args.output)
        return 0
    try:
        location = os.environ.get("P0_ADAPTER_CONFIG")
        require(bool(location), "Set P0_ADAPTER_CONFIG to an adapter configuration JSON file")
        path = Path(location).resolve()
        config = validate_adapter_config(p0.read_json(path), path.parent)
        request = p0.parse_json(sys.stdin.read(), "adapter stdin")
        observation = execute(request, config)
    except (AdapterError, p0.P0Error, OSError, TypeError, KeyError) as exc:
        observation = p0.observation("environment_error", error=str(exc))
    print(json.dumps(observation, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    raise SystemExit(main())
