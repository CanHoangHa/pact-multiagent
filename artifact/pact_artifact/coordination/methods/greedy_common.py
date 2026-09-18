"""Shared pure machinery for the sequential allocation comparators.

The public comparator classes live in one module each.  This module contains only
the common scoring and transcript machinery they share; it is not itself a
registered method.
"""

from __future__ import annotations

import math
from typing import Iterable

from ...game import AgentId, Allocation, Bundle
from ..contracts import (
    CoordinationInstance,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    TerminationReason,
)
from ..workload.demand import (
    action_id_for_resources,
    is_repo_resource,
    is_worker_resource,
    parse_repo_resource,
    parse_worker_resource,
)


def _placement_sort_key(bundle: Bundle) -> tuple[object, ...]:
    """Order real placements numerically, with a structural synthetic fallback.

    Resource identifiers are strings, so their generic bundle ordering puts worker
    10 before worker 2.  The confirmatory protocol instead freezes placement order
    as ``(workspace_id, worker_id)``.  Synthetic game bundles do not use the
    placement vocabulary and retain the generic deterministic ordering.
    """

    workspaces = {
        parse_repo_resource(resource.value)[1]
        for resource in bundle
        if is_repo_resource(resource.value)
    }
    workers = {
        parse_worker_resource(resource.value)
        for resource in bundle
        if is_worker_resource(resource.value)
    }
    if len(workspaces) == 1 and len(workers) == 1:
        return (0, next(iter(workspaces)), next(iter(workers)))
    return (1, *bundle.sort_key)


def _occupancy(placed: dict[AgentId, Bundle]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for bundle in placed.values():
        for resource in bundle:
            counts[resource.value] = counts.get(resource.value, 0) + 1
    return counts


def congestion_of(
    instance: CoordinationInstance, bundle: Bundle, loads: dict[str, int]
) -> float:
    """Return the marginal system congestion of adding ``bundle``."""

    increments = []
    for resource in bundle:
        current = loads.get(resource.value, 0)
        after = current + 1
        previous_cost = (
            current * instance.delays.delay(resource, current) if current else 0.0
        )
        increments.append(
            after * instance.delays.delay(resource, after) - previous_cost
        )
    return math.fsum(increments)


def conflict_of(
    instance: CoordinationInstance, bundle: Bundle, placed: Iterable[Bundle]
) -> float:
    """Return pairwise interaction between ``bundle`` and placed bundles."""

    total = 0.0
    for other in placed:
        for left in bundle:
            for right in other:
                if left == right:
                    total += instance.graph.collision_weight(left)
                else:
                    total += instance.graph.weight(left, right)
    return total


class SequentialGreedy:
    """Shared machinery; subclasses choose an objective and an order."""

    prices_conflict: bool = False

    @property
    def name(self) -> str:  # pragma: no cover - overridden by concrete methods
        raise NotImplementedError

    def order(self, instance: CoordinationInstance) -> tuple[AgentId, ...]:
        return instance.activation_order

    def step_cost(
        self,
        instance: CoordinationInstance,
        bundle: Bundle,
        loads: dict[str, int],
        placed: Iterable[Bundle],
    ) -> float:
        cost = congestion_of(instance, bundle, loads)
        if self.prices_conflict:
            cost += 2.0 * instance.game_config.gamma * conflict_of(
                instance, bundle, placed
            )
        return cost

    def run(
        self, instance: CoordinationInstance, budget: RunBudget
    ) -> CoordinationResult:
        placed: dict[AgentId, Bundle] = {}
        records: list[DecisionRecord] = []
        decisions = 0
        index = 0
        termination = TerminationReason.COMPLETED

        for agent in self.order(instance):
            if decisions >= budget.max_decisions:
                termination = TerminationReason.BUDGET_EXHAUSTED
                break

            records.append(
                DecisionRecord(
                    index=index, kind=DecisionKind.ACTIVATION, task_id=agent.value
                )
            )
            index += 1

            loads = _occupancy(placed)
            others = list(placed.values())
            scored = sorted(
                (
                    (self.step_cost(instance, candidate, loads, others), candidate)
                    for candidate in instance.candidates[agent]
                ),
                key=lambda item: _placement_sort_key(item[1]),
            )
            best_cost, best = min(
                scored, key=lambda item: (item[0], _placement_sort_key(item[1]))
            )

            for cost, candidate in scored:
                records.append(
                    DecisionRecord(
                        index=index,
                        kind=DecisionKind.CANDIDATE_SCORED,
                        task_id=agent.value,
                        action_id=self.action_of(instance, agent, candidate),
                        resources=tuple(r.value for r in candidate),
                        cost=cost,
                    )
                )
                index += 1

            records.append(
                DecisionRecord(
                    index=index,
                    kind=DecisionKind.COMMITTED,
                    task_id=agent.value,
                    action_id=self.action_of(instance, agent, best),
                    resources=tuple(r.value for r in best),
                    cost=best_cost,
                    detail={"step": decisions},
                )
            )
            index += 1
            placed[agent] = best
            decisions += 1

        for agent in instance.initial_allocation.agents:
            placed.setdefault(agent, instance.initial_allocation.bundle_of(agent))

        return CoordinationResult(
            final_allocation=Allocation(placed),
            decisions=decisions,
            termination=termination,
            diagnostics={
                "tasks_placed": decisions,
                "prices_conflict": self.prices_conflict,
            },
            transcript=tuple(records),
        )

    @staticmethod
    def action_of(
        instance: CoordinationInstance, agent: AgentId, bundle: Bundle
    ) -> str:
        del instance, agent
        return action_id_for_resources(resource.value for resource in bundle)
