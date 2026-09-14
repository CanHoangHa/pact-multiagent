from __future__ import annotations

import os
import subprocess
import time
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BlobHydration:
    commit: str
    path: str
    oid: str | None
    present_before: bool
    present_after: bool
    retrieved: bool
    level: int | None
    bytes_hydrated: int
    attempts: tuple[dict, ...]
    error: str | None = None


def _run(repo: Path, args: list[str], *, env: dict[str, str] | None = None,
         input_text: str | None = None) -> tuple[int, bytes, float]:
    started = time.monotonic()
    input_bytes = input_text.encode("utf-8") if isinstance(input_text, str) else input_text
    p = subprocess.run(args, cwd=repo, input=input_bytes, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, env=env, check=False)
    return p.returncode, p.stdout, time.monotonic() - started


def _tree_oid(repo: Path, commit: str, path: str) -> str | None:
    code, out, _ = _run(repo, ["git", "ls-tree", "-r", commit, "--", path])
    if code != 0:
        return None
    for line in out.decode("utf-8", "replace").splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and fields[1] == "blob" and fields[3] == path:
            return fields[2]
    return None


def _present(repo: Path, oid: str) -> bool:
    env = os.environ.copy()
    env["GIT_NO_LAZY_FETCH"] = "1"
    code, _, _ = _run(repo, ["git", "cat-file", "-e", oid + "^{blob}"], env=env)
    return code == 0


def ensure_required_blob(repo: Path, commit: str, path: str, *,
                         allow_unfiltered_fallback: bool = False,
                         max_bytes: int = 64 * 1024 * 1024,
                         resource_slots=None) -> BlobHydration:
    """Resolve and boundedly hydrate one exact commit:path blob.

    Existence checks disable lazy fetch. Level 1 uses the promisor batch demand;
    level 2 explicitly fetches the single required revision. The optional level
    4 fallback is opt-in and remains revision-scoped; it is never the default.
    """
    oid = _tree_oid(repo, commit, path)
    if not oid:
        return BlobHydration(commit, path, None, False, False, False, None, 0, (), "TREE_ENTRY_ABSENT")
    before = _present(repo, oid)
    if before:
        return BlobHydration(commit, path, oid, True, True, True, 0, 0, ())

    attempts: list[dict] = []
    env = os.environ.copy()
    env.pop("GIT_NO_LAZY_FETCH", None)
    # Level 1: ask the configured promisor remote for precisely this object.
    slot = resource_slots.held("git_network") if resource_slots is not None else nullcontext()
    with slot:
        code, out, duration = _run(repo, ["git", "cat-file", "--batch"], env=env,
                                   input_text=oid + "\n")
    attempts.append({"level": 1, "command": "git cat-file --batch <blob_oid>",
                     "returncode": code, "duration_seconds": duration,
                     "output_bytes": len(out)})
    if code == 0 and _present(repo, oid):
        return BlobHydration(commit, path, oid, False, True, True, 1, len(out), tuple(attempts))

    # Level 2: explicit revision-scoped fetch, followed by a no-lazy check.
    with (resource_slots.held("git_network") if resource_slots is not None else nullcontext()):
        code, out, duration = _run(repo, ["git", "fetch", "--no-tags", "origin", commit], env=env)
    attempts.append({"level": 2, "command": f"git fetch --no-tags origin {commit}",
                     "returncode": code, "duration_seconds": duration,
                     "output_bytes": len(out)})
    if code == 0 and _present(repo, oid):
        return BlobHydration(commit, path, oid, False, True, True, 2, 0, tuple(attempts))

    # Level 4 is deliberately disabled unless the caller explicitly opts in.
    if allow_unfiltered_fallback:
        with (resource_slots.held("git_network") if resource_slots is not None else nullcontext()):
            code, out, duration = _run(repo, ["git", "fetch", "--no-tags", "--no-filter", "origin", commit], env=env)
        attempts.append({"level": 4, "command": f"git fetch --no-tags --no-filter origin {commit}",
                         "returncode": code, "duration_seconds": duration,
                         "output_bytes": len(out), "bounded_revision": commit,
                         "max_bytes": max_bytes})
        if code == 0 and _present(repo, oid):
            return BlobHydration(commit, path, oid, False, True, True, 4, 0, tuple(attempts))
    return BlobHydration(commit, path, oid, False, _present(repo, oid), False, None, 0,
                         tuple(attempts), "BLOB_NOT_HYDRATED")


def read_blob(repo: Path, oid: str, *, max_bytes: int = 64 * 1024 * 1024) -> bytes:
    if not _present(repo, oid):
        raise RuntimeError(f"missing local blob {oid}")
    code, out, _ = _run(repo, ["git", "cat-file", "blob", oid],
                        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    if code != 0:
        raise RuntimeError(out.decode("utf-8", "replace")[-1000:])
    if len(out) > max_bytes:
        raise RuntimeError(f"blob exceeds bounded read limit: {len(out)}")
    return out
