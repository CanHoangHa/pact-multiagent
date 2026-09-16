from collections.abc import Iterable

from pact_artifact.pact.core.types import TaskSpec


class OracleConflictPredictor:
    """Return ground-truth conflict probabilities from task-ID pairs."""

    def __init__(self, conflict_pairs: Iterable[tuple[str, str]]) -> None:
        self._pairs = frozenset(frozenset(pair) for pair in conflict_pairs)
        if any(len(pair) != 2 for pair in self._pairs):
            raise ValueError("conflict pairs must contain two distinct task IDs")

    def __call__(self, left: TaskSpec, right: TaskSpec) -> float:
        return float(frozenset((left.task_id, right.task_id)) in self._pairs)
