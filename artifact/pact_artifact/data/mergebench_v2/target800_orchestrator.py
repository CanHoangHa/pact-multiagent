"""Detached target800 extension runner for the current PACT replay pipeline."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .collection_autopilot import _run_lock, _write
from .target800 import freeze_target800, materialize_new_target800


def run(args: argparse.Namespace) -> int:
    output = Path(args.output_root).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with _run_lock(output / ".target800.lock", {"batch_id": "target_800_new_400"}):
        _write(output / "target800_status.json", {"state": "MATERIALIZING", "target": 800, "new_repositories": 400})
        materialization = materialize_new_target800(Path(args.selection), output, Path(args.git_root), Path(args.selection400))
        manifest = output / "replay_target800_new.json"
        command = [sys.executable, "-m", "pact_artifact.data.mergebench_v2.cli", "batch-replay",
                   "--manifest", str(manifest), "--output-root", str(output / "replay"),
                   "--git-root", str(Path(args.git_root).resolve()), "--worktree-root", str(Path(args.worktree_root).resolve()),
                   "--max-merges", "100", "--timeout-seconds", "300", "--source-parquet", str(Path(args.source_parquet).resolve()),
                   "--max-logical-workers", "4", "--max-active-repositories", "2",
                   "--max-git-network-slots", "2", "--max-heavy-filesystem-slots", "1"]
        _write(output / "target800_status.json", {"state": "REPLAYING", "materialization": materialization,
                                                     "replay_command": command})
        with (output / "target800_orchestrator.log").open("a", encoding="utf-8") as log:
            log.write("START_REPLAY " + json.dumps(command) + "\n")
            log.flush()
            completed = subprocess.run(command, cwd=Path(args.artifact_root).resolve(), stdout=log, stderr=subprocess.STDOUT, check=False)
        result = output / "replay" / "batch_result.json"
        if not result.exists():
            _write(output / "target800_status.json", {"state": "HARD_STOP", "returncode": completed.returncode,
                                                         "reason": "replay_result_missing", "materialization": materialization})
            return completed.returncode or 1
        freeze_hash = freeze_target800(Path(args.target400_freeze), output, Path(args.selection), result,
                                       output / "target800_new_materialization.json")
        _write(output / "target800_status.json", {"state": "FROZEN", "returncode": completed.returncode,
                                                     "freeze_hash": freeze_hash, "materialization": materialization})
        return completed.returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    for name in ("selection", "selection400", "output-root", "artifact-root", "git-root", "worktree-root", "source-parquet", "target400-freeze"):
        parser.add_argument("--" + name, required=True)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
