from __future__ import annotations

from dataclasses import dataclass

from .contracts import DelayProvider, InteractionGraph
from .cost import _validate_nonnegative_finite
from .pricing import priced_cost
from .types import AgentId, Allocation, Bundle, CandidateSet


@dataclass(frozen=True)
class BestResponseDecision:
    """Result of Algorithm 1's filtered best-response step."""

    agent: AgentId
    current_bundle: Bundle
    best_bundle: Bundle
    current_cost: float
    best_cost: float
    epsilon: float

    @property
    def improvement(self) -> float:
        return self.current_cost - self.best_cost

    @property
    def should_move(self) -> bool:
        return self.best_cost < self.current_cost - self.epsilon


def best_response(
    agent: AgentId,
    allocation: Allocation,
    candidates: CandidateSet,
    graph: InteractionGraph,
    delays: DelayProvider,
    gamma: float,
    epsilon: float = 0.0,
) -> BestResponseDecision:
    """Evaluate Algorithm 1 lines 5-10 against one immutable allocation."""

    epsilon = _validate_nonnegative_finite(epsilon, "epsilon")
    current_bundle = allocation.bundle_of(agent)
    if current_bundle not in candidates:
        raise ValueError("the agent's current bundle must belong to its CandidateSet")

    scored = tuple(
        (
            _validate_nonnegative_finite(
                priced_cost(
                    agent,
                    allocation.with_bundle(agent, candidate),
                    graph,
                    delays,
                    gamma,
                ),
                "priced candidate cost",
            ),
            candidate,
        )
        for candidate in candidates
    )
    best_cost, best_bundle = min(scored, key=lambda item: (item[0], item[1].sort_key))
    current_cost = next(cost for cost, candidate in scored if candidate == current_bundle)
    return BestResponseDecision(
        agent=agent,
        current_bundle=current_bundle,
        best_bundle=best_bundle,
        current_cost=current_cost,
        best_cost=best_cost,
        epsilon=epsilon,
    )
