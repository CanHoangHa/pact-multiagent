"""CLI wrapper for the candidate-v3 graph rebind builder."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.data.benchmark.concurrent_swe.rebind_manifest_graph import (  # noqa: E402
    main,
)


if __name__ == "__main__":
    raise SystemExit(main())
