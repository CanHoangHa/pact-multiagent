#!/usr/bin/env python3
"""Compatibility entry point for :mod:`artifact.src.pilot.adapters.swe_smith`."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__:
    from .adapters.swe_smith import *  # noqa: F401,F403
    from .adapters.swe_smith import main
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pilot.adapters.swe_smith import *  # type: ignore[no-redef]  # noqa: F401,F403
    from pilot.adapters.swe_smith import main


if __name__ == "__main__":
    raise SystemExit(main())
