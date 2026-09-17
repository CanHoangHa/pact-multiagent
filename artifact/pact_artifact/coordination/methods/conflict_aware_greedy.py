"""Conflict-aware sequential allocation comparator."""

from .greedy_common import SequentialGreedy


class ConflictAwareGreedy(SequentialGreedy):
    """Sequential allocation with the full incremental conflict objective."""

    prices_conflict = True

    @property
    def name(self) -> str:
        return "conflict_aware_greedy"
