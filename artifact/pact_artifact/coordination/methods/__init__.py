"""Confirmatory allocation methods behind one contract (docs/PLAN.md section 6.2)."""

from .pact import (
    PactConflictOnly,
    PactCongestionOnly,
    PactLogLinear,
    PactMethod,
    PactMethodConfig,
    PactNoPrices,
)
from .central_greedy import CentralGreedy
from .conflict_aware_greedy import ConflictAwareGreedy
from .fixed_order_greedy import FixedOrderGreedy
from .ilp import IlpMethod, SolverReport, SolverUnavailable, enumerate_optimum
from .independent_choice import IndependentChoice
from .alns import ALNSMethod
from .dgls import DGLSMethod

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

# These are deliberately not appended to RUNNABLE_METHODS.  That registry is part of
# the frozen confirmatory protocol.  The extension runner uses this additive family.
EXTENSION_METHODS = {
    "alns": ALNSMethod,
    "dgls": DGLSMethod,
}
EXTENSION_METHOD_IDS = tuple(EXTENSION_METHODS)


def validate_method_registry(protocol) -> None:
    """Validate the executable registry against a loaded runtime protocol."""

    expected = (*protocol.primary_methods, *protocol.ablation_methods)
    if tuple(protocol.primary_methods) != PRIMARY_METHODS:
        raise ValueError("method registry primary order does not match runnable registry")
    if tuple(protocol.ablation_methods) != ABLATION_METHODS:
        raise ValueError("method registry ablation order does not match runnable registry")
    if tuple(RUNNABLE_METHODS) != expected:
        raise ValueError("method registry names or order do not match protocol registry")
    for method_id in expected:
        factory = RUNNABLE_METHODS[method_id]
        try:
            method_name = factory().name
        except Exception as error:
            raise ValueError(
                f"method registry factory cannot be constructed: {method_id}"
            ) from error
        if method_name != method_id:
            raise ValueError(
                f"method registry factory name mismatch: {method_id} != {method_name}"
            )

__all__ = [
    "METHODS",
    "ABLATIONS",
    "RUNNABLE_METHODS",
    "PRIMARY_METHODS",
    "ABLATION_METHODS",
    "RQ3_METHODS",
    "EXTENSION_METHODS",
    "EXTENSION_METHOD_IDS",
    "validate_method_registry",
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
    "ALNSMethod",
    "DGLSMethod",
    "SolverReport",
    "SolverUnavailable",
    "enumerate_optimum",
]
