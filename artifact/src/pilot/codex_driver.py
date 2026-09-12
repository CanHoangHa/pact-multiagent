#!/usr/bin/env python3
"""Compatibility entry point for :mod:`artifact.src.pilot.drivers.codex`."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__:
    from .drivers.codex import *  # noqa: F401,F403
    from .drivers.codex import main
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pilot.drivers.codex import *  # type: ignore[no-redef]  # noqa: F401,F403
    from pilot.drivers.codex import main


if __name__ == "__main__":
    raise SystemExit(main())
