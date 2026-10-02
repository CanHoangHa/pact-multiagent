from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]


def _load():
    path = ROOT / "reproduce/finalize_replication_package.py"
    spec = importlib.util.spec_from_file_location("finalize_replication_package", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_final_lock_binds_source_and_removes_proposal_blockers() -> None:
    module = _load()
    proposed = {
        "schema": "pact.replication-package-lock/v1",
        "status": "PROPOSED",
        "submission_source": {"planned_final_tag": "submission-v1"},
        "unresolved_blockers": ["source freeze"],
        "families": [],
    }

    locked = module._final_lock(
        proposed,
        commit="a" * 40,
        tree_sha256="b" * 64,
        archive_path="source/submission.zip",
        archive_sha256="c" * 64,
        package_version="rc1",
    )

    assert locked["status"] == "LOCKED"
    assert locked["package_version"] == "rc1"
    assert locked["submission_source"] == {
        "commit": "a" * 40,
        "tree_sha256": "b" * 64,
        "status": "LOCKED",
        "source_archive_path": "source/submission.zip",
        "source_archive_sha256": "c" * 64,
        "planned_final_tag": "submission-v1",
    }
    assert "unresolved_blockers" not in locked
    assert proposed["status"] == "PROPOSED"
    assert proposed["unresolved_blockers"] == ["source freeze"]


@pytest.mark.parametrize("value", ["", "../escape", "/absolute", "a\\b", "a/./b"])
def test_relative_rejects_unsafe_package_paths(value: str) -> None:
    module = _load()
    with pytest.raises(ValueError, match="unsafe package path"):
        module._relative(value)
