"""Detached repair runner for target400 UID-set omissions."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .collection_autopilot import _materialize_target200, _run_lock, _write
from .target400 import resolve_repair_manifest


def prepare_missing(selection200: Path, selection400: Path, old_result: Path,
                    old_materialization: Path, output: Path) -> Path:
    s200 = json.loads(selection200.read_text(encoding="utf-8"))["repositories"]
    s400 = json.loads(selection400.read_text(encoding="utf-8"))["repositories"]
    inherited = {r["repository_uid"] for r in s200}
    new = {r["repository_uid"] for r in s400 if r["repository_uid"] not in inherited}
    result = json.loads(old_result.read_text(encoding="utf-8"))
    accounted = {r["repository_uid"] for r in result.get("repositories", []) if r.get("artifact_valid")}
    materialization = json.loads(old_materialization.read_text(encoding="utf-8"))
    accounted |= {r.get("uid") for r in materialization.get("failures", [])}
    missing = [r for r in s400 if r["repository_uid"] in new - accounted]
    if len(missing) != 73:
        raise ValueError(f"expected 73 missing target400 UIDs, found {len(missing)}")
    output.mkdir(parents=True, exist_ok=True)
    path = output / "target400_missing_selection.json"
    path.write_text(json.dumps({"repositories": missing}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def run(args: argparse.Namespace) -> int:
    root = Path(args.output_root).resolve()
    with _run_lock(root / ".target400_uid_repair.lock", {"batch_id": "target_400_uid_repair"}):
        _write(root / "repair_status.json", {"state": "MATERIALIZING", "expected_missing": 73})
        selection = prepare_missing(Path(args.selection200), Path(args.selection400),
                                    Path(args.old_result), Path(args.old_materialization), root)
        materialization = _materialize_target200(
            selection, root / "target400_missing_materialization.json",
            root / "replay_target400_missing.json", Path(args.git_root))
        manifest = resolve_repair_manifest(root)
        value = json.loads(manifest.read_text(encoding="utf-8"))
        value["batch_id"] = "selection_v1_target_400_uid_repair_windows_native_20260911"
        manifest.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        _write(root / "repair_status.json", {"state": "REPLAYING", "materialization": materialization})
        artifact_root = Path(args.artifact_root).resolve()
        source_parquet = Path(args.source_parquet).resolve()
        command = [sys.executable, "-m", "pact_artifact.data.mergebench_v2.cli", "batch-replay",
                   "--manifest", str(manifest), "--output-root", str((root / "replay").resolve()),
                   "--git-root", args.git_root, "--worktree-root", args.worktree_root,
                   "--max-merges", "100", "--timeout-seconds", "300",
                   "--source-parquet", str(source_parquet), "--max-logical-workers", "4",
                   "--max-active-repositories", "2", "--max-git-network-slots", "2",
                   "--max-heavy-filesystem-slots", "1"]
        started_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        launch = {"REPLAY_LAUNCH_COMMAND": command, "REPLAY_CWD": str(artifact_root),
                  "REPLAY_STARTED_AT": started_at, "stdout_stderr_log": str(root / "repair.log")}
        with (root / "repair.log").open("a", encoding="utf-8") as log:
            log.write("START_REPLAY " + json.dumps(command) + "\n"); log.flush()
            process = subprocess.Popen(command, cwd=artifact_root, stdout=log, stderr=subprocess.STDOUT)
            launch["REPLAY_PID"] = process.pid
            _write(root / "replay_launch.json", launch)
            completed = process.wait()
        launch["REPLAY_EXIT_CODE"] = completed
        _write(root / "replay_launch.json", launch)
        _write(root / "repair_status.json", {"state": "COMPLETE", "returncode": completed.returncode,
                                              "materialization": materialization})
        return completed.returncode


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("output_root", "selection200", "selection400", "old_result", "old_materialization",
                 "artifact_root", "git_root", "worktree_root", "source_parquet"):
        p.add_argument("--" + name.replace("_", "-"), required=True)
    raise SystemExit(run(p.parse_args()))
