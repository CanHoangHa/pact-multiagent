"""Shared validation and application of driver-proposed repository edits."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import cast

from ..p0_types import (
    AdapterEnvironment,
    DriverEdit,
    DriverResponse,
    LocalGitTask,
    RunRequest,
    Task,
)
from .validation import require, safe_path


def protected(path: str, environment: AdapterEnvironment, task: Task) -> bool:
    """Return whether a path is evaluation/configuration data an agent cannot edit."""
    parts = path.casefold().split("/")
    name = parts[-1]
    if any(part in ("tests", "test", "__tests__") for part in parts[:-1]):
        return True
    if name.startswith("test_") or name.endswith(
        ("_test.py", ".test.js", ".test.ts", ".spec.js", ".spec.ts")
    ):
        return True
    if name in (
        "conftest.py", "pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml",
        "package.json", "package-lock.json", "jest.config.js", "jest.config.ts",
    ):
        return True
    explicit = [value.casefold() for value in environment["protected_paths"]]
    if "source" not in task:
        local_task = cast(LocalGitTask, task)
        for key in ("task_test_command", "full_test_command"):
            explicit.extend(
                value.replace("\\", "/").removeprefix("./").casefold()
                for value in local_task[key][1:]
                if not value.startswith("-")
            )
    return any(
        path.casefold() == item or path.casefold().startswith(item + "/")
        for item in explicit
    )


def validate_edits(
    response: object,
    request: RunRequest,
    snapshot: Path,
    environment: AdapterEnvironment,
) -> list[DriverEdit]:
    """Validate a driver response and return only real edits inside the footprint."""
    require(
        isinstance(response, dict)
        and set(response) == {"status", "edits", "tokens_used", "tool_calls"},
        "Driver response must have status, edits, tokens_used, tool_calls",
        "agent_error",
    )
    require(
        response["status"] in ("completed", "timeout", "budget_exceeded"),
        "Unsupported driver status",
        "agent_error",
    )
    for key in ("tokens_used", "tool_calls"):
        require(
            type(response[key]) is int and response[key] >= 0,
            f"Driver {key} must be a nonnegative integer",
            "agent_error",
        )
    require(isinstance(response["edits"], list), "Driver edits must be a list", "agent_error")
    require(
        response["status"] == "completed" or not response["edits"],
        "Non-completed driver responses must have no edits",
        "agent_error",
    )
    typed_response = cast(DriverResponse, response)
    allowed = request["footprint"]["allowed_write_paths"]
    require(
        len({path.casefold() for path in allowed}) == len(allowed),
        "Footprint has case-colliding paths",
    )
    for path in allowed:
        safe_path(path)
    seen: set[str] = set()
    changed: list[DriverEdit] = []
    for edit in typed_response["edits"]:
        require(
            isinstance(edit, dict) and set(edit) == {"path", "content"},
            "Each edit must contain exactly path and content",
            "agent_error",
        )
        path = safe_path(edit["path"])
        require(path not in seen, "Duplicate proposed edit", "agent_error")
        seen.add(path)
        require(
            path in allowed,
            f"Proposed path is outside the footprint: {path}",
            "footprint_violation",
        )
        require(
            not protected(path, environment, request["task"]),
            f"Evaluation file is protected: {path}",
            "footprint_violation",
        )
        target = snapshot.joinpath(*path.split("/"))
        ancestor = snapshot
        for component in path.split("/"):
            if ancestor.is_dir():
                aliases = [
                    entry.name
                    for entry in ancestor.iterdir()
                    if entry.name.casefold() == component.casefold()
                ]
                require(
                    not aliases or aliases == [component],
                    "Edit spelling differs from an existing source path",
                    "footprint_violation",
                )
            ancestor = ancestor / component
        require(
            not any(parent.is_symlink() for parent in [target, *target.parents]),
            "Symlink edits are not supported",
            "footprint_violation",
        )
        require(
            target.resolve().is_relative_to(snapshot.resolve()),
            "Proposed path leaves the snapshot",
            "footprint_violation",
        )
        require(
            not target.exists() or target.is_file(),
            "Cannot edit a directory",
            "footprint_violation",
        )
        content = edit["content"]
        require(
            content is None or isinstance(content, str),
            "Edit content must be text or null",
            "agent_error",
        )
        require(
            content is not None or target.is_file(),
            "Cannot delete a nonexistent file",
            "agent_error",
        )
        if content is None or not target.exists() or target.read_bytes() != content.encode("utf-8"):
            changed.append(edit)
    return changed


def apply_edits(workspace: Path, edits: list[DriverEdit]) -> None:
    """Apply validated edits to one isolated evaluation workspace."""
    for edit in edits:
        target = workspace.joinpath(*edit["path"].split("/"))
        require(
            not any(parent.is_symlink() for parent in [target, *target.parents]),
            "Setup created a symlink at an edited path",
        )
        require(
            target.resolve().is_relative_to(workspace.resolve()),
            "Edited path leaves evaluation workspace",
        )
        if edit["content"] is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(edit["content"].encode("utf-8"))


def check_protected_files(
    snapshot: Path,
    workspace: Path,
    environment: AdapterEnvironment,
    task: Task,
) -> None:
    """Ensure setup did not alter protected evaluation files before edits are applied."""
    for original in snapshot.rglob("*"):
        if original.is_file():
            relative = original.relative_to(snapshot).as_posix()
            if protected(relative, environment, task):
                copy = workspace / relative
                require(
                    copy.is_file()
                    and not copy.is_symlink()
                    and copy.read_bytes() == original.read_bytes(),
                    f"Setup changed a protected evaluation file: {relative}",
                )


def patch_text(snapshot: Path, edits: list[DriverEdit]) -> str:
    """Render a unified diff audit artifact for a validated edit list."""
    chunks: list[str] = []
    for edit in edits:
        original = snapshot / edit["path"]
        old = original.read_text(encoding="utf-8", errors="replace") if original.exists() else ""
        new = edit["content"] or ""
        chunks.extend(
            difflib.unified_diff(
                old.splitlines(keepends=True),
                new.splitlines(keepends=True),
                fromfile="a/" + edit["path"] if original.exists() else "/dev/null",
                tofile="b/" + edit["path"] if edit["content"] is not None else "/dev/null",
            )
        )
    return "".join(chunks)
