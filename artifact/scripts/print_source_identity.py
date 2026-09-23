"""Print the commit and tracked-tree identity used for a Docker build."""

from __future__ import annotations

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_ROOT = REPO_ROOT / "artifact"
if str(ARTIFACT_ROOT) not in sys.path:
    sys.path.insert(0, str(ARTIFACT_ROOT))

from pact_artifact.coordination.source_identity import execution_revision, tracked_tree_sha256


def main() -> int:
    print(
        json.dumps(
            {
                "execution_revision": execution_revision(REPO_ROOT),
                "repo_tree_sha256": tracked_tree_sha256(REPO_ROOT),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
