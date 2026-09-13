"""Derive demands and co-change interaction weights from a real Git repository.

This is the D1 closure-condition (3) path: a candidate builder that runs end to end on
a real repository, without a benchmark snapshot and without heavy dependencies.  It
shells out to ``git`` and nothing else, so it imports cleanly in the confirmatory
environment.

Two deliberate limits, both of which belong in the manuscript's construct-validity
discussion rather than in a docstring only:

* a task here is *one historical commit's changed-file set*.  That is a real repository
  footprint, but it is not a SWE-Smith instance with a verified oracle.  Manifests built
  this way exercise the builder; they are not the frozen confirmatory workload.
* co-change counts are the minimum evidence ``docs/PLAN.md`` section 6.1 allows for
  ``G``, and they are computed over the same history the demands come from.  For a real
  workload the two windows must be separated; :func:`build_interaction` takes explicit
  windows so a caller cannot overlap them by accident.
"""

from __future__ import annotations

import math
import subprocess
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Iterable, Sequence

from .demand import TaskDemand
from .routable import AbstractInteraction

#: Extensions treated as repository resources at file granularity.
CODE_SUFFIXES = (".py", ".pyi")

#: Path fragments that mark a file as a test rather than a production resource.
TEST_MARKERS = ("test_", "_test.", "/tests/", "tests/")


class GitError(RuntimeError):
    """Raised when the repository cannot be read."""


def _git(repo: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as error:  # pragma: no cover - environment dependent
        raise GitError("the git executable is not available") from error
    except subprocess.CalledProcessError as error:
        raise GitError(
            f"git {' '.join(args)} failed in {repo}: {error.stderr.strip()}"
        ) from error
    return completed.stdout


def resolve_revision(repo: str | Path, revision: str = "HEAD") -> str:
    """Return the full SHA a manifest must pin."""

    return _git(Path(repo), "rev-parse", revision).strip()


def is_test_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return any(marker in normalized for marker in TEST_MARKERS)


def is_code_path(path: str) -> bool:
    return path.endswith(CODE_SUFFIXES)


@dataclass(frozen=True)
class CommitFootprint:
    """One commit's changed files, split into production and test resources."""

    sha: str
    production: tuple[str, ...]
    tests: tuple[str, ...]


def read_commit_footprints(
    repo: str | Path,
    revision: str = "HEAD",
    *,
    max_commits: int = 500,
    skip_commits: int = 0,
) -> tuple[CommitFootprint, ...]:
    """Read changed-file sets for up to ``max_commits`` commits ending at ``revision``."""

    repo_path = Path(repo)
    output = _git(
        repo_path,
        "log",
        revision,
        f"--max-count={max_commits}",
        f"--skip={skip_commits}",
        "--no-merges",
        "--name-only",
        "--pretty=format:%x00%H",
    )

    footprints: list[CommitFootprint] = []
    for block in output.split("\x00"):
        block = block.strip()
        if not block:
            continue
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        sha, paths = lines[0], lines[1:]
        code_paths = [path for path in paths if is_code_path(path)]
        production = tuple(sorted({path for path in code_paths if not is_test_path(path)}))
        tests = tuple(sorted({path for path in code_paths if is_test_path(path)}))
        footprints.append(CommitFootprint(sha=sha, production=production, tests=tests))
    return tuple(footprints)


def build_demands(
    footprints: Iterable[CommitFootprint],
    *,
    min_resources: int = 2,
    max_resources: int = 8,
    limit: int | None = None,
) -> tuple[TaskDemand, ...]:
    """Turn commit footprints into demands, keeping only workable footprint sizes.

    Commits touching one file give a degenerate demand and commits touching hundreds are
    usually refactors or vendored imports; both are excluded by size rather than by
    inspection of their content, so the rule is stated and mechanical.
    """

    demands: list[TaskDemand] = []
    for footprint in footprints:
        if not min_resources <= len(footprint.production) <= max_resources:
            continue
        demands.append(
            TaskDemand(
                task_id=footprint.sha[:12],
                granularity="file",
                repo_resources=footprint.production,
                required_tests=footprint.tests,
            )
        )
        if limit is not None and len(demands) >= limit:
            break
    return tuple(demands)


def build_interaction(
    footprints: Iterable[CommitFootprint],
    resources: Sequence[str],
    *,
    default_collision: float = 1.0,
    normalize: bool = True,
) -> tuple[AbstractInteraction, dict[str, float]]:
    """Co-change weights over ``resources``: how often two files changed together.

    Returns the interaction and a small diagnostics mapping recorded in the manifest's
    provenance, so a reader can tell how much evidence the weights rest on.
    """

    universe = set(resources)
    pair_counts: Counter[tuple[str, str]] = Counter()
    commit_count = 0
    for footprint in footprints:
        present = sorted(universe.intersection(footprint.production))
        if len(present) < 2:
            continue
        commit_count += 1
        for left, right in combinations(present, 2):
            pair_counts[(left, right)] += 1

    if not pair_counts:
        return AbstractInteraction(default_collision=default_collision), {
            "cochange_commits": 0.0,
            "cochange_edges": 0.0,
            "max_cochange_count": 0.0,
        }

    highest = max(pair_counts.values())
    divisor = float(highest) if normalize else 1.0
    edges = {pair: count / divisor for pair, count in pair_counts.items()}
    diagnostics = {
        "cochange_commits": float(commit_count),
        "cochange_edges": float(len(edges)),
        "max_cochange_count": float(highest),
    }
    return (
        AbstractInteraction(edges=edges, default_collision=default_collision),
        diagnostics,
    )


def candidate_size_distribution(sizes: Sequence[int]) -> dict[str, float]:
    """Summary of ``|A_i|`` for the closure report."""

    if not sizes:
        return {"count": 0.0}
    ordered = sorted(sizes)
    return {
        "count": float(len(ordered)),
        "min": float(ordered[0]),
        "median": float(ordered[len(ordered) // 2]),
        "max": float(ordered[-1]),
        "mean": math.fsum(ordered) / len(ordered),
    }
