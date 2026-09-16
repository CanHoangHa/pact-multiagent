"""Compile candidate inputs into pilot-only manifests for PACT and baselines."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from .compiler import compile_pilot


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--episodes", type=Path, required=True)
    parser.add_argument("--h-edges", type=Path, required=True)
    parser.add_argument("--interaction", type=Path, required=True)
    parser.add_argument(
        "--parameters",
        type=Path,
        default=Path("artifact/configs/parameters.yaml"),
    )
    parser.add_argument(
        "--protocol", type=Path, default=Path("docs/DATA_FLOW_FINAL.md")
    )
    parser.add_argument("--code-revision", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--shards", type=int, default=4)
    parser.add_argument("--allow-scaling-n64", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = compile_pilot(
            tasks_path=args.tasks,
            episodes_path=args.episodes,
            h_edges_path=args.h_edges,
            interaction_path=args.interaction,
            parameters_path=args.parameters,
            protocol_path=args.protocol,
            code_revision=args.code_revision,
            output_root=args.output_root,
            shards=args.shards,
            allow_scaling_n64=args.allow_scaling_n64,
        )
    except (ValueError, TypeError, OSError, json.JSONDecodeError) as exc:
        print(f"PILOT DATA GATE: FAIL: {exc}")
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
