import pytest

from pact_artifact.data.benchmark.concurrent_swe.legacy_tier_migration import (
    migrate_episode,
    validate_candidate_pool,
)


def _nodes():
    return {
        "task-a": {
            "repository_id": "org/repo",
            "base_commit_full": "a" * 40,
            "target_files": ["src/a.py"],
        },
        "task-b": {
            "repository_id": "org/repo",
            "base_commit_full": "a" * 40,
            "target_files": ["src/a.py"],
        },
        "task-c": {
            "repository_id": "org/repo",
            "base_commit_full": "a" * 40,
            "target_files": ["src/c.py"],
        },
        "task-d": {
            "repository_id": "org/repo",
            "base_commit_full": "a" * 40,
            "target_files": ["src/d.py"],
        },
    }


def test_migration_recomputes_metrics_and_quarantines_legacy_tier():
    row = {
        "episode_id": "legacy-episode",
        "repository_id": "org/repo",
        "base_commit_full": "a" * 40,
        "N": 4,
        "task_ids": ["task-a", "task-b", "task-c", "task-d"],
        "tier": "LOW",
        "delta": 0.0,
        "rho": 0.0,
    }

    migrated = migrate_episode(row, _nodes(), {"org/repo": "a" * 40})

    assert "tier" not in migrated
    assert migrated["legacy_tier"] == "LOW"
    assert migrated["legacy_tier_status"] == "QUARANTINED_LEGACY"
    assert migrated["actual_delta"] == 0.5
    assert migrated["rho"] == pytest.approx(1 / 6)
    assert migrated["recompute_status"] == "STALE_METRIC_RECOMPUTED"
    assert migrated["production_eligible"] is False
    assert migrated["density_band"] is None


def test_migration_fails_closed_on_repo_or_task_identity():
    row = {
        "repository_id": "org/other",
        "base_commit_full": "a" * 40,
        "N": 1,
        "task_ids": ["task-a"],
        "tier": "LOW",
    }

    with pytest.raises(ValueError, match="outside pinned"):
        migrate_episode(row, _nodes(), {"org/repo": "a" * 40})


def test_candidate_pool_requires_exact_union_and_budget():
    episodes = [
        {"task_ids": ["task-a", "task-b"]},
        {"task_ids": ["task-b", "task-c"]},
    ]

    result = validate_candidate_pool(episodes, ["task-a", "task-b", "task-c"], budget=3)

    assert result["unique_tasks"] == 3
    assert result["membership_exact"] is True

    with pytest.raises(ValueError, match="task budget"):
        validate_candidate_pool(episodes, ["task-a", "task-b", "task-c"], budget=2)
