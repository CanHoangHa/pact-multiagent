from __future__ import annotations

from dataclasses import dataclass

from .commit_parser import CommitRecord


@dataclass
class FileAccumulator:
    commit_count: int = 0
    ordinary_commit_count: int = 0
    merge_commit_count: int = 0
    first_seen_commit: str | None = None
    last_seen_commit: str | None = None
    first_seen_time: str | None = None
    last_seen_time: str | None = None
    additions_total: int = 0
    deletions_total: int = 0
    rename_events: int = 0
    deletion_events: int = 0
    copy_events: int = 0


def update_file_stats(stats: dict[str, FileAccumulator], commit: CommitRecord) -> set[str]:
    changed: dict[str, object] = {}
    for change in commit.changes:
        changed[change.path] = change
    for path, value in changed.items():
        change = value
        acc = stats.setdefault(path, FileAccumulator())
        acc.commit_count += 1
        if commit.is_merge:
            acc.merge_commit_count += 1
        else:
            acc.ordinary_commit_count += 1
        if acc.first_seen_time is None or commit.timestamp < acc.first_seen_time:
            acc.first_seen_time, acc.first_seen_commit = commit.timestamp, commit.commit
        if acc.last_seen_time is None or commit.timestamp > acc.last_seen_time:
            acc.last_seen_time, acc.last_seen_commit = commit.timestamp, commit.commit
        if change.additions is not None:
            acc.additions_total += change.additions
        if change.deletions is not None:
            acc.deletions_total += change.deletions
        if change.kind == "rename":
            acc.rename_events += 1
        elif change.kind == "copy":
            acc.copy_events += 1
        if change.kind != "rename" and change.deletions is not None and change.additions == 0:
            acc.deletion_events += 1
    return set(changed)
