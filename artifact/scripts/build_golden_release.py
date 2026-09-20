"""Create the repeatable, non-confirmatory active-v5 golden release."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.golden import create_golden_release  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-root",
        default=str(ROOT / "artifact" / "configs" / "golden_active_v5"),
    )
    args = parser.parse_args(argv)
    print(create_golden_release(args.output_root, repo_root=ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
