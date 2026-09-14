"""Detached target400 extension runner; reuses the approved PACT pipeline."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .collection_autopilot import _run_lock, _write
from .target400 import materialize_new_target400


def run(args: argparse.Namespace) -> int:
    output = Path(args.output_root)
    output.mkdir(parents=True, exist_ok=True)
    with _run_lock(output / ".target400.lock", {"batch_id": "target_400_new_200"}):
        _write(output / "target400_status.json", {"state": "MATERIALIZING", "target": 400, "new_repositories": 200})
        materialization = materialize_new_target400(
            Path(args.selection), output, Path(args.git_root), Path(args.selection200))
        manifest = output / "replay_target400_new.json"
        value = json.loads(manifest.read_text(encoding="utf-8"))
        value["batch_id"] = "selection_v1_target_400_new_windows_native_20260911"
        value["selection_target"] = "target_400_new"
        manifest.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _write(output / "target400_status.json", {"state": "REPLAYING", "materialization": materialization})
        command = [sys.executable, "-m", "pact_artifact.data.mergebench_v2.cli", "batch-replay",
                   "--manifest", str(manifest), "--output-root", str(output / "replay"),
                   "--git-root", str(args.git_root), "--worktree-root", str(args.worktree_root),
                   "--max-merges", "100", "--timeout-seconds", "300",
                   "--source-parquet", str(args.source_parquet), "--max-logical-workers", "4",
                   "--max-active-repositories", "2", "--max-git-network-slots", "2",
                   "--max-heavy-filesystem-slots", "1"]
        log_path = output / "target400_orchestrator.log"
        with log_path.open("a", encoding="utf-8") as log:
            log.write("START_REPLAY " + json.dumps(command) + "\n")
            completed = subprocess.run(command, cwd=Path(args.artifact_root), stdout=log, stderr=subprocess.STDOUT, check=False)
        _write(output / "target400_status.json", {
            "state": "COMPLETE" if (output / "replay" / "batch_result.json").exists() else "INTERRUPTED",
            "returncode": completed.returncode, "materialization": materialization,
        })
        return completed.returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--selection", required=True)
    parser.add_argument("--selection200", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--artifact-root", required=True)
    parser.add_argument("--git-root", required=True)
    parser.add_argument("--worktree-root", required=True)
    parser.add_argument("--source-parquet", required=True)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
