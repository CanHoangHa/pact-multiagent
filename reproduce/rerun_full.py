#!/usr/bin/env python3
"""Dry-run or execute the immutable package full-rerun contract."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from rerun_contract import run_contract


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", required=True, type=Path)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    return run_contract(
        kind="full",
        package_root=args.package_root,
        source_root=args.source_root,
        output_root=args.output_root,
        report_path=args.report,
        execute=args.execute,
    )


if __name__ == "__main__":
    raise SystemExit(main())

