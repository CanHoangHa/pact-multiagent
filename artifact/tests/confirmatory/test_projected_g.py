from __future__ import annotations

import pytest
from pact_artifact.interaction_graph.git_history.projected import (
    ProjectedCommit,
    ProjectedHistoryError,
    aggregate_projected_history,
)


def test_projected_history_uses_relevant_files_and_exact_jaccard():
    commits = [
        ProjectedCommit(
            sha="a" * 40,
            timestamp="2024-01-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py", "unrelated.py"),
        ),
        ProjectedCommit(
            sha="b" * 40,
            timestamp="2024-01-02T00:00:00+00:00",
            changed_files=("src/a.py",),
        ),
        ProjectedCommit(
            sha="c" * 40,
            timestamp="2024-02-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py"),
        ),
    ]
    rows, report = aggregate_projected_history(
        commits,
        {"src/a.py", "src/b.py"},
        cutoff_timestamp="2024-01-10T00:00:00+00:00",
    )

    assert len(rows) == 1
    assert rows[0]["ordinary_joint_commit_count"] == 1
    assert rows[0]["file_a_ordinary_commit_count"] == 2
    assert rows[0]["file_b_ordinary_commit_count"] == 1
    assert rows[0]["union_ordinary_commit_count"] == 2
    assert rows[0]["cochange_jaccard"] == 0.5
    assert rows[0]["latest_evidence_commit"] == "a" * 40
    assert report["commits_excluded_by_timestamp"] == 1
    assert report["truncation_applied"] is False


def test_projected_history_records_large_commits_without_truncating_them():
    changed = tuple(
        ["src/a.py", "src/b.py"] + [f"other/{index}.txt" for index in range(101)]
    )
    rows, report = aggregate_projected_history(
        [
            ProjectedCommit(
                sha="d" * 40,
                timestamp="2023-01-01T00:00:00Z",
                changed_files=changed,
            )
        ],
        {"src/a.py", "src/b.py"},
        cutoff_timestamp="2024-01-01T00:00:00Z",
    )
    assert len(rows) == 1
    assert report["large_commits_over_100_files_included"] == 1
    assert report["largest_commit_file_count"] == 103


def test_projected_history_rejects_non_normalized_resources():
    with pytest.raises(ProjectedHistoryError, match="normalized POSIX"):
        aggregate_projected_history(
            [], {"src\\a.py"}, cutoff_timestamp="2024-01-01T00:00:00Z"
        )
