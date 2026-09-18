"""Evaluate a registered, method-blinded pilot before confirmatory execution."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.pilot_gate import load_pilot_gate, validate_blinded_pilot  # noqa: E402


def _read_json(path: str | Path) -> dict[str, object]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read JSON artifact at {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"JSON artifact at {path} must be an object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", required=True, help="method-blinded pilot summary")
    parser.add_argument("--config", default="artifact/configs/pilot_gate.yaml")
    parser.add_argument("--clean-reproduction", required=True)
    parser.add_argument("--output", required=True, help="immutable pilot gate report")
    args = parser.parse_args(argv)
    try:
        config = load_pilot_gate(args.config)
        summary_path = Path(args.summary)
        summary_bytes = summary_path.read_bytes()
        report = validate_blinded_pilot(
            json.loads(summary_bytes),
            config,
            clean_reproduction=_read_json(args.clean_reproduction),
            summary_sha256=hashlib.sha256(summary_bytes).hexdigest(),
        )
        destination = Path(args.output)
        if destination.exists():
            raise ValueError(f"refusing to overwrite immutable gate report at {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"pilot gate refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report["decision"], sort_keys=True))
    print(f"pilot gate -> {destination}")
    return 0 if report["decision"].get("status") == "PASS" else 3


if __name__ == "__main__":
    raise SystemExit(main())
