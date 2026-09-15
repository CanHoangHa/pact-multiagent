"""Cumulative target800 extension using UID-set accounting."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .collection_autopilot import _materialize_target200


def new_target800_rows(selection400: list[dict], selection800: list[dict]) -> list[dict]:
    inherited = {row["repository_uid"] for row in selection400}
    return [row for row in selection800 if row["repository_uid"] not in inherited]


def materialize_new_target800(selection_path: Path, output_root: Path, git_root: Path,
                              inherited_selection_path: Path) -> dict:
    selection = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    inherited = json.loads(Path(inherited_selection_path).read_text(encoding="utf-8"))
    new_rows = new_target800_rows(inherited["repositories"], selection["repositories"])
    if len(selection.get("repositories", [])) != 800 or len(new_rows) != 400:
        raise ValueError("target800 extension must contain exactly 400 new UIDs")
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    selected_path = output_root / "target800_new_selection.json"
    selected_path.write_text(json.dumps({"repositories": new_rows}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return _materialize_target200(
        selected_path,
        output_root / "target800_new_materialization.json",
        output_root / "replay_target800_new.json",
        Path(git_root),
        target_label="target_800_new",
        batch_id="selection_v1_target_800_new_windows_native_20260911",
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def freeze_target800(target400_freeze: Path, target800_root: Path, selection_path: Path,
                     result_path: Path, materialization_path: Path) -> str:
    inherited = json.loads((Path(target400_freeze) / "target_400_freeze.json").read_text(encoding="utf-8"))
    selection = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    result = json.loads(Path(result_path).read_text(encoding="utf-8"))
    materialization = json.loads(Path(materialization_path).read_text(encoding="utf-8"))
    old = {row["repository_uid"]: row for row in inherited["accounting"]}
    if len(old) != 400 or len(selection.get("repositories", [])) != 800:
        raise ValueError("target800 inherited/selection cardinality mismatch")
    new_rows = [row for row in selection["repositories"] if row["repository_uid"] not in old]
    outcomes = {row.get("repository_uid"): row for row in result.get("repositories", [])}
    failures = {row.get("uid"): row for row in materialization.get("failures", [])}
    accounting = list(inherited["accounting"])
    for index, row in ((i, r) for i, r in enumerate(selection["repositories"]) if r["repository_uid"] not in old):
        uid = row["repository_uid"]
        entry = outcomes.get(uid)
        if entry:
            status, artifact_path, reason = entry.get("status"), entry.get("result_path"), entry.get("error")
        elif uid in failures:
            status, artifact_path, reason = "MATERIALIZATION_FAILURE", None, failures[uid].get("clone_output") or failures[uid].get("error")
        else:
            raise ValueError(f"target800 repository lacks accounting: {uid}")
        accounting.append({"selection_index": index, "repository": row["repository"], "repository_uid": uid,
                           "partition_id": row.get("partition_id"), "status": status,
                           "artifact_path": artifact_path, "failure_reason": reason})
    if len(accounting) != 800 or len({r["repository_uid"] for r in accounting}) != 800:
        raise ValueError("target800 accounting UID invariant failed")
    freeze_root = Path(target800_root) / "freeze"
    freeze_root.mkdir(parents=True, exist_ok=True)
    freeze = {"freeze_schema": "pact.mergebench-v2-target-freeze/1", "target": 800,
              "selection_manifest_sha256": sha256_file(selection_path),
              "candidate_frame_sha256": inherited.get("candidate_frame_sha256"),
              "semantic_config_hash": inherited.get("semantic_config_hash"),
              "pipeline_version": inherited.get("pipeline_version"), "schema_version": inherited.get("schema_version"),
              "primary_repository_count": 800, "inherited_from_target400": 400, "accounting": accounting,
              "new_batch_counts": result.get("counts", {}),
              "new_materialization": {"replayable": len(materialization.get("repositories", [])), "failures": len(failures)}}
    path = freeze_root / "target_800_freeze.json"
    path.write_text(json.dumps(freeze, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    digest = sha256_file(path)
    (freeze_root / "FREEZE_SHA256").write_text(digest + "\n", encoding="ascii")
    return digest
