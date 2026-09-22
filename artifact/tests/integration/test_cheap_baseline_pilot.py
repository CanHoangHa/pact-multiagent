import json

import pytest

import pact_artifact.pact.cli.pilot as pilot_module
from pact_artifact.pact.cli.pilot import run_pilot


@pytest.mark.parametrize("method", ["no_coord", "fifo", "worktree"])
def test_cheap_baseline_pilot_writes_reproducible_run_artifacts(
    tmp_path, method: str
) -> None:
    run_dir = tmp_path / method

    run_pilot(method, run_dir, allow_dirty=True)

    expected_files = {
        "agent_outcomes.jsonl",
        "config.yaml",
        "diagnostics.json",
        "events.jsonl",
        "git_commit.txt",
        "manifest.json",
        "metadata.json",
        "metrics.json",
        "stdout.log",
        "verification.json",
    }
    assert expected_files <= {path.name for path in run_dir.iterdir()}
    manifest = json.loads((run_dir / "manifest.json").read_text())
    metadata = json.loads((run_dir / "metadata.json").read_text())
    metrics = json.loads((run_dir / "metrics.json").read_text())
    diagnostics = json.loads((run_dir / "diagnostics.json").read_text())
    events = [
        json.loads(line) for line in (run_dir / "events.jsonl").read_text().splitlines()
    ]
    assert metadata["manifest_hash"]
    assert metadata["method"] == method
    assert isinstance(metadata["runtime_tree_dirty"], bool)
    assert manifest["agent_count"] == 8
    assert manifest["overlap_level"] == "disjoint"
    assert manifest["ci_capacity"] == 1
    assert metrics["tasks_verified"] == manifest["agent_count"]
    assert "environment_conflicts" in diagnostics
    assert "queue_length_history" in diagnostics
    assert events[0]["event_type"] == "episode_started"
    assert events[-1]["event_type"] == "episode_finished"
    assert events[-2]["event_type"] == "verification_finished"
    assert events[-2]["metadata"]["all_passed"] is True
    if method == "worktree":
        merges = [
            event for event in events
            if event["event_type"] == "merge_finished"
        ]
        assert [event["agent_id"] for event in merges] == list(
            range(manifest["agent_count"])
        )
        assert all(event["duration_ms"] is not None for event in merges)
        assert all(event["metadata"]["status"] == "merged" for event in merges)
        assert diagnostics["worktree_merge_order"] == list(
            range(manifest["agent_count"])
        )
        assert diagnostics["merge_conflicts"] == 0
        assert metrics["merge_conflicts"] == 0


def test_cheap_baseline_pilots_use_identical_manifests(tmp_path) -> None:
    no_coord = run_pilot("no_coord", tmp_path / "no_coord", allow_dirty=True)
    fifo = run_pilot("fifo", tmp_path / "fifo", allow_dirty=True)
    worktree = run_pilot("worktree", tmp_path / "worktree", allow_dirty=True)

    no_coord_metadata = json.loads((no_coord / "metadata.json").read_text())
    fifo_metadata = json.loads((fifo / "metadata.json").read_text())
    worktree_metadata = json.loads((worktree / "metadata.json").read_text())

    assert no_coord_metadata["manifest_hash"] == fifo_metadata["manifest_hash"]
    assert no_coord_metadata["manifest_hash"] == worktree_metadata["manifest_hash"]


def test_pilot_rejects_dirty_runtime_tree(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("PACT_BUILD_REVISION", raising=False)
    monkeypatch.setattr(pilot_module, "_git", lambda *args, **kwargs: " M src/x.py")

    with pytest.raises(RuntimeError, match="dirty runtime tree"):
        run_pilot("no_coord", tmp_path / "run")


def test_baked_source_identity_does_not_require_checkout(monkeypatch) -> None:
    revision = "a" * 40
    monkeypatch.setenv("PACT_BUILD_REVISION", revision)
    monkeypatch.setattr(
        pilot_module,
        "_git",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("baked source identity must not call Git")
        ),
    )

    assert pilot_module._runtime_source_state() == (revision, False, False)
