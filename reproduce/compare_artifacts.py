#!/usr/bin/env python3
"""Compare a reproduced JSON/CSV artifact under the frozen policy."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.reproduction.comparison import compare_csv, compare_json  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", required=True, type=Path)
    parser.add_argument("--actual", required=True, type=Path)
    parser.add_argument("--policy", type=Path, default=Path(__file__).with_name("comparison-policy-v1.json"))
    parser.add_argument("--kind", choices=("json", "csv"), required=True)
    parser.add_argument("--family-id")
    parser.add_argument("--shard")
    args = parser.parse_args(argv)
    try:
        policy = json.loads(args.policy.read_text(encoding="utf-8"))
        if args.kind == "json":
            result = compare_json(args.expected, args.actual, policy)
        else:
            if not args.family_id or not args.shard:
                parser.error("CSV comparison requires --family-id and --shard")
            result = compare_csv(
                args.expected,
                args.actual,
                policy,
                family_id=args.family_id,
                shard=args.shard,
            )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "INVALID", "error": str(exc)}, indent=2))
        return 2
    print(json.dumps({"status": "PASS" if result.equal else "FAIL", "differences": result.differences}, indent=2))
    return 0 if result.equal else 2


if __name__ == "__main__":
    raise SystemExit(main())
