#!/usr/bin/env python3
"""Verify a proposed intake or immutable final PACT replication package."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.reproduction.package import EXIT_USAGE, verify_package  # noqa: E402


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def main(argv: list[str] | None = None) -> int:
    try:
        parser = _Parser(description=__doc__)
        parser.add_argument("--package-root", required=True, type=Path)
        parser.add_argument("--phase", choices=("intake", "final"), default="final")
        parser.add_argument("--report", type=Path)
        args = parser.parse_args(argv)
        report = verify_package(
            args.package_root,
            phase=args.phase,
            scan_rows=True,
        )
        payload = json.dumps(report.as_dict(), indent=2, sort_keys=True) + "\n"
        if args.report:
            report_path = args.report.resolve()
            package_path = args.package_root.resolve()
            if report_path == package_path or package_path in report_path.parents:
                raise ValueError("--report must be outside the immutable package root")
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(payload, encoding="utf-8", newline="\n")
        print(payload, end="")
        return report.exit_code
    except (OSError, ValueError) as exc:
        print(f"USAGE/ENVIRONMENT ERROR: {exc}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
