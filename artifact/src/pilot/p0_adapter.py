#!/usr/bin/env python3
"""Compatibility entry point for :mod:`artifact.src.pilot.adapters.local_git`."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__:
    from .adapters.local_git import *  # noqa: F401,F403
    from .adapters.local_git import main
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pilot.adapters.local_git import *  # type: ignore[no-redef]  # noqa: F401,F403
    from pilot.adapters.local_git import main


if __name__ == "__main__":
    raise SystemExit(main())
