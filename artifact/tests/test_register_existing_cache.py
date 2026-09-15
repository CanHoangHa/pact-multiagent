from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pact_artifact.interaction_graph.cache import register_existing as module
from pact_artifact.interaction_graph.common.io_utils import population_hash


def _write(path: Path, rows: list[dict]) -> Path:
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def _inputs(root: Path) -> dict:
    repositories = root / "repos"
    checkout = repositories / "owner___project"
    (checkout / ".git").mkdir(parents=True)
    selected = _write(
        root / "selected.parquet",
        [{"repository_id": "owner/project", "base_commit_full": "a" * 40}],
    )
    resolutions = _write(
        root / "resolutions.parquet",
        [
            {
                "repository_id": "owner/project",
                "full_commit": "a" * 40,
                "status": "resolved_and_checked_out",
            }
        ],
    )
    return {
        "selected_path": selected,
        "resolutions_path": resolutions,
        "repositories_root": repositories,
        "output_root": root / "out",
        "expected_repositories": 1,
        "expected_population_hash": population_hash(["owner/project"]),
    }


def test_register_existing_emits_runner_compatible_manifest(tmp_path, monkeypatch):
    inputs = _inputs(tmp_path)

    def fake_git(arguments, *, cwd):
        del cwd
        if arguments[0] == "rev-parse":
            return "a" * 40
        return "a" * 40

    monkeypatch.setattr(module, "run_git", fake_git)
    summary = module.register_existing(**inputs)

    assert summary["status"] == "PASS"
    assert summary["cache_reused"] == 1
    row = pq.read_table(inputs["output_root"] / "cache_manifest.parquet").to_pylist()[0]
    assert row["verification_status"] == "PASS"
    assert row["population_hash"] == inputs["expected_population_hash"]
    assert row["head_commit"] == "a" * 40


def test_register_existing_rejects_population_hash_mismatch(tmp_path):
    inputs = _inputs(tmp_path)
    inputs["expected_population_hash"] = "0" * 64

    with pytest.raises(module.ExistingCacheError, match="population hash mismatch"):
        module.register_existing(**inputs)


def test_register_existing_refuses_overwrite(tmp_path):
    inputs = _inputs(tmp_path)
    inputs["output_root"].mkdir()
    (inputs["output_root"] / "cache_summary.json").write_text("{}")

    with pytest.raises(module.ExistingCacheError, match="refusing to overwrite"):
        module.register_existing(**inputs)
