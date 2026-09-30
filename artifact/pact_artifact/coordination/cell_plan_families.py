"""Single ownership point for runtime cell-plan family semantics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PRIMARY_FAMILY = "primary_gamma"
LEGACY_ABLATION_FAMILY = "primary_ablation"
CORE_ABLATION_FAMILY = "primary_ablation_core"
LOG_LINEAR_EXPLORATORY_FAMILY = "log_linear_exploratory"
ESTABLISHED_BASELINE_EXPLORATORY_FAMILY = "established_baseline_exploratory"
SENSITIVITY_FAMILY = "preregistered_sensitivity"

CELL_PLAN_FAMILIES = (
    PRIMARY_FAMILY,
    LEGACY_ABLATION_FAMILY,
    CORE_ABLATION_FAMILY,
    LOG_LINEAR_EXPLORATORY_FAMILY,
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    SENSITIVITY_FAMILY,
)
SINGLE_GAMMA_FAMILIES = frozenset(CELL_PLAN_FAMILIES) - {SENSITIVITY_FAMILY}
SCALAR_PARAMETER_FAMILIES = SINGLE_GAMMA_FAMILIES

CORE_ABLATION_METHODS = (
    "pact",
    "pact_no_prices",
    "pact_congestion_only",
    "pact_conflict_only",
)
LOG_LINEAR_EXPLORATORY_METHODS = ("pact", "pact_log_linear")
LOG_LINEAR_EXPLORATORY_SEED_SLOTS = (0, 2, 4)
LOG_LINEAR_EXPLORATORY_REPETITIONS = (0, 1)
ESTABLISHED_BASELINE_EXPLORATORY_METHODS = ("pact",)
ESTABLISHED_BASELINE_EXTENSION_METHODS = ("pact", "alns", "dgls")
ESTABLISHED_BASELINE_EXPLORATORY_SEED_SLOTS = (0, 2, 4)
ESTABLISHED_BASELINE_EXPLORATORY_REPETITIONS = (0, 1)
SELECTION_BOUND_FAMILIES = frozenset(
    {
        LOG_LINEAR_EXPLORATORY_FAMILY,
        ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    }
)
CONFIRMATORY_INFERENCE_CLASS = "confirmatory"
EXPLORATORY_INFERENCE_CLASS = "exploratory_sensitivity"
INFERENCE_CLASSES = (
    CONFIRMATORY_INFERENCE_CLASS,
    EXPLORATORY_INFERENCE_CLASS,
)


@dataclass(frozen=True, slots=True)
class CellPlanSemantics:
    gamma_values: tuple[float, ...]
    method_ids: tuple[str, ...]
    seed_slots: tuple[int, ...]
    repetitions: tuple[int, ...]

    def includes(self, cell: Any) -> bool:
        return (
            float(cell.gamma) in self.gamma_values
            and str(cell.method_id) in self.method_ids
            and int(cell.seed_slot) in self.seed_slots
            and int(cell.repetition_index) in self.repetitions
        )


def family_semantics(protocol: Any, family: str) -> CellPlanSemantics:
    """Resolve one family without modifying the frozen runtime protocol."""

    if family not in CELL_PLAN_FAMILIES:
        raise ValueError(f"cell_plan_family must be one of {CELL_PLAN_FAMILIES}")
    protocol_version = str(getattr(protocol, "protocol_version", ""))
    legacy_defaults_allowed = protocol_version in {
        "runtime-confirmatory-v1",
        "runtime-confirmatory-v2",
        "runtime-confirmatory-v3",
        "runtime-confirmatory-v4",
    }
    if not hasattr(protocol, "seed_slots") and not legacy_defaults_allowed:
        raise ValueError("runtime protocol lacks registered seed slots")
    if not hasattr(protocol, "repetitions") and not legacy_defaults_allowed:
        raise ValueError("runtime protocol lacks registered repetitions")
    registered_slots = tuple(
        int(value) for value in getattr(protocol, "seed_slots", range(6))
    )
    registered_repetitions = tuple(
        range(int(getattr(protocol, "repetitions", 6)))
    )
    slots = registered_slots
    repetitions = registered_repetitions
    if family == PRIMARY_FAMILY:
        methods = tuple(protocol.primary_methods)
        gammas = (float(protocol.primary_gamma),)
    elif family == LEGACY_ABLATION_FAMILY:
        methods = ("pact", *tuple(protocol.ablation_methods))
        gammas = (float(protocol.primary_gamma),)
    elif family == CORE_ABLATION_FAMILY:
        methods = CORE_ABLATION_METHODS
        gammas = (float(protocol.primary_gamma),)
    elif family == LOG_LINEAR_EXPLORATORY_FAMILY:
        methods = LOG_LINEAR_EXPLORATORY_METHODS
        gammas = (float(protocol.primary_gamma),)
        slots = LOG_LINEAR_EXPLORATORY_SEED_SLOTS
        repetitions = LOG_LINEAR_EXPLORATORY_REPETITIONS
    elif family == ESTABLISHED_BASELINE_EXPLORATORY_FAMILY:
        # The v5 registry remains frozen.  PACT is the locked authority cell;
        # ALNS/DGLS are additive methods bound by extension_contract in the
        # release lock and verified by the extension runner.
        methods = ESTABLISHED_BASELINE_EXPLORATORY_METHODS
        gammas = (float(protocol.primary_gamma),)
        slots = ESTABLISHED_BASELINE_EXPLORATORY_SEED_SLOTS
        repetitions = ESTABLISHED_BASELINE_EXPLORATORY_REPETITIONS
    else:
        methods = (*tuple(protocol.primary_methods), *tuple(protocol.ablation_methods))
        gammas = tuple(
            float(gamma)
            for gamma in protocol.gamma_sweep
            if float(gamma) != float(protocol.primary_gamma)
        )
        if not gammas:
            raise ValueError("sensitivity cell-plan has no registered non-primary gamma")

    registered = {*protocol.primary_methods, *protocol.ablation_methods}
    if not methods or not set(methods).issubset(registered):
        raise ValueError(f"{family} contains an unregistered method")
    if not set(slots).issubset(set(registered_slots)):
        raise ValueError(f"{family} contains an unregistered seed slot")
    if not set(repetitions).issubset(set(registered_repetitions)):
        raise ValueError(f"{family} contains an unregistered repetition")
    return CellPlanSemantics(gammas, methods, slots, repetitions)


def family_path_token(family: str) -> str:
    return {
        PRIMARY_FAMILY: "primary",
        LEGACY_ABLATION_FAMILY: "ablation",
        CORE_ABLATION_FAMILY: "ablation-core",
        LOG_LINEAR_EXPLORATORY_FAMILY: "log-linear-sensitivity",
        ESTABLISHED_BASELINE_EXPLORATORY_FAMILY: "established-baseline-exploratory",
        SENSITIVITY_FAMILY: "sensitivity",
    }[family]


def family_inference_class(family: str) -> str:
    if family not in CELL_PLAN_FAMILIES:
        raise ValueError(f"cell_plan_family must be one of {CELL_PLAN_FAMILIES}")
    return (
        EXPLORATORY_INFERENCE_CLASS
        if family in {
            LOG_LINEAR_EXPLORATORY_FAMILY,
            ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
        }
        else CONFIRMATORY_INFERENCE_CLASS
    )


__all__ = [
    "CELL_PLAN_FAMILIES",
    "CORE_ABLATION_FAMILY",
    "CORE_ABLATION_METHODS",
    "ESTABLISHED_BASELINE_EXPLORATORY_FAMILY",
    "ESTABLISHED_BASELINE_EXPLORATORY_METHODS",
    "ESTABLISHED_BASELINE_EXTENSION_METHODS",
    "ESTABLISHED_BASELINE_EXPLORATORY_REPETITIONS",
    "ESTABLISHED_BASELINE_EXPLORATORY_SEED_SLOTS",
    "CONFIRMATORY_INFERENCE_CLASS",
    "EXPLORATORY_INFERENCE_CLASS",
    "INFERENCE_CLASSES",
    "LEGACY_ABLATION_FAMILY",
    "LOG_LINEAR_EXPLORATORY_FAMILY",
    "LOG_LINEAR_EXPLORATORY_METHODS",
    "LOG_LINEAR_EXPLORATORY_REPETITIONS",
    "LOG_LINEAR_EXPLORATORY_SEED_SLOTS",
    "PRIMARY_FAMILY",
    "SELECTION_BOUND_FAMILIES",
    "SCALAR_PARAMETER_FAMILIES",
    "SENSITIVITY_FAMILY",
    "SINGLE_GAMMA_FAMILIES",
    "CellPlanSemantics",
    "family_path_token",
    "family_inference_class",
    "family_semantics",
]
