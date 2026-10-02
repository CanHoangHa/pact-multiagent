#!/usr/bin/env python3
"""Compare a reproduced analysis tree with expected artifacts in a package."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from pact_artifact.reproduction.comparison import compare_json  # noqa: E402
from pact_artifact.reproduction.package import verify_package  # noqa: E402

from reproduce_analysis import _comparison_plan, _entries  # noqa: E402


def compare_reproduction_output(
    package_root: Path, actual_root: Path, policy_path: Path
) -> dict[str, Any]:
    entries = _entries(package_root)
    plan = _comparison_plan(package_root, actual_root, entries)
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    report: dict[str, Any] = {
        "schema": "pact.analysis-reproduction-comparison/v1",
        "status": "PASS",
        "comparisons": [],
    }
    for expected, actual in plan:
        if not actual.is_file():
            report["status"] = "FAIL"
            report["comparisons"].append(
                {
                    "expected": str(expected),
                    "actual": str(actual),
                    "differences": ["missing actual output"],
                }
            )
            continue
        result = compare_json(expected, actual, policy)
        if not result.equal:
            report["status"] = "FAIL"
        report["comparisons"].append(
            {
                "expected": str(expected),
                "actual": str(actual),
                "differences": result.differences,
            }
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", required=True, type=Path)
    parser.add_argument("--actual-root", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument(
        "--policy",
        type=Path,
        default=Path(__file__).with_name("comparison-policy-v1.json"),
    )
    args = parser.parse_args()
    package_root = args.package_root.resolve()
    actual_root = args.actual_root.resolve()
    verification = verify_package(package_root, phase="final", scan_rows=False)
    if verification.exit_code:
        print(json.dumps(verification.as_dict(), indent=2, sort_keys=True), file=sys.stderr)
        return verification.exit_code
    try:
        report = compare_reproduction_output(
            package_root, actual_root, args.policy.resolve()
        )
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 2
    args.report.resolve().parent.mkdir(parents=True, exist_ok=True)
    args.report.resolve().write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
