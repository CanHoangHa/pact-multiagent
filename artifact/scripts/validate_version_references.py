"""Check operational documentation for stale workload-release references."""

from __future__ import annotations

import argparse
from pathlib import Path

CURRENT_GRAPH_RELEASE = "artifact/interaction_graph_v3/workload_revision_v3"
STALE_GRAPH_RELEASE = "artifact/interaction_graph_v2/workload_revision_v2"
OPERATIONAL_FILES = (
    Path("docs/HANDOFF.md"),
    Path("docs/PLAN.md"),
    Path("artifact/DATA.md"),
)
HISTORICAL_MARKERS = (
    "audit evidence",
    "blocked",
    "deferred",
    "frozen",
    "historical",
    "old g",
    "out of scope",
    "preserved",
)


def _is_historical_context(lines: list[str], index: int) -> bool:
    for neighbor in (index - 1, index, index + 1):
        if 0 <= neighbor < len(lines):
            text = lines[neighbor].lower()
            if any(marker in text for marker in HISTORICAL_MARKERS):
                return True
    return False


def validate(root: Path) -> list[str]:
    """Return deterministic findings for stale operational release pointers."""

    findings: list[str] = []
    current_seen = False
    for relative in OPERATIONAL_FILES:
        path = root / relative
        if not path.is_file():
            findings.append(f"{relative}: missing operational file")
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            if CURRENT_GRAPH_RELEASE in line:
                current_seen = True
            if STALE_GRAPH_RELEASE in line and not _is_historical_context(
                lines, number - 1
            ):
                findings.append(
                    f"{relative}:{number}: stale operational release pointer "
                    f"{STALE_GRAPH_RELEASE}"
                )
    if not current_seen:
        findings.append(
            f"operational docs do not reference current release {CURRENT_GRAPH_RELEASE}"
        )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    findings = validate(args.root)
    for finding in findings:
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
