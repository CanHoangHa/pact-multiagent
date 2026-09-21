from __future__ import annotations

import subprocess

import pytest

from pact_artifact.interaction_graph.git_history.projected import (
    ProjectedCommit,
    ProjectedHistoryError,
    aggregate_projected_history,
    parse_name_status_history,
    raw_ancestry_metadata,
    stream_ordinary_ancestors,
)


def _git(repo, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout.strip()


def _commit(repo, path: str, content: str, message: str) -> str:
    (repo / path).write_text(content, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _merge_history(repo):
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "PACT Test")
    root = _commit(repo, "root.txt", "root\n", "root")
    primary = _git(repo, "branch", "--show-current")
    _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, "side.py", "side\n", "side")
    _git(repo, "checkout", "-q", primary)
    main = _commit(repo, "main.py", "main\n", "main")
    _git(repo, "merge", "--no-ff", "-q", "side", "-m", "merge side")
    return root, side, main, _git(repo, "rev-parse", "HEAD")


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


def test_projected_history_excludes_large_commits_from_primary():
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
        lookback_days=365,
        max_changed_files=100,
    )
    assert rows == []
    assert report["large_commits_over_100_files_seen"] == 1
    assert report["commits_excluded_as_large"] == 1
    assert report["large_commits_over_100_files_included"] == 0
    assert report["largest_commit_file_count"] == 103


def test_projected_history_sensitivities_change_one_policy_at_a_time():
    commits = [
        ProjectedCommit(
            sha="a" * 40,
            timestamp="2022-06-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py"),
        ),
        ProjectedCommit(
            sha="b" * 40,
            timestamp="2023-08-01T00:00:00+00:00",
            changed_files=("src/a.py", "src/b.py"),
            total_changed_files=101,
        ),
    ]
    resources = {"src/a.py", "src/b.py"}
    cutoff = "2024-01-01T00:00:00+00:00"

    primary, _ = aggregate_projected_history(
        commits,
        resources,
        cutoff_timestamp=cutoff,
        lookback_days=365,
        max_changed_files=100,
    )
    lookback, _ = aggregate_projected_history(
        commits,
        resources,
        cutoff_timestamp=cutoff,
        lookback_days=730,
        max_changed_files=100,
    )
    include_large, _ = aggregate_projected_history(
        commits,
        resources,
        cutoff_timestamp=cutoff,
        lookback_days=365,
        max_changed_files=None,
    )

    assert primary == []
    assert lookback[0]["ordinary_joint_commit_count"] == 1
    assert include_large[0]["ordinary_joint_commit_count"] == 1


def test_name_status_parser_maps_pre_rename_history_to_frozen_resource():
    output = (
        "\x00" + "a" * 40 + "\t2024-01-02T00:00:00+00:00\n"
        "R100\tsrc/old.py\tsrc/new.py\n"
        "\x00" + "b" * 40 + "\t2024-01-01T00:00:00+00:00\n"
        "M\tsrc/old.py\n"
    )

    commits = list(parse_name_status_history(output, {"src/new.py"}))

    assert commits[0].changed_files == ("src/new.py",)
    assert commits[0].renamed_paths == 1
    assert commits[1].changed_files == ("src/new.py",)


def test_projected_history_rejects_non_normalized_resources():
    with pytest.raises(ProjectedHistoryError, match="normalized POSIX"):
        aggregate_projected_history(
            [], {"src\\a.py"}, cutoff_timestamp="2024-01-01T00:00:00Z"
        )


def test_raw_ancestry_includes_every_merge_parent_and_excludes_base(tmp_path):
    root, side, main, base = _merge_history(tmp_path)

    metadata = raw_ancestry_metadata(tmp_path, base, lookback_days=365)
    commits = list(
        stream_ordinary_ancestors(
            tmp_path,
            base,
            {"side.py", "main.py"},
            rename_similarity_percent=50,
        )
    )

    assert metadata["base_commit_full"] == base
    assert metadata["raw_ancestry_commit_count"] == 3
    assert base not in {commit.sha for commit in commits}
    assert {root, side, main}.issubset(
        set(_git(tmp_path, "rev-list", base).splitlines())
    )
    assert {side, main}.issubset({commit.sha for commit in commits})


def test_root_base_has_empty_raw_ancestry_and_is_truncated(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "PACT Test")
    base = _commit(tmp_path, "root.txt", "root\n", "root")

    metadata = raw_ancestry_metadata(tmp_path, base, lookback_days=365)

    assert metadata["raw_ancestry_commit_count"] == 0
    assert metadata["history_left_truncated"] is True
    assert metadata["observable_history_start"] == metadata["base_commit_committer_time"]


def test_replace_refs_do_not_change_raw_ancestry_contract(tmp_path):
    _root, side, main, base = _merge_history(tmp_path)
    before = raw_ancestry_metadata(tmp_path, base, lookback_days=365)

    _git(tmp_path, "replace", side, main)
    after = raw_ancestry_metadata(tmp_path, base, lookback_days=365)

    assert after["raw_ancestry_commit_set_sha256"] == before["raw_ancestry_commit_set_sha256"]
    assert after["object_format"] == "sha1"
