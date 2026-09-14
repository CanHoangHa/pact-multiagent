"""Target200 freeze and cumulative target400 collection helpers."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import statistics
from pathlib import Path
from typing import Any

from .collection_autopilot import _materialize_target200


def new_target400_rows(selection200: list[dict], selection400: list[dict]) -> list[dict]:
    """Return target400-only rows by UID, independent of manifest ordering."""
    inherited = {row["repository_uid"] for row in selection200}
    return [row for row in selection400 if row["repository_uid"] not in inherited]


def resolve_repair_manifest(output_root: Path) -> Path:
    """Resolve the repair manifest independently of subprocess cwd."""
    return Path(output_root).resolve() / "replay_target400_missing.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def materialize_new_target400(selection_path: Path, output_root: Path, git_root: Path,
                              inherited_selection_path: Path | None = None) -> dict:
    """Materialize only selection positions 200..399 using existing machinery."""
    selection = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    if inherited_selection_path is None:
        inherited_selection_path = Path(selection_path).with_name("target_200.json")
    inherited = json.loads(Path(inherited_selection_path).read_text(encoding="utf-8"))
    new_rows = new_target400_rows(inherited["repositories"], selection["repositories"])
    if len(new_rows) != 200:
        raise ValueError(f"target400 selection must contain 400 rows, got {len(selection['repositories'])}")
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    sliced = output_root / "target400_new_selection.json"
    sliced.write_text(json.dumps({"repositories": new_rows}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return _materialize_target200(
        sliced,
        output_root / "target400_new_materialization.json",
        output_root / "replay_target400_new.json",
        Path(git_root),
    )


def freeze_target200(target_root: Path, freeze_root: Path, selection_path: Path, materialization_path: Path) -> str:
    """Create a copy-only, checksum-addressed target200 freeze."""
    target_root, freeze_root = Path(target_root), Path(freeze_root)
    freeze_root.mkdir(parents=True, exist_ok=True)
    result_path = target_root / "batch_result.json"
    checkpoint_path = target_root / "batch_checkpoint.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    selection = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    materialization = json.loads(Path(materialization_path).read_text(encoding="utf-8"))
    if len(selection.get("repositories", [])) != 200:
        raise ValueError("target200 selection is not exactly 200 repositories")
    identity = result.get("run_identity", {})
    if checkpoint.get("semantic_config_hash") != identity.get("semantic_config_hash"):
        raise ValueError("target200 checkpoint/result semantic identity mismatch")
    by_uid = {row.get("repository_uid"): row for row in result.get("repositories", [])}
    failures = {row.get("uid"): row for row in materialization.get("failures", [])}
    accounting = []
    for index, row in enumerate(selection["repositories"]):
        uid = row["repository_uid"]
        entry = by_uid.get(uid)
        if entry:
            status = entry.get("status")
            artifact_path = entry.get("result_path")
            reason = entry.get("error")
        elif uid in failures:
            status = "MATERIALIZATION_FAILURE"
            artifact_path = None
            reason = failures[uid].get("clone_output") or failures[uid].get("error")
        else:
            raise ValueError(f"target200 repository lacks accounting: {uid}")
        accounting.append({"selection_index": index, "repository": row["repository"],
                           "repository_uid": uid, "partition_id": row.get("partition_id"),
                           "status": status, "artifact_path": artifact_path, "failure_reason": reason})
    copied = []
    for source in (selection_path, materialization_path, result_path, checkpoint_path):
        destination = freeze_root / Path(source).name
        shutil.copy2(source, destination)
        copied.append({"path": destination.name, "sha256": sha256_file(destination)})
    freeze = {
        "freeze_schema": "pact.mergebench-v2-target-freeze/1", "target": 200,
        "selection_manifest_sha256": sha256_file(selection_path),
        "candidate_frame_sha256": identity.get("candidate_frame_sha256"),
        "semantic_config_hash": identity.get("semantic_config_hash"),
        "effective_config_hash": identity.get("effective_config_hash"),
        "pipeline_version": identity.get("pipeline_version"), "schema_version": identity.get("schema_version"),
        "primary_repository_count": 200, "accounting": accounting,
        "batch_counts": result.get("counts", {}), "files": copied,
    }
    payload = json.dumps(freeze, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (freeze_root / "target_200_freeze.json").write_text(payload, encoding="utf-8")
    freeze_hash = sha256_file(freeze_root / "target_200_freeze.json")
    (freeze_root / "FREEZE_SHA256").write_text(freeze_hash + "\n", encoding="ascii")
    return freeze_hash


def seed_target400_accounting(target200_freeze: Path, target400_root: Path, target400_selection: Path) -> Path:
    """Persist the first 200 primary outcomes as immutable cumulative seed."""
    freeze = json.loads((Path(target200_freeze) / "target_200_freeze.json").read_text(encoding="utf-8"))
    selection = json.loads(Path(target400_selection).read_text(encoding="utf-8"))
    if len(freeze.get("accounting", [])) != 200 or len(selection.get("repositories", [])) != 400:
        raise ValueError("target200/target400 accounting seed cardinality mismatch")
    target400_ids = {row["repository_uid"] for row in selection["repositories"]}
    accounting = list(freeze["accounting"])
    if len({row["repository_uid"] for row in accounting} & target400_ids) != 200:
        raise ValueError("target400 selection does not contain target200 freeze")
    value = {"schema": "pact.mergebench-v2-target400-inherited-accounting/1",
             "source_freeze": str(target200_freeze), "source_freeze_hash": (Path(target200_freeze) / "FREEZE_SHA256").read_text().strip(),
             "semantic_config_hash": freeze.get("semantic_config_hash"), "pipeline_version": freeze.get("pipeline_version"),
             "schema_version": freeze.get("schema_version"), "inherited_primary_count": 200, "accounting": accounting}
    destination = Path(target400_root) / "target400_inherited_accounting.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return destination


def raw_case_stats(artifact_paths: list[Path]) -> dict[str, Any]:
    counts = []
    for path in artifact_paths:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        counts.append((value.get("repository"), int(value.get("conflict_blocks", 0) or 0)))
    nonzero = [count for _, count in counts if count > 0]
    ordered = sorted(counts, key=lambda item: (-item[1], item[0] or ""))
    total = sum(count for _, count in counts)
    return {"raw_cases": total, "repos_with_cases": sum(count > 0 for _, count in counts),
            "repos_with_zero_cases": sum(count == 0 for _, count in counts),
            "min_nonzero": min(nonzero) if nonzero else 0,
            "median_nonzero": statistics.median(nonzero) if nonzero else 0,
            "mean_nonzero": statistics.mean(nonzero) if nonzero else 0,
            "max_cases": max(nonzero) if nonzero else 0,
            "top10": ordered[:10]}


def freeze_target400(target200_freeze: Path, target400_root: Path, selection_path: Path,
                     additional_result_path: Path | None = None,
                     additional_materialization_path: Path | None = None) -> str:
    """Freeze cumulative target400 from immutable target200 plus new-run output."""
    root = Path(target400_root)
    inherited = json.loads((Path(target200_freeze) / "target_200_freeze.json").read_text(encoding="utf-8"))
    selection = json.loads(Path(selection_path).read_text(encoding="utf-8"))
    materialization = json.loads((root / "target400_new_materialization.json").read_text(encoding="utf-8"))
    result = json.loads((root / "replay" / "batch_result.json").read_text(encoding="utf-8"))
    if len(selection.get("repositories", [])) != 400:
        raise ValueError("target400 selection must contain 400 repositories")
    old = {row["repository_uid"]: row for row in inherited["accounting"]}
    new_rows = [row for row in selection["repositories"] if row["repository_uid"] not in old]
    results = list(result.get("repositories", []))
    materialization_failures = list(materialization.get("failures", []))
    if additional_result_path is not None and Path(additional_result_path).exists():
        results.extend(json.loads(Path(additional_result_path).read_text(encoding="utf-8")).get("repositories", []))
    if additional_materialization_path is not None and Path(additional_materialization_path).exists():
        materialization_failures.extend(json.loads(Path(additional_materialization_path).read_text(encoding="utf-8")).get("failures", []))
    new_results = {row.get("repository_uid"): row for row in results}
    materialization_failures = {row.get("uid"): row for row in materialization_failures}
    accounting = list(inherited["accounting"])
    for index, row in enumerate(new_rows, 200):
        uid = row["repository_uid"]
        entry = new_results.get(uid)
        if entry:
            status = entry.get("status"); artifact_path = entry.get("result_path"); reason = entry.get("error")
        elif uid in materialization_failures:
            status = "MATERIALIZATION_FAILURE"; artifact_path = None
            reason = materialization_failures[uid].get("clone_output")
        else:
            raise ValueError(f"target400 repository lacks accounting: {uid}")
        accounting.append({"selection_index": index, "repository": row["repository"], "repository_uid": uid,
                           "partition_id": row.get("partition_id"), "status": status,
                           "artifact_path": artifact_path, "failure_reason": reason})
    freeze = {"freeze_schema": "pact.mergebench-v2-target-freeze/1", "target": 400,
              "selection_manifest_sha256": sha256_file(selection_path),
              "candidate_frame_sha256": "89a9fc01478afbb1470d9103fd40e92582e1bf06c5213adf7e5bb5d6cdf65e87",
              "semantic_config_hash": inherited.get("semantic_config_hash"),
              "pipeline_version": inherited.get("pipeline_version"), "schema_version": inherited.get("schema_version"),
              "primary_repository_count": 400, "inherited_from_target200": 200, "accounting": accounting,
              "new_batch_counts": result.get("counts", {}),
              "new_materialization": {"replayable": len(materialization.get("repositories", [])),
                                      "failures": len(materialization.get("failures", []))}}
    destination = root / "freeze"; destination.mkdir(parents=True, exist_ok=True)
    path = destination / "target_400_freeze.json"
    path.write_text(json.dumps(freeze, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    digest = sha256_file(path); (destination / "FREEZE_SHA256").write_text(digest + "\n", encoding="ascii")
    return digest
