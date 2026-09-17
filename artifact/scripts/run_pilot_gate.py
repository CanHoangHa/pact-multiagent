"""Compatibility entry point for the canonical confirmatory pilot gate."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.data.confirmatory.pilot_gate import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
