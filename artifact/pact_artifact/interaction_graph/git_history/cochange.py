from __future__ import annotations

from collections import defaultdict
from itertools import combinations


def canonical_pair(file_a: str, file_b: str) -> tuple[str, str]:
    if file_a == file_b:
        raise ValueError("co-change pair requires two distinct files")
    return tuple(sorted((file_a, file_b)))  # type: ignore[return-value]


def update_cochange(counts: dict[tuple[str, str], int], changed_files: set[str]) -> int:
    events = 0
    for a, b in combinations(sorted(changed_files), 2):
        counts[(a, b)] = counts.get((a, b), 0) + 1
        events += 1
    return events


def union_count(file_counts: dict[str, int], a: str, b: str, joint: int) -> int:
    return file_counts[a] + file_counts[b] - joint
