"""Confirmatory allocation methods behind one contract (docs/PLAN.md section 6.2)."""

from ..pact import (
    PactConflictOnly,
    PactCongestionOnly,
    PactLogLinear,
    PactMethod,
    PactMethodConfig,
    PactNoPrices,
)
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

ABLATIONS = {
    "pact_no_prices": PactNoPrices,
    "pact_congestion_only": PactCongestionOnly,
    "pact_conflict_only": PactConflictOnly,
    "pact_log_linear": PactLogLinear,
}

RUNNABLE_METHODS = {**METHODS, **ABLATIONS}

PRIMARY_METHODS = (
    "independent_choice",
    "fixed_order_greedy",
    "conflict_aware_greedy",
    "central_greedy",
    "ilp",
    "pact",
)

ABLATION_METHODS = (
    "pact_no_prices",
    "pact_congestion_only",
    "pact_conflict_only",
    "pact_log_linear",
)

RQ3_METHODS = (*ABLATION_METHODS[:3], "pact", ABLATION_METHODS[3])

__all__ = [
    "METHODS",
    "ABLATIONS",
    "RUNNABLE_METHODS",
    "PRIMARY_METHODS",
    "ABLATION_METHODS",
    "RQ3_METHODS",
    "CentralGreedy",
    "ConflictAwareGreedy",
    "FixedOrderGreedy",
    "IlpMethod",
    "IndependentChoice",
    "PactMethod",
    "PactMethodConfig",
    "PactNoPrices",
    "PactCongestionOnly",
    "PactConflictOnly",
    "PactLogLinear",
    "SolverReport",
    "SolverUnavailable",
    "enumerate_optimum",
]
