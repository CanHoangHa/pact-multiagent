"""IndependentChoice: every task takes its own cheapest placement, ignoring others.

``docs/PLAN.md`` section 6.2, comparator 1.  It replaces the earlier "NoCoord" name,
which implied a coordination protocol was switched off; what is switched off here is
the externality, not a protocol.

Each task scores its candidates against an empty world — no other task's occupancy, no
conflict term — and commits its minimum.  That is exactly the behaviour the two prices
exist to correct, so this method is the lower bound the rest of the comparator set is
read against.
"""

from __future__ import annotations

import math

from ...game import Allocation, Bundle, ResourceId
from ..contracts import (
    CoordinationInstance,
    CoordinationResult,
    RunBudget,
    TerminationReason,
)


class IndependentChoice:
    """Method-neutral contract implementation; no shared state, no ordering effects."""

    @property
    def name(self) -> str:
        return "independent_choice"

    def run(
        self, instance: CoordinationInstance, budget: RunBudget
    ) -> CoordinationResult:
        chosen: dict = {}
        decisions = 0
        for agent in instance.initial_allocation.agents:
            if decisions >= budget.max_decisions:
                return CoordinationResult(
                    final_allocation=Allocation(
                        {**dict(instance.initial_allocation.items()), **chosen}
                    ),
                    decisions=decisions,
                    termination=TerminationReason.BUDGET_EXHAUSTED,
                    diagnostics={"tasks_decided": len(chosen)},
                )
            chosen[agent] = self.best_bundle(instance, agent)
            decisions += 1

        return CoordinationResult(
            final_allocation=Allocation(chosen),
            decisions=decisions,
            termination=TerminationReason.COMPLETED,
            diagnostics={"tasks_decided": len(chosen)},
        )

    def best_bundle(self, instance: CoordinationInstance, agent) -> Bundle:
        """Cheapest candidate in an empty world; ties break on the canonical order."""

        best_bundle = None
        best_cost = math.inf
        for candidate in instance.candidates[agent]:
            cost = self.solo_cost(instance, candidate)
            if cost < best_cost - 1e-12:
                best_bundle, best_cost = candidate, cost
        assert best_bundle is not None
        return best_bundle

    @staticmethod
    def solo_cost(instance: CoordinationInstance, bundle: Bundle) -> float:
        """Delay of occupying ``bundle`` alone: no other occupancy, no conflict term."""

        return math.fsum(
            instance.delays.delay(ResourceId(resource.value), 1) for resource in bundle
        )
