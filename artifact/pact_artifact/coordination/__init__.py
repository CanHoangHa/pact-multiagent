"""Method-neutral contracts for PACT and allocation baselines."""

from .contracts import (
    CoordinationInstance,
    CoordinationMethod,
    CoordinationResult,
    DecisionKind,
    DecisionRecord,
    DiagnosticValue,
    MethodTranscript,
    RunBudget,
    TerminationReason,
    run_coordination,
    validate_coordination_result,
    validate_transcript,
)
from .adapter import AdaptedEpisode, adapt, action_id
from .evaluator import EPISODE_COLUMNS, EpisodeRow, evaluate_trace, rows_to_csv
from .methods import (
    METHODS,
    CentralGreedy,
    ConflictAwareGreedy,
    FixedOrderGreedy,
    IlpMethod,
    IndependentChoice,
)
from .pact import PactMethod, PactMethodConfig
from .parameters import Parameters, load_parameters
from .runner import (
    AllocationRunner,
    RunOutcome,
    TraceAlreadyExists,
    TranscriptInconsistency,
)

__all__ = [
    "EPISODE_COLUMNS",
    "METHODS",
    "AdaptedEpisode",
    "AllocationRunner",
    "CoordinationInstance",
    "DecisionKind",
    "DecisionRecord",
    "MethodTranscript",
    "CoordinationMethod",
    "CoordinationResult",
    "DiagnosticValue",
    "EpisodeRow",
    "CentralGreedy",
    "ConflictAwareGreedy",
    "FixedOrderGreedy",
    "IlpMethod",
    "IndependentChoice",
    "PactMethod",
    "PactMethodConfig",
    "Parameters",
    "RunOutcome",
    "TraceAlreadyExists",
    "TranscriptInconsistency",
    "RunBudget",
    "TerminationReason",
    "action_id",
    "adapt",
    "evaluate_trace",
    "load_parameters",
    "rows_to_csv",
    "run_coordination",
    "validate_transcript",
    "validate_coordination_result",
]
