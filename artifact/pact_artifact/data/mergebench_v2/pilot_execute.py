"""Execute the bounded offline enrichment pilot over persisted replay data."""

from __future__ import annotations

import json
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from .pilot_bridge import iter_top_level_array_objects
from .pilot_enrichment import (
    build_file_resource,
    build_history_row,
    build_python_resources,
    classify_raw_case_integrity,
    collect_history,
    coverage_status,
    iter_merge_episodes,
    parser_capabilities,
)
from .pilot_prepare import build_enrichment_manifest, select_pilot_cases


def _write(stream, row: dict[str, Any]) -> None:
    stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _discover_tests(repo_path: Path | None, revision: str | None) -> dict[str, Any]:
    if not repo_path or not repo_path.is_dir():
        return {"status": "NOT_RUN", "reason": "local_git_checkout_unavailable", "test_file_count": 0}
    command = ["git", "-C", str(repo_path), "ls-tree", "-r", "--name-only", revision or "HEAD"]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
    if completed.returncode != 0:
        return {"status": "FAILED", "reason": completed.stderr[-500:], "test_file_count": 0}
    paths = [line for line in completed.stdout.splitlines() if "/test" in f"/{line.lower()}" or line.lower().startswith("test")]
    return {"status": "COMPLETE", "test_file_count": len(paths), "test_paths": sorted(paths)[:500]}


def run_pilot(raw_cases_path: Path, cohort_path: Path, output_dir: Path, *, git_root: Path | None = None) -> dict[str, Any]:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    cohort = json.loads(Path(cohort_path).read_text(encoding="utf-8"))
    selected_path = output_dir / "pilot_case_selection.jsonl"
    selection_report = select_pilot_cases(Path(raw_cases_path), cohort, selected_path)
    selected_by_artifact: dict[str, dict[tuple[str, str, str, int], dict[str, Any]]] = defaultdict(dict)
    cohort_uids = {str(row["repository_uid"]): row for row in cohort.get("repositories", [])}
    with selected_path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                selected_by_artifact[str(row["source_artifact_path"])][(
                    str(row["repository_uid"]), str(row.get("merge_commit", "")),
                    str(row.get("conflicted_file", "")), int(row.get("block_index", 0) or 0),
                )] = row

    names = (
        "case_enrichment", "history_n50", "cochange_features", "resources",
        "test_discovery", "coverage_evidence", "historical_replay_episodes",
        "quality_and_integrity_audit",
    )
    streams = {name: (output_dir / f"{name}.jsonl").open("w", encoding="utf-8", newline="\n") for name in names}
    episode_artifacts: set[tuple[str, str]] = set()
    processed_cases = 0
    valid_cases = 0
    try:
        for artifact_name, wanted in sorted(selected_by_artifact.items()):
            artifact = Path(artifact_name)
            inferred_uid = next(iter({uid for uid, *_ in wanted}), "") if len({uid for uid, *_ in wanted}) == 1 else ""
            if not artifact.is_file():
                for row in wanted.values():
                    _write(streams["quality_and_integrity_audit"], {"raw_case_id": row.get("raw_case_id"), "status": "UNCERTAIN", "reason": "source_artifact_missing"})
                continue
            for block in iter_top_level_array_objects(artifact, "blocks"):
                uid = str(block.get("repository_uid", "")) or inferred_uid
                key = (uid, str(block.get("merge_commit", "")), str(block.get("conflicted_file", "")), int(block.get("block_index", 0) or 0))
                selected = wanted.get(key)
                if selected is None:
                    continue
                processed_cases += 1
                raw = dict(block)
                raw.setdefault("repository_uid", uid)
                integrity = classify_raw_case_integrity(raw)
                if integrity["status"] == "VALID":
                    valid_cases += 1
                base = {**selected, "integrity_status": integrity["status"], "integrity_reason": integrity["reason"]}
                _write(streams["case_enrichment"], base)
                _write(streams["quality_and_integrity_audit"], {"raw_case_id": selected.get("raw_case_id"), **integrity})

                language = str(raw.get("language", "")).lower()
                cutoff = raw.get("cutoff_commit")
                repo_path = (Path(git_root) / uid) if git_root else None
                if integrity["status"] == "VALID":
                    if repo_path and repo_path.is_dir() and cutoff:
                        history, cochange = collect_history(repo_path, str(cutoff), str(selected.get("raw_case_id", "")), limit=50, cutoff_timestamp=str(raw.get("cutoff_timestamp", "") or ""))
                    else:
                        history = build_history_row(str(selected.get("raw_case_id", "")), str(cutoff or ""), [], [], history_requested=50, cutoff_timestamp=str(raw.get("cutoff_timestamp", "") or ""))
                        history["collection_status"] = "NOT_RUN_NO_LOCAL_CHECKOUT"
                        cochange = []
                    _write(streams["history_n50"], history)
                    for row in cochange:
                        _write(streams["cochange_features"], row)
                    if language == "python":
                        resources = build_python_resources(uid, str(cutoff or ""), str(raw.get("conflicted_file", "")), str(raw.get("resolved_content", "")))
                    else:
                        resources = [build_file_resource(uid, str(cutoff or ""), str(raw.get("conflicted_file", "")), str(raw.get("resolved_content", "")), language)]
                    for row in resources:
                        _write(streams["resources"], row)
                else:
                    _write(streams["history_n50"], {"raw_case_id": selected.get("raw_case_id"), "status": "NOT_RUN_INVALID_RAW_CASE"})
                test_row = _discover_tests(repo_path, str(cutoff or "") if cutoff else None)
                _write(streams["test_discovery"], {"repository_uid": uid, "raw_case_id": selected.get("raw_case_id"), **test_row})
                _write(streams["coverage_evidence"], {"repository_uid": uid, "raw_case_id": selected.get("raw_case_id"), **coverage_status(None)})

            episode_artifacts.add((artifact_name, inferred_uid))

        for artifact_name, uid in sorted(episode_artifacts):
            artifact = Path(artifact_name)
            if artifact.is_file():
                for episode in iter_merge_episodes(artifact, uid):
                    _write(streams["historical_replay_episodes"], episode)
    finally:
        for stream in streams.values():
            stream.close()

    manifest = build_enrichment_manifest(str(cohort_path), list(cohort_uids), parser_capabilities())
    manifest["execution_status"] = "COMPLETE"
    manifest["selected_cases"] = processed_cases
    manifest["valid_cases"] = valid_cases
    stage_status = {
        "history_n50": "COMPLETE",
        "cochange_features": "COMPLETE",
        "static_ast_resources": "COMPLETE_CAPABILITY_GATED",
        "test_discovery": "COMPLETE",
        "coverage_evidence": "NOT_RUN",
        "historical_replay_episodes": "COMPLETE",
        "quality_and_integrity_audit": "COMPLETE",
    }
    for stage in manifest["stages"]:
        stage["status"] = stage_status[stage["stage"]]
    manifest["not_run_reason"] = {"coverage_evidence": "coverage execution is a separate controlled experiment"}
    (output_dir / "enrichment_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"selected_cases": selection_report["selected_cases"], "processed_cases": processed_cases, "valid_cases": valid_cases, "output_dir": str(output_dir), "parser_capabilities": parser_capabilities()}
