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
        ["git", "ls-files", "--stage", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    entries: list[tuple[bytes, bytes, bytes]] = []
    for record in completed.stdout.split(b"\0"):
        if not record:
            continue
        metadata, path = record.split(b"\t", 1)
        mode, object_id, stage = metadata.split(b" ", 2)
        if stage != b"0":
            raise ValueError("tracked tree contains unresolved index stages")
        entries.append((path, mode, object_id))

    digest = hashlib.sha256()
    for path, mode, object_id in sorted(entries):
        # Index blob identities are independent of checkout CRLF conversion.
        digest.update(mode)
        digest.update(b"\0")
        digest.update(object_id)
        digest.update(b"\0")
        digest.update(path)
        digest.update(b"\0")
    return digest.hexdigest()


__all__ = ["execution_revision", "tracked_tree_sha256"]
