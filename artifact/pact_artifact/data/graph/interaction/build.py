"""Prepared CLI for the bounded graph smoke/build; intentionally not executed here."""
from __future__ import annotations

import argparse
from pathlib import Path

from .model import GraphBuilder


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build Interaction Graph v1 from hydrated repositories")
    parser.add_argument("--repositories", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, default=Path("interaction_graph_v1"))
    parser.add_argument("--mode", choices=("smoke", "bounded-64"), required=True)
    args = parser.parse_args(argv)
    raise SystemExit("Preparation-only command: execution requires explicit authorization and hydrated repositories")


if __name__ == "__main__":
    main()
