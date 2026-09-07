from __future__ import annotations

import subprocess
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any, Iterable

from ..common.git_utils import GitError
from .cochange import union_count, update_cochange
from .commit_parser import CommitRecord, parse_log
from .file_stats import FileAccumulator, update_file_stats


LOG_ARGS = [
    "log",
    "--date=iso-strict",
    "--format=@@@%x09%H%x09%aI%x09%P",
    "--raw",
    "--numstat",
    "-M",
    "-C",
    "--no-diff-merges",
    "--no-abbrev-commit",
]


def stream_commits(cache_path: Path, base_commit: str) -> Iterable[CommitRecord]:
    process = subprocess.Popen(
        ["git", "-c", "core.quotepath=false", *LOG_ARGS, base_commit], cwd=cache_path,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               encoding="utf-8", errors="replace", bufsize=1)
    assert process.stdout is not None
    assert process.stderr is not None
    stderr_tail: deque[str] = deque(maxlen=200)

    def drain_stderr() -> None:
        for line in process.stderr:
            stderr_tail.append(line[-2000:])

    stderr_thread = threading.Thread(target=drain_stderr, name="git-history-stderr", daemon=True)
    stderr_thread.start()
    try:
        yield from parse_log(process.stdout)
    finally:
        process.stdout.close()
        return_code = process.wait()
        stderr_thread.join(timeout=5)
        stderr = "".join(stderr_tail)
        if return_code:
            raise GitError(stderr.strip()[-4000:] or f"git log exit {return_code}")


def extract_repository(repository: str, cache_path: Path, base_commit: str, population_hash: str) -> dict[str, Any]:
    started = time.perf_counter()
    stats: dict[str, FileAccumulator] = {}
    pairs: dict[tuple[str, str], int] = Counter()
    changed_distribution: list[int] = []
    largest: list[dict[str, Any]] = []
    commits = ordinary = merges = pair_events = 0
    try:
        for commit in stream_commits(cache_path, base_commit):
            commits += 1
            merges += int(commit.is_merge)
            ordinary += int(not commit.is_merge)
            changed = update_file_stats(stats, commit)
            changed_distribution.append(len(changed))
            events = update_cochange(pairs, changed)
            pair_events += events
            largest.append({"commit": commit.commit, "timestamp": commit.timestamp,
                            "changed_files": len(changed), "pair_events": events, "merge": commit.is_merge})
        largest = sorted(largest, key=lambda x: (-x["changed_files"], x["commit"]))[:20]
        file_rows = [{"repository": repository, "file_path": path, "population_hash": population_hash,
                      **vars(acc)} for path, acc in sorted(stats.items())]
        file_counts = {path: acc.commit_count for path, acc in stats.items()}
        pair_rows = []
        for (a, b), joint in sorted(pairs.items()):
            union = union_count(file_counts, a, b, joint)
            pair_rows.append({"repository": repository, "file_a": a, "file_b": b,
                              "population_hash": population_hash, "joint_commit_count": joint,
                              "file_a_commit_count": file_counts[a], "file_b_commit_count": file_counts[b],
                              "union_commit_count": union, "cochange_jaccard": joint / union})
        return {"repository": repository, "population_hash": population_hash, "cache_path": cache_path.as_posix(),
                "extraction_status": "COMPLETE", "commits_scanned": commits, "ordinary_commits": ordinary,
                "merge_commits": merges, "unique_files": len(file_rows), "cochange_pairs": len(pair_rows),
                "pair_events": pair_events, "elapsed_seconds": time.perf_counter() - started,
                "error_class": None, "error_message": None, "file_rows": file_rows, "pair_rows": pair_rows,
                "changed_distribution": changed_distribution, "largest_commits": largest}
    except MemoryError as exc:
        error_class = "memory"
        message = str(exc)
    except (OSError, IOError) as exc:
        error_class = "local_io"
        message = str(exc)
    except GitError as exc:
        error_class = "git_failure"
        message = str(exc)
    except ValueError as exc:
        error_class = "parse_failure"
        message = str(exc)
    except Exception as exc:  # isolate a repository and preserve raw detail
        error_class = "unknown"
        message = repr(exc)
    return {"repository": repository, "population_hash": population_hash, "cache_path": cache_path.as_posix(),
            "extraction_status": "FAILED", "commits_scanned": commits, "ordinary_commits": ordinary,
            "merge_commits": merges, "unique_files": len(stats), "cochange_pairs": len(pairs),
            "pair_events": pair_events, "elapsed_seconds": time.perf_counter() - started,
            "error_class": error_class, "error_message": message[-4000:], "file_rows": [], "pair_rows": [],
            "changed_distribution": changed_distribution, "largest_commits": largest}
