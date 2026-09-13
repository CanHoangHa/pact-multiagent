"""Sequential greedy allocators: the centralized-order comparators.

``docs/PLAN.md`` section 6.2, comparators 2-4.  All three share one procedure — visit
tasks in some order, give each its cheapest placement given what is already placed — and
differ only in the objective each step minimizes and the order it visits.  Isolating
them that way is the point: 2 against 3 is the value of conflict awareness, and 3 against
6 is decentralized pricing against centralized ordering.

None of these is a scheduler.  There is no time axis, nothing is deferred, and nothing
is admitted or queued; "order" here means the order in which the allocator makes up its
mind, not an order in which work happens.
"""

from __future__ import annotations

import math
from typing import Callable, Iterable

from ...game import AgentId, Allocation, Bundle
from ..workload.demand import action_id_for_resources
from ..contracts import (
    CoordinationInstance,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    RunBudget,
    TerminationReason,
)


def _occupancy(placed: dict[AgentId, Bundle]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for bundle in placed.values():
        for resource in bundle:
            counts[resource.value] = counts.get(resource.value, 0) + 1
    return counts


def congestion_of(
    instance: CoordinationInstance, bundle: Bundle, loads: dict[str, int]
) -> float:
    """Marginal *system* congestion of adding ``bundle``.

    The system term for resource ``r`` is ``n d_r(n)``.  Its increment is therefore
    ``(n+1)d_r(n+1) - n d_r(n)``, not the arriving task's private delay
    ``d_r(n+1)``.  Keeping this helper pure makes the greedy and ILP conventions easy
    to compare on hand-computed instances.
    """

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
    """Pairwise interaction between ``bundle`` and everything already placed.

    Counted once per task pair here.  ``step_cost`` applies the system-level ``2 gamma``
    convention from PLAN 3.2 when conflict is part of the method's objective.
    """

    graph = instance.graph
    total = 0.0
    for other in placed:
        for left in bundle:
            for right in other:
                if left == right:
                    total += graph.collision_weight(left)
                else:
                    total += graph.weight(left, right)
    return total


class SequentialGreedy:
    """Shared machinery; subclasses choose an objective and an order."""

    #: Whether each step's objective includes the conflict term.
    prices_conflict: bool = False

    @property
    def name(self) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def order(self, instance: CoordinationInstance) -> tuple[AgentId, ...]:
        """Visit order.  The base order is the manifest's canonical task order."""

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
            cost += (
                2.0
                * instance.game_config.gamma
                * conflict_of(instance, bundle, placed)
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
            scored = [
                (self.step_cost(instance, candidate, loads, others), candidate)
                for candidate in instance.candidates[agent]
            ]
            best_cost, best = min(
                scored, key=lambda item: (item[0], item[1].sort_key)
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

        # Tasks the budget cut off keep their frozen starting placement, so the result
        # is always a complete allocation and the budget shows up as a termination
        # reason rather than as a missing task.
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

    # -- action identity -------------------------------------------------------

    @staticmethod
    def action_of(
        instance: CoordinationInstance, agent: AgentId, bundle: Bundle
    ) -> str:
        """Derive ``w<k>/v<v>`` from the bundle's own resources.

        A method has no placement table; it has resources.  Deriving the identifier
        from them keeps the two in agreement, and the runner's preflight verifies that
        derivation against the manifest.
        """

        return action_id_for_resources(resource.value for resource in bundle)


class FixedOrderGreedy(SequentialGreedy):
    """Congestion-only sequential allocation in the manifest's declared order.

    Replaces the earlier "FIFO", which named a queueing discipline this model has no
    way to express.  What remains is the substance the old name was reaching for: one
    task decides at a time, seeing everything decided before it and nothing after.
    """

    prices_conflict = False

    @property
    def name(self) -> str:
        return "fixed_order_greedy"


class ConflictAwareGreedy(SequentialGreedy):
    """The same procedure with the conflict term in each step's objective.

    Replaces the earlier "ConflictSerialize".  It does not serialize anything: it places
    a task away from the tasks it interacts with, which is what a conflict-prediction
    tool would let a team do if the team had somewhere else to put the work.  It uses
    the same frozen interaction oracle that defines workload exposure, which makes it
    the strongest non-pricing comparator and, by construction, oracle-perfect about
    which pairs interact.
    """

    prices_conflict = True

    @property
    def name(self) -> str:
        return "conflict_aware_greedy"


class CentralGreedy(ConflictAwareGreedy):
    """Centralized heuristic: the same objective, a globally chosen visit order.

    The order is the declared heuristic — most-constrained task first, measured by the
    total interaction weight a task carries — rather than the manifest's order.  That is
    the one degree of freedom a central allocator has over a fixed-order one, and
    isolating it is why the two are separate comparators.
    """

    @property
    def name(self) -> str:
        return "central_greedy"

    def order(self, instance: CoordinationInstance) -> tuple[AgentId, ...]:
        def weight(agent: AgentId) -> float:
            return math.fsum(
                instance.task_interaction(agent, other)
                for other in instance.candidates
                if other != agent
            )

        return tuple(
            sorted(
                instance.initial_allocation.agents,
                key=lambda agent: (-weight(agent), agent.value),
            )
        )
