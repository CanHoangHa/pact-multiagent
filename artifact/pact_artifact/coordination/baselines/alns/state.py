from __future__ import annotations

from dataclasses import dataclass, field

try:  # The optional baseline extra supplies the published framework.
    from alns import State as FrameworkState
except ImportError:  # pragma: no cover - exercised only without the optional extra
    class FrameworkState:  # type: ignore[no-redef]
        pass

from ....game import AgentId, Allocation, Bundle
from ...contracts import CoordinationInstance
from ..common import EvaluationLedger, evaluate
from ..mgm2.factorization import PairwiseFactorization


@dataclass
class ALNSState(FrameworkState):
    """Complete allocation state, temporarily partial only during repair."""

    instance: CoordinationInstance
    bundles: dict[AgentId, Bundle]
    ledger: EvaluationLedger
    removed: tuple[AgentId, ...] = ()
    objective_value: float | None = None
    iteration: int = 0
    destroy_operator: str = ""
    repair_operator: str = ""
    factorization: PairwiseFactorization | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.factorization is None:
            object.__setattr__(self, "factorization", PairwiseFactorization(self.instance))

    def objective(self) -> float:
        if self.removed:
            raise ValueError("ALNS objective cannot be requested for a partial state")
        if self.objective_value is None:
            self.objective_value = evaluate(self.instance, self.to_allocation(), self.ledger)
        return self.objective_value

    def to_allocation(self) -> Allocation:
        if self.removed or set(self.bundles) != set(self.instance.candidates):
            raise ValueError("ALNS state is not complete")
        return Allocation(self.bundles)

    def copy(self) -> "ALNSState":
        return ALNSState(
            instance=self.instance,
            bundles=dict(self.bundles),
            ledger=self.ledger,
            removed=tuple(self.removed),
            objective_value=self.objective_value,
            iteration=self.iteration,
            destroy_operator=self.destroy_operator,
            repair_operator=self.repair_operator,
            factorization=self.factorization,
        )

    def with_partial(
        self,
        bundles: dict[AgentId, Bundle],
        removed: tuple[AgentId, ...],
        operator: str,
    ) -> "ALNSState":
        return ALNSState(
            instance=self.instance,
            bundles=bundles,
            ledger=self.ledger,
            removed=removed,
            iteration=self.iteration,
            destroy_operator=operator,
            factorization=self.factorization,
        )
