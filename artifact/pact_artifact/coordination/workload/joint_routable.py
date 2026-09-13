"""Jointly achievable conflict, as a companion diagnostic to the frozen envelope.

``docs/PLAN.md`` section 3.1.1 freezes

```text
X_min = sum_{i<j} min_{a_i, a_j} c_ij(a_i, a_j)
```

Each pair is minimized *independently*.  Under the frozen placement topology any two
interacting tasks can always be put in different workspaces, so ``X_min = 0`` whenever
``W >= 2`` and the share collapses to exactly 1.0 for every episode carrying any
interaction, and to 0.0 otherwise.  The frozen quantity is therefore a **feasibility
flag**, not a graded measure: it answers "is separation possible at all", which is worth
recording, but it cannot rank episodes by how much conflict a mechanism could avoid.

What a mechanism can actually avoid is the *joint* quantity: with ``W`` workspaces and
``N`` tasks, ``N > W`` forces some interacting pairs to share.  Minimizing total
within-workspace weight over joint allocations is a graph-partitioning problem, so this
module computes

```text
X_joint_min = min over joint placements of sum_{i<j} c_ij
joint_routable_share = (X_max - X_joint_min) / X_max      if X_max > 0 else 0
```

exactly by enumeration for small instances, and otherwise by a deterministic multi-start
local search whose result is an upper bound on ``X_joint_min`` and hence a *lower* bound
on the share.  The status is always reported, never inferred.

This module adds a diagnostic; it does not replace the frozen field.  Changing which
quantity the plan calls ``routable_conflict_share`` is a protocol amendment.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations, product
from typing import Mapping, Sequence

from .demand import TaskDemand
from .placement import Placement
from .routable import AbstractInteraction

#: Enumerate exactly while the joint space stays at or below this many assignments.
EXACT_ENUMERATION_LIMIT = 1 << 20

#: Deterministic restarts for the local search on larger instances.
LOCAL_SEARCH_RESTARTS = 16


@dataclass(frozen=True)
class JointRoutableReport:
    """Jointly achievable conflict and how the value was obtained."""

    x_max: float
    x_joint_min: float
    share: float
    status: str
    workspace_replicas: int
    task_count: int

    def to_json(self) -> dict[str, object]:
        return {
            "x_max": self.x_max,
            "x_joint_min": self.x_joint_min,
            "joint_routable_share": self.share,
            "status": self.status,
            "workspace_replicas": self.workspace_replicas,
            "task_count": self.task_count,
        }


def _pair_weights(
    demands: Mapping[str, TaskDemand], interaction: AbstractInteraction
) -> dict[tuple[str, str], float]:
    """Same-workspace conflict weight for every unordered task pair."""

    return {
        (left, right): interaction.pair_weight(demands[left], demands[right])
        for left, right in combinations(sorted(demands), 2)
    }


def _cost(
    assignment: Mapping[str, int], weights: Mapping[tuple[str, str], float]
) -> float:
    return math.fsum(
        weight
        for (left, right), weight in weights.items()
        if assignment[left] == assignment[right]
    )


def _workspace_options(candidates: Mapping[str, Sequence[Placement]]) -> dict[str, tuple[int, ...]]:
    options: dict[str, tuple[int, ...]] = {}
    for task, placements in candidates.items():
        available = sorted({placement.workspace_id for placement in placements})
        if not available:
            raise ValueError(f"task {task} has no feasible placement")
        options[task] = tuple(available)
    return options


def _local_search(
    task_ids: Sequence[str],
    options: Mapping[str, tuple[int, ...]],
    weights: Mapping[tuple[str, str], float],
) -> float:
    """Deterministic multi-start descent; returns the best cost found (an upper bound)."""

    best = math.inf
    for restart in range(LOCAL_SEARCH_RESTARTS):
        assignment = {
            task: options[task][(index + restart) % len(options[task])]
            for index, task in enumerate(task_ids)
        }
        improved = True
        while improved:
            improved = False
            for task in task_ids:
                current = assignment[task]
                best_choice, best_cost = current, _cost(assignment, weights)
                for choice in options[task]:
                    if choice == current:
                        continue
                    assignment[task] = choice
                    candidate_cost = _cost(assignment, weights)
                    if candidate_cost < best_cost - 1e-12:
                        best_choice, best_cost = choice, candidate_cost
                    assignment[task] = current
                if best_choice != current:
                    assignment[task] = best_choice
                    improved = True
        best = min(best, _cost(assignment, weights))
    return best


def joint_routable_conflict(
    demands: Mapping[str, TaskDemand],
    candidates: Mapping[str, Sequence[Placement]],
    interaction: AbstractInteraction,
) -> JointRoutableReport:
    """Compute the jointly achievable conflict minimum and its share."""

    if set(demands) != set(candidates):
        raise ValueError("demands and candidate sets must cover the same tasks")
    task_ids = sorted(demands)
    weights = _pair_weights(demands, interaction)
    options = _workspace_options(candidates)

    # X_max is the all-in-one-workspace cost: every pair then shares a workspace, so it
    # is the total pair weight.  A common workspace exists by construction of the frozen
    # topology; if a caller supplies disjoint option sets, the same total remains a valid
    # upper bound and the status records that the maximum was not realized.
    x_max = math.fsum(weights.values())
    shared_workspaces = set.intersection(*(set(options[task]) for task in task_ids))

    space = math.prod(len(options[task]) for task in task_ids)
    if space <= EXACT_ENUMERATION_LIMIT:
        best = min(
            _cost(dict(zip(task_ids, assignment, strict=True)), weights)
            for assignment in product(*(options[task] for task in task_ids))
        )
        status = "exact"
    else:
        best = _local_search(task_ids, options, weights)
        status = "heuristic_upper_bound"
    if not shared_workspaces:
        status = f"{status}_unrealized_maximum"

    share = 0.0 if x_max <= 0 else (x_max - best) / x_max
    workspaces = len({workspace for choices in options.values() for workspace in choices})
    return JointRoutableReport(
        x_max=x_max,
        x_joint_min=best,
        share=share,
        status=status,
        workspace_replicas=workspaces,
        task_count=len(task_ids),
    )
