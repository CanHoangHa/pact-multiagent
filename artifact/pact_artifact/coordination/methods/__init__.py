"""Confirmatory allocation methods behind one contract (docs/PLAN.md section 6.2)."""

from ..pact import PactMethod, PactMethodConfig
from .greedy import CentralGreedy, ConflictAwareGreedy, FixedOrderGreedy
from .ilp import IlpMethod, SolverReport, SolverUnavailable, enumerate_optimum
from .independent_choice import IndependentChoice

#: Registry the runner scripts resolve method names through.  A method is usable by the
#: harness only once it appears here, so a half-wired method cannot silently produce a
#: trace.  The order is the comparator order of PLAN section 6.2.
METHODS = {
    "independent_choice": IndependentChoice,
    "fixed_order_greedy": FixedOrderGreedy,
    "conflict_aware_greedy": ConflictAwareGreedy,
    "central_greedy": CentralGreedy,
    "ilp": IlpMethod,
    "pact": PactMethod,
}

__all__ = [
    "METHODS",
    "CentralGreedy",
    "ConflictAwareGreedy",
    "FixedOrderGreedy",
    "IlpMethod",
    "IndependentChoice",
    "PactMethod",
    "PactMethodConfig",
    "SolverReport",
    "SolverUnavailable",
    "enumerate_optimum",
]
