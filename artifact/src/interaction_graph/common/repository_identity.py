from __future__ import annotations

import re
from pathlib import Path


def canonical_repository(value: str) -> str:
    """Return the stable owner/repository form used by frozen manifests."""
    value = str(value).strip()
    value = re.sub(r"^https?://github\.com/", "", value, flags=re.I)
    value = value.removesuffix(".git").strip("/")
    parts = value.split("/")
    if len(parts) != 2 or not all(parts):
        raise ValueError(f"invalid GitHub repository identity: {value!r}")
    return "/".join(parts)


def cache_path(cache_root: Path, repository: str) -> Path:
    canonical = canonical_repository(repository)
    return cache_root / (canonical.replace("/", "__") + ".git")
