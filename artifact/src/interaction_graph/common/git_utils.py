from __future__ import annotations

import os
import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


def run_git(args: list[str], *, cwd: Path | None = None, timeout: int = 1800) -> str:
    env = os.environ.copy()
    env.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never",
                "GIT_ASKPASS": "echo", "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "credential.interactive",
                "GIT_CONFIG_VALUE_0": "never"})
    process = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=cwd,
                             env=env, text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                             timeout=timeout)
    if process.returncode:
        detail = (process.stderr or process.stdout or f"git exit {process.returncode}").strip()
        raise GitError(detail[-4000:])
    return process.stdout.strip()


def verify_history(cache: Path) -> dict[str, str | bool | None]:
    git_dir = run_git(["rev-parse", "--git-dir"], cwd=cache)
    head = run_git(["rev-parse", "HEAD^{commit}"], cwd=cache)
    log = run_git(["log", "-1", "--format=%H"], cwd=cache)
    traversal = run_git(["rev-list", "--max-count=2", "HEAD"], cwd=cache)
    if not head or not log or not traversal:
        raise GitError("history traversal returned no commits")
    ref = run_git(["symbolic-ref", "--short", "HEAD"], cwd=cache)
    return {"git_dir": git_dir, "head_commit": head, "head_ref": ref or None,
            "history_traversal": True}
