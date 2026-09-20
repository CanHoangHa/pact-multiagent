"""Source identity shared by image build, release materialization, and preflight."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess


def _hex(value: str, length: int, field: str) -> str:
    normalized = value.strip().lower()
    if len(normalized) != length or any(char not in "0123456789abcdef" for char in normalized):
        raise ValueError(f"{field} must be {length} lowercase hexadecimal characters")
    return normalized


def execution_revision(repo_root: str | Path) -> str:
    baked = os.environ.get("PACT_BUILD_REVISION", "").strip()
    if baked:
        return _hex(baked, 40, "PACT_BUILD_REVISION")
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=Path(repo_root).resolve(),
        capture_output=True,
        text=True,
        check=True,
    )
    return _hex(completed.stdout, 40, "Git execution revision")


def tracked_tree_sha256(repo_root: str | Path) -> str:
    baked = os.environ.get("PACT_BUILD_TREE_SHA256", "").strip()
    if baked:
        return _hex(baked, 64, "PACT_BUILD_TREE_SHA256")
    root = Path(repo_root).resolve()
    completed = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    paths = sorted(path for path in completed.stdout.decode("utf-8").split("\0") if path)
    digest = hashlib.sha256()
    for relative in paths:
        digest.update(relative.replace("\\", "/").encode("utf-8"))
        digest.update(b"\0")
        digest.update((root / relative).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


__all__ = ["execution_revision", "tracked_tree_sha256"]
