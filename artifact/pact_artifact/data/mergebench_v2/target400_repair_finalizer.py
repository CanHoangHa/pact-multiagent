"""Process-level finalizer for the UID-set target400 repair."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .target400 import freeze_target400


def run(args: argparse.Namespace) -> int:
    root = Path(args.repair_root)
    result = Path(args.result) if args.result else root / "replay" / "batch_result.json"
    while True:
        if not result.exists():
            time.sleep(30)
            continue
        current = json.loads(result.read_text(encoding="utf-8"))
        if current.get("status") == "BATCH_RUNNING":
            time.sleep(30)
            continue
        break
    value = json.loads(result.read_text(encoding="utf-8"))
    if value.get("status") not in {"BATCH_COMPLETE", "BATCH_PARTIAL"}:
        (root / "repair_final_status.json").write_text(json.dumps({"state": "HARD_STOP", "result_status": value.get("status")}) + "\n", encoding="utf-8")
        return 2
    digest = freeze_target400(Path(args.target200_freeze), Path(args.target400_root), Path(args.selection400),
                              result, Path(args.materialization))
    freeze = json.loads((Path(args.target400_root) / "freeze" / "target_400_freeze.json").read_text(encoding="utf-8"))
    uids = [row["repository_uid"] for row in freeze["accounting"]]
    if len(uids) != 400 or len(set(uids)) != 400:
        raise RuntimeError("target400 freeze UID invariant failed")
    (root / "repair_final_status.json").write_text(json.dumps({"state": "FROZEN", "freeze_hash": digest}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--repair-root", required=True); p.add_argument("--target400-root", required=True)
    p.add_argument("--target200-freeze", required=True); p.add_argument("--selection400", required=True)
    p.add_argument("--result", required=False); p.add_argument("--materialization", required=True)
    raise SystemExit(run(p.parse_args()))
