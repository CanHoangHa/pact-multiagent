"""Run the pre-registered repository-level paired analysis."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.analysis import (  # noqa: E402
    adjusted_robustness_model,
    analyze,
    read_episode_rows,
    write_summary,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="episode CSV")
    parser.add_argument(
        "--output",
        default="artifact/results/statistics/summary.json",
        help="statistics JSON",
    )
    parser.add_argument("--gamma", type=float, default=1.0)
    parser.add_argument("--bootstrap-samples", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument(
        "--allow-nonconfirmatory",
        action="store_true",
        help="smoke-test only; output remains labelled by evidence class",
    )
    parser.add_argument(
        "--adjusted-model",
        action="store_true",
        help="also fit PLAN 6.5's repository random-intercept robustness model",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        rows = read_episode_rows(args.input)
        summary = analyze(
            rows,
            gamma=args.gamma,
            bootstrap_samples=args.bootstrap_samples,
            seed=args.seed,
            allow_nonconfirmatory=args.allow_nonconfirmatory,
        )
        summary["input_files"] = [
            {
                "path": str(Path(path).resolve()),
                "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            }
            for path in args.input
        ]
        if args.adjusted_model:
            summary["adjusted_robustness_model"] = adjusted_robustness_model(
                rows, gamma=args.gamma
            )
    except (RuntimeError, ValueError) as error:
        print(f"analysis refused: {error}", file=sys.stderr)
        return 2
    destination = write_summary(summary, args.output)
    print(json.dumps(summary["primary"], indent=2, sort_keys=True))
    print(f"statistics -> {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
