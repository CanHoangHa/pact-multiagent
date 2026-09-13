"""Method-neutral contracts for PACT and allocation baselines."""

from .contracts import (
    CoordinationInstance,
    CoordinationMethod,
    CoordinationResult,
    DiagnosticValue,
    RunBudget,
    TerminationReason,
    run_coordination,
    validate_coordination_result,
)
from .adapter import AdaptedEpisode, adapt, action_id
from .evaluator import EPISODE_COLUMNS, EpisodeRow, evaluate_trace, rows_to_csv
from .methods import METHODS, IndependentChoice
from .pact import PactMethod, PactMethodConfig
from .parameters import Parameters, load_parameters
from .runner import AllocationRunner, RunOutcome

__all__ = [
    "EPISODE_COLUMNS",
    "METHODS",
    "AdaptedEpisode",
    "AllocationRunner",
    "CoordinationInstance",
    "CoordinationMethod",
    "CoordinationResult",
    "DiagnosticValue",
    "EpisodeRow",
    "IndependentChoice",
    "PactMethod",
    "PactMethodConfig",
    "Parameters",
    "RunOutcome",
    "RunBudget",
    "TerminationReason",
    "action_id",
    "adapt",
    "evaluate_trace",
    "load_parameters",
    "rows_to_csv",
    "run_coordination",
    "validate_coordination_result",
]
