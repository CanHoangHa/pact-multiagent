"""Centralized weighted-degree greedy allocation comparator."""

from __future__ import annotations

import math

from ...game import AgentId
from ..contracts import CoordinationInstance
from .conflict_aware_greedy import ConflictAwareGreedy


class CentralGreedy(ConflictAwareGreedy):
    """Use descending task interaction degree, then the task ID, as visit order."""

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
