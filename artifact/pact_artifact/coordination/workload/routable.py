"""Interaction-graph lifting and the routable conflict share.

``docs/PLAN.md`` section 3.1.1 freezes the lift of the repository-derived weight
``h_abs`` onto concrete resources:

```text
h((r, w), (s, w')) = h_abs(r, s)  if w = w';  otherwise 0.
```

and defines the pairwise envelopes

```text
X_min = sum_{i<j} min_{a_i, a_j} c_ij(a_i, a_j)
X_max = sum_{i<j} max_{a_i, a_j} c_ij(a_i, a_j)
routable_conflict_share = (X_max - X_min) / X_max   if X_max > 0 else 0
```

The envelopes are computed per pair without enumerating joint allocations.  Validation
workers interact only through occupancy delay, never through ``h``, so they contribute
nothing to ``c_ij``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

from .demand import TaskDemand
from .placement import Placement


class AbstractInteraction:
    """Symmetric non-negative ``h_abs`` over abstract repository resources.

    Stored sparsely: absent pairs weigh zero.  ``collision`` holds ``h_abs(r, r)``, the
    direct-collision weight two tasks incur when both touch the same resource.
    """

    def __init__(
        self,
        edges: Mapping[tuple[str, str], float] | None = None,
        collision: Mapping[str, float] | None = None,
        default_collision: float = 1.0,
    ) -> None:
        self._edges: dict[tuple[str, str], float] = {}
        for (left, right), weight in (edges or {}).items():
            self._set(left, right, weight)
        self._collision = {}
        for resource, weight in (collision or {}).items():
            self._collision[resource] = _check_weight(weight, f"collision({resource})")
        self._default_collision = _check_weight(default_collision, "default_collision")

    def _set(self, left: str, right: str, weight: float) -> None:
        weight = _check_weight(weight, f"h_abs({left}, {right})")
        if left == right:
            self._collision[left] = weight
            return
        key = (left, right) if left <= right else (right, left)
        existing = self._edges.get(key)
        if existing is not None and not math.isclose(existing, weight, rel_tol=1e-12):
            raise ValueError(f"asymmetric weight supplied for {key}")
        self._edges[key] = weight

    def weight(self, left: str, right: str) -> float:
        if left == right:
            return self.collision(left)
        key = (left, right) if left <= right else (right, left)
        return self._edges.get(key, 0.0)

    def collision(self, resource: str) -> float:
        return self._collision.get(resource, self._default_collision)

    def pair_weight(self, left: TaskDemand, right: TaskDemand) -> float:
        """``sum_{r in D_i^repo, s in D_j^repo} h_abs(r, s)`` — the same-workspace total."""

        return math.fsum(
            self.weight(resource, other)
            for resource in left.repo_resources
            for other in right.repo_resources
        )

    def to_json(self) -> dict[str, object]:
        return {
            "edges": [
                {"left": left, "right": right, "weight": weight}
                for (left, right), weight in sorted(self._edges.items())
            ],
            "collision": dict(sorted(self._collision.items())),
            "default_collision": self._default_collision,
        }

    @classmethod
    def from_json(cls, payload: Mapping[str, object]) -> AbstractInteraction:
        edges = {
            (entry["left"], entry["right"]): entry["weight"]
            for entry in payload.get("edges", [])  # type: ignore[union-attr]
        }
        return cls(
            edges=edges,
            collision=payload.get("collision", {}),  # type: ignore[arg-type]
            default_collision=payload.get("default_collision", 1.0),  # type: ignore[arg-type]
        )


def _check_weight(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a real number")
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{label} must be finite and non-negative")
    return value


def pair_conflict(
    left_demand: TaskDemand,
    left_placement: Placement,
    right_demand: TaskDemand,
    right_placement: Placement,
    interaction: AbstractInteraction,
) -> float:
    """``c_ij(a_i, a_j)`` under the frozen lift: zero unless both share a workspace."""

    if left_placement.workspace_id != right_placement.workspace_id:
        return 0.0
    return interaction.pair_weight(left_demand, right_demand)


@dataclass(frozen=True)
class RoutableConflictReport:
    """Envelopes and share for one episode, plus the diagnostics behind them."""

    x_min: float
    x_max: float
    share: float
    pair_count: int
    routable_pairs: int
    constant_pairs: int

    def to_json(self) -> dict[str, object]:
        return {
            "x_min": self.x_min,
            "x_max": self.x_max,
            "routable_conflict_share": self.share,
            "pair_count": self.pair_count,
            "routable_pairs": self.routable_pairs,
            "constant_pairs": self.constant_pairs,
        }


def routable_conflict(
    demands: Mapping[str, TaskDemand],
    candidates: Mapping[str, Sequence[Placement]],
    interaction: AbstractInteraction,
) -> RoutableConflictReport:
    """Compute the pairwise envelopes and the routable conflict share of an episode."""

    task_ids = sorted(demands)
    if set(task_ids) != set(candidates):
        raise ValueError("demands and candidate sets must cover the same tasks")

    minimum_total = 0.0
    maximum_total = 0.0
    routable_pairs = 0
    constant_pairs = 0

    for left_id, right_id in combinations(task_ids, 2):
        left_demand, right_demand = demands[left_id], demands[right_id]
        left_candidates = candidates[left_id]
        right_candidates = candidates[right_id]
        if not left_candidates or not right_candidates:
            raise ValueError(f"pair ({left_id}, {right_id}) has no feasible placements")

        # Under the frozen lift, pair conflict depends on workspace equality only;
        # validation-worker IDs never contribute to h.  Computing the two workspace
        # predicates is therefore exactly equivalent to enumerating the full
        # candidate Cartesian product, while avoiding up to 256^2 duplicate values
        # for every task pair in a production manifest.
        left_workspaces = {placement.workspace_id for placement in left_candidates}
        right_workspaces = {placement.workspace_id for placement in right_candidates}
        weight = interaction.pair_weight(left_demand, right_demand)
        can_share_workspace = bool(left_workspaces & right_workspaces)
        can_use_distinct_workspaces = len(left_workspaces | right_workspaces) > 1
        low = 0.0 if can_use_distinct_workspaces else weight
        high = weight if can_share_workspace else 0.0
        minimum_total += low
        maximum_total += high
        if math.isclose(low, high, rel_tol=1e-12, abs_tol=1e-12):
            constant_pairs += 1
        else:
            routable_pairs += 1

    share = 0.0 if maximum_total <= 0 else (maximum_total - minimum_total) / maximum_total
    return RoutableConflictReport(
        x_min=minimum_total,
        x_max=maximum_total,
        share=share,
        pair_count=len(task_ids) * (len(task_ids) - 1) // 2,
        routable_pairs=routable_pairs,
        constant_pairs=constant_pairs,
    )
