"""Process-level completion/freeze watcher for target400."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .target400 import freeze_target400


def run(args: argparse.Namespace) -> int:
    root = Path(args.output_root)
    result = root / "replay" / "batch_result.json"
    while not result.exists():
        time.sleep(30)
    value = json.loads(result.read_text(encoding="utf-8"))
    if value.get("status") not in {"BATCH_COMPLETE", "BATCH_PARTIAL"}:
        (root / "target400_final_status.json").write_text(json.dumps({"state": "HARD_STOP", "result_status": value.get("status")}) + "\n", encoding="utf-8")
        return 2
    digest = freeze_target400(Path(args.target200_freeze), root, Path(args.selection))
    (root / "target400_final_status.json").write_text(json.dumps({"state": "FROZEN", "freeze_hash": digest, "result_status": value.get("status")}, indent=2) + "\n", encoding="utf-8")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--target200-freeze", required=True)
    parser.add_argument("--selection", required=True)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
