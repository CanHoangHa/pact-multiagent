"""Confirmatory allocation methods behind one contract (docs/PLAN.md section 6.2)."""

from dataclasses import fields
from enum import Enum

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
        if protocol.protocol_version == "runtime-confirmatory-v2":
            configured = protocol.method_configs.get(method_id)
            if not isinstance(configured, dict) and not hasattr(configured, "get"):
                raise ValueError(f"method config is missing: {method_id}")
            implementation = f"{factory.__module__}.{factory.__qualname__}"
            if configured.get("implementation") != implementation:
                raise ValueError(
                    f"method implementation identity drift: {method_id}"
                )
            actual_effective = _resolved_effective_config(method_id, factory, protocol)
            expected_effective = configured.get("effective")
            if dict(expected_effective or {}) != actual_effective:
                raise ValueError(f"method effective config drift: {method_id}")


def _resolved_effective_config(method_id, factory, protocol) -> dict[str, object]:
    """Resolve constructor defaults once for the v2 protocol identity check."""

    if method_id == "ilp":
        return dict(protocol.ilp)
    instance = factory()
    config = getattr(instance, "_config", None)
    if config is None:
        return {}
    resolved: dict[str, object] = {}
    for field in fields(config):
        value = getattr(config, field.name)
        resolved[field.name] = value.value if isinstance(value, Enum) else value
    return resolved

__all__ = [
    "METHODS",
    "ABLATIONS",
    "RUNNABLE_METHODS",
    "PRIMARY_METHODS",
    "ABLATION_METHODS",
    "RQ3_METHODS",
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
    "SolverReport",
    "SolverUnavailable",
    "enumerate_optimum",
]
