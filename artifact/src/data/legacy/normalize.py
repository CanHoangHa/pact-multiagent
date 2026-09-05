"""Stable normalization entry point.

Python's ``TarInfo`` objects have no natural ordering.  The v1 Merge-Bench reader
sorts archive members for deterministic output, so define that ordering locally
before loading the orchestrator.
"""

from __future__ import annotations

import tarfile


def _tarinfo_by_name(left: tarfile.TarInfo, right: tarfile.TarInfo) -> bool:
    return left.name < right.name


tarfile.TarInfo.__lt__ = _tarinfo_by_name  # type: ignore[attr-defined]

from ..pipeline.normalize_all import main  # noqa: E402


if __name__ == "__main__":
    main()
