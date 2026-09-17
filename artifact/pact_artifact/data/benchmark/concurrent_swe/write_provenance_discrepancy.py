"""Record stale construction Git provenance without rewriting historical artifacts."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any


def _git(repo_root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], cwd=repo_root, check=True, capture_output=True, text=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def write_provenance_discrepancy(
    historical_manifest: str | Path,
    destination: str | Path,
    repo_root: str | Path,
) -> dict[str, Any]:
    """Create a superseding report while preserving the historical input byte-for-byte."""

    source = Path(historical_manifest)
    output = Path(destination)
    raw = source.read_bytes()
    historical = json.loads(raw.decode("utf-8"))
    report = {
        "schema": "pact.construction-provenance-discrepancy/v1",
        "historical_artifact": {
            "path": source.as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
        },
        "historical": historical,
        "current_worktree": {
            "head": _git(Path(repo_root), "rev-parse", "HEAD"),
            "status_porcelain": _git(Path(repo_root), "status", "--short"),
        },
        "historical_artifact_modified": False,
        "statement": (
            "This report records a provenance discrepancy and intentionally does not "
            "rewrite the historical task-pool artifact."
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report
