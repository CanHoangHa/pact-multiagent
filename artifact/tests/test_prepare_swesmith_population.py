from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pact_artifact.data.sources.swesmith import prepare_population as module


def _write(path: Path, rows: list[dict]) -> Path:
    pq.write_table(pa.Table.from_pylist(rows), path, row_group_size=1)
    return path


def _inputs(root: Path) -> dict:
    repositories = root / "repos"
    checkout = repositories / "owner___project"
    (checkout / ".git").mkdir(parents=True)
    curated = _write(
        root / "curated.parquet",
        [
            {
                "instance_id": "task-1",
                "repository_id": "owner/project",
                "base_commit_short": "a" * 8,
                "eligible": True,
                "target_files": ["src/a.py"],
                "fail_to_pass": ["tests/test_a.py::test_a"],
            },
            {
                "instance_id": "task-2",
                "repository_id": "bad/project",
                "base_commit_short": "b" * 8,
                "eligible": True,
                "target_files": ["src/b.py"],
                "fail_to_pass": ["tests/test_b.py::test_b"],
            },
        ],
    )
    resolutions = _write(
        root / "resolutions.parquet",
        [
            {
                "repository_id": "owner/project",
                "local_path": checkout.as_posix(),
                "short_commit": "a" * 8,
                "full_commit": "a" * 40,
                "status": "resolved_and_checked_out",
                "clone_url": "https://example.invalid/owner/project.git",
                "clone_version": "fixture/v1",
                "error": None,
            },
            {
                "repository_id": "bad/project",
                "local_path": (repositories / "bad___project").as_posix(),
                "short_commit": "b" * 8,
                "full_commit": None,
                "status": "failed",
                "clone_url": "https://example.invalid/bad/project.git",
                "clone_version": "fixture/v1",
                "error": "commit not found",
            },
        ],
    )
    return {
        "curated_path": curated,
        "resolutions_path": resolutions,
        "repositories_root": repositories,
        "strict_tasks_path": root / "tasks.parquet",
        "size_evidence_path": root / "size.parquet",
        "manifest_path": root / "manifest.json",
        "expected_successful_repositories": 1,
    }


def test_prepare_population_emits_strict_tasks_and_size_evidence(
    tmp_path, monkeypatch
):
    inputs = _inputs(tmp_path)

    def fake_git(arguments, *, cwd):
        del cwd
        if arguments[:2] == ["rev-parse", "HEAD"]:
            return "a" * 40
        return "README.md\nsrc/a.py\ntests/test_a.py"

    monkeypatch.setattr(module, "_git", fake_git)
    manifest = module.prepare_population(**inputs)

    assert manifest["status"] == "PASS"
    assert manifest["population"]["strict_repositories"] == 1
    assert manifest["population"]["strict_tasks"] == 1
    assert manifest["population"]["excluded_repositories"][0][
        "repository_id"
    ] == "bad/project"
    task = pq.read_table(inputs["strict_tasks_path"]).to_pylist()[0]
    assert task["base_commit_full"] == "a" * 40
    assert task["git_history_available"] is True
    size = pq.read_table(inputs["size_evidence_path"]).to_pylist()[0]
    assert size["source_file_count"] == 2
    assert size["total_tracked_file_count"] == 3
    assert json.loads(inputs["manifest_path"].read_text())["status"] == "PASS"


def test_manifest_paths_are_artifact_relative_for_project_outputs():
    path = module.ARTIFACT_ROOT / "data" / "curated" / "tasks.parquet"

    assert module._manifest_path(path) == "data/curated/tasks.parquet"


def test_prepare_population_rejects_short_full_commit_mismatch(
    tmp_path, monkeypatch
):
    inputs = _inputs(tmp_path)
    rows = pq.read_table(inputs["resolutions_path"]).to_pylist()
    rows[0]["full_commit"] = "c" * 40
    _write(inputs["resolutions_path"], rows)
    monkeypatch.setattr(module, "_git", lambda *args, **kwargs: "c" * 40)

    with pytest.raises(module.PopulationPreparationError, match="short/full"):
        module.prepare_population(**inputs)


def test_prepare_population_refuses_overwrite(tmp_path):
    inputs = _inputs(tmp_path)
    inputs["strict_tasks_path"].write_text("existing", encoding="utf-8")

    with pytest.raises(module.PopulationPreparationError, match="refusing to overwrite"):
        module.prepare_population(**inputs)
