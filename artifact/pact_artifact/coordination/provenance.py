"""Pure, immutable provenance and pilot planning primitives.

This module deliberately has no filesystem, subprocess, runner, or analysis I/O.
It provides small value objects that callers can use when constructing versioned
locks and validating raw artifacts.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any, Iterable, Literal, Mapping, Sequence

from .cell_plan_families import CELL_PLAN_FAMILIES, SINGLE_GAMMA_FAMILIES
from .protocol import EXACT_REFERENCE_MAX_TASKS

EvidenceClass = Literal["pilot", "confirmatory"]
ArtifactStatus = Literal["active", "superseded"]
AnalysisEligibility = Literal["eligible", "audit_only"]
CellPlanFamily = Literal[
    "primary_gamma",
    "primary_ablation",
    "primary_ablation_core",
    "log_linear_exploratory",
    "established_baseline_exploratory",
    "preregistered_sensitivity",
]
AdaptationStatus = Literal["keep", "increase", "insufficient"]
ReferenceClass = Literal["exact", "budgeted", "no_solution"]

_CHECKSUM_LENGTH = 64


def _text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _checksum(value: str, field: str) -> str:
    value = _text(value, field)
    if (
        value != value.lower()
        or len(value) != _CHECKSUM_LENGTH
        or any(c not in "0123456789abcdef" for c in value)
    ):
        raise ValueError(f"{field} must be a lowercase SHA-256 hexadecimal digest")
    return value


def _choice(value: str, field: str, choices: Sequence[str]) -> str:
    value = _text(value, field)
    if value not in choices:
        allowed = ", ".join(choices)
        raise ValueError(f"{field} must be one of: {allowed}")
    return value


def _finite_positive(value: float, field: str, *, allow_zero: bool = False) -> float:
    value = float(value)
    if not math.isfinite(value) or (value < 0 if allow_zero else value <= 0):
        comparison = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{field} must be finite and {comparison}")
    return value


def canonical_json_bytes(value: Any) -> bytes:
    """Return deterministic UTF-8 JSON bytes for a JSON-compatible value."""

    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("value is not canonical JSON compatible") from exc
    return encoded.encode("utf-8")


def canonical_json_sha256(value: Any) -> str:
    """Return the lowercase SHA-256 digest of :func:`canonical_json_bytes`."""

    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


@dataclass(frozen=True, slots=True)
class ExecutionEnvironmentIdentity:
    """Immutable identity of code, runtime, solver, and experiment inputs."""

    execution_commit: str
    repo_tree_sha256: str
    image_digest: str
    python_version: str
    package_lock_sha256: str
    package_set_sha256: str
    solver_identity: str
    solver_version: str
    protocol_checksum: str
    parameters_checksum: str
    parameters_file_checksum: str
    method_registry_checksum: str
    bundle_checksum: str
    manifest_list_checksum: str

    def __post_init__(self) -> None:
        _text(self.execution_commit, "execution_commit")
        for field in (
            "repo_tree_sha256",
            "package_lock_sha256",
            "package_set_sha256",
            "protocol_checksum",
            "parameters_checksum",
            "parameters_file_checksum",
            "method_registry_checksum",
            "bundle_checksum",
            "manifest_list_checksum",
        ):
            _checksum(getattr(self, field), field)
        for field in (
            "image_digest",
            "python_version",
            "solver_identity",
            "solver_version",
        ):
            _text(getattr(self, field), field)


@dataclass(frozen=True, slots=True)
class CellKey:
    """The immutable identity of one registered execution cell."""

    manifest_id: str
    method_id: str
    gamma: float
    seed_slot: str | int | None = None
    repetition_index: int | None = None

    def __post_init__(self) -> None:
        _text(self.manifest_id, "manifest_id")
        _text(self.method_id, "method_id")
        gamma = _finite_positive(self.gamma, "gamma", allow_zero=True)
        object.__setattr__(self, "gamma", gamma)
        if self.seed_slot is not None and not isinstance(self.seed_slot, (str, int)):
            raise ValueError("seed_slot must be a string, integer, or None")
        if self.repetition_index is not None and (
            not isinstance(self.repetition_index, int) or self.repetition_index < 0
        ):
            raise ValueError("repetition_index must be a non-negative integer or None")


def reject_duplicate_cell_keys(cell_keys: Iterable[CellKey]) -> tuple[CellKey, ...]:
    """Return cell keys in order, raising if any key occurs more than once."""

    keys = tuple(cell_keys)
    if any(not isinstance(key, CellKey) for key in keys):
        raise TypeError("cell_keys must contain only CellKey instances")
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate cell key")
    return keys


@dataclass(frozen=True, slots=True)
class CellPlanLock:
    """An immutable lock for exactly one primary or sensitivity cell plan."""

    cell_plan_id: str
    cell_plan_family: CellPlanFamily
    cell_plan_checksum: str
    gamma_values: tuple[float, ...]
    bundle_checksum: str
    manifest_list_checksum: str
    protocol_checksum: str
    parameters_checksum: str
    method_registry_checksum: str
    evidence_class: EvidenceClass = "pilot"
    cell_keys: tuple[CellKey, ...] = ()

    @staticmethod
    def checksum_for(cell_keys: Iterable[CellKey]) -> str:
        keys = reject_duplicate_cell_keys(cell_keys)
        payload = sorted(
            (
                {
                    "manifest_id": key.manifest_id,
                    "method_id": key.method_id,
                    "gamma": key.gamma,
                    "seed_slot": key.seed_slot,
                    "repetition_index": key.repetition_index,
                }
                for key in keys
            ),
            key=lambda item: (
                item["manifest_id"],
                item["method_id"],
                item["gamma"],
                str(item["seed_slot"]),
                -1 if item["repetition_index"] is None else item["repetition_index"],
            ),
        )
        return canonical_json_sha256(payload)

    def __post_init__(self) -> None:
        _text(self.cell_plan_id, "cell_plan_id")
        _choice(
            self.cell_plan_family,
            "cell_plan_family",
            CELL_PLAN_FAMILIES,
        )
        provided_checksum = _checksum(
            self.cell_plan_checksum, "cell_plan_checksum"
        )
        _choice(self.evidence_class, "evidence_class", ("pilot", "confirmatory"))
        if not self.gamma_values:
            raise ValueError("gamma_values must not be empty")
        normalized = tuple(_finite_positive(gamma, "gamma", allow_zero=True) for gamma in self.gamma_values)
        if len(set(normalized)) != len(normalized):
            raise ValueError("gamma_values must be unique")
        if self.cell_plan_family in SINGLE_GAMMA_FAMILIES and len(normalized) != 1:
            raise ValueError(f"{self.cell_plan_family} must contain exactly one gamma")
        for field in (
            "bundle_checksum",
            "manifest_list_checksum",
            "protocol_checksum",
            "parameters_checksum",
            "method_registry_checksum",
        ):
            _checksum(getattr(self, field), field)
        cell_keys = tuple(self.cell_keys)
        reject_duplicate_cell_keys(cell_keys)
        if any(key.gamma not in normalized for key in cell_keys):
            raise ValueError("cell key gamma is not present in gamma_values")
        object.__setattr__(self, "gamma_values", normalized)
        object.__setattr__(self, "cell_keys", cell_keys)
        expected_checksum = self.checksum_for(cell_keys)
        if provided_checksum != expected_checksum:
            raise ValueError(
                "cell_plan_checksum does not match the canonical cell keys"
            )


def _estimand_payload(
    *,
    lock_version: str,
    endpoint_metric: str,
    comparator_reference: str,
    primary_gamma: float,
    manifest_collapse_rule: str,
    repository_aggregation_rule: str,
    missing_data_rule: str,
    duplicate_cell_policy: str,
    exact_reference_max_n: int,
    exact_reference_requires_verified_proof: bool,
) -> dict[str, Any]:
    return {
        "lock_version": lock_version,
        "endpoint_metric": endpoint_metric,
        "comparator_reference": comparator_reference,
        "primary_gamma": primary_gamma,
        "manifest_collapse_rule": manifest_collapse_rule,
        "repository_aggregation_rule": repository_aggregation_rule,
        "missing_data_rule": missing_data_rule,
        "duplicate_cell_policy": duplicate_cell_policy,
        "exact_reference_max_n": exact_reference_max_n,
        "exact_reference_requires_verified_proof": exact_reference_requires_verified_proof,
    }


@dataclass(frozen=True, slots=True)
class ConfirmatoryEstimandLock:
    """Versioned, immutable estimand contract fixed before the pilot."""

    lock_version: str
    endpoint_metric: str
    comparator_reference: str
    primary_gamma: float
    manifest_collapse_rule: str
    repository_aggregation_rule: str
    missing_data_rule: str
    estimand_checksum: str
    duplicate_cell_policy: str = "reject"
    exact_reference_max_n: int = EXACT_REFERENCE_MAX_TASKS
    exact_reference_requires_verified_proof: bool = True

    @classmethod
    def checksum_for(
        cls,
        *,
        lock_version: str,
        endpoint_metric: str,
        comparator_reference: str,
        primary_gamma: float,
        manifest_collapse_rule: str,
        repository_aggregation_rule: str,
        missing_data_rule: str,
        duplicate_cell_policy: str = "reject",
        exact_reference_max_n: int = EXACT_REFERENCE_MAX_TASKS,
        exact_reference_requires_verified_proof: bool = True,
    ) -> str:
        return canonical_json_sha256(
            _estimand_payload(
                lock_version=lock_version,
                endpoint_metric=endpoint_metric,
                comparator_reference=comparator_reference,
                primary_gamma=float(primary_gamma),
                manifest_collapse_rule=manifest_collapse_rule,
                repository_aggregation_rule=repository_aggregation_rule,
                missing_data_rule=missing_data_rule,
                duplicate_cell_policy=duplicate_cell_policy,
                exact_reference_max_n=exact_reference_max_n,
                exact_reference_requires_verified_proof=exact_reference_requires_verified_proof,
            )
        )

    @classmethod
    def create(
        cls,
        *,
        endpoint_metric: str,
        comparator_reference: str,
        primary_gamma: float,
        manifest_collapse_rule: str,
        repository_aggregation_rule: str,
        missing_data_rule: str,
        lock_version: str = "v1",
        duplicate_cell_policy: str = "reject",
        exact_reference_max_n: int = EXACT_REFERENCE_MAX_TASKS,
        exact_reference_requires_verified_proof: bool = True,
    ) -> "ConfirmatoryEstimandLock":
        checksum = cls.checksum_for(
            lock_version=lock_version,
            endpoint_metric=endpoint_metric,
            comparator_reference=comparator_reference,
            primary_gamma=primary_gamma,
            manifest_collapse_rule=manifest_collapse_rule,
            repository_aggregation_rule=repository_aggregation_rule,
            missing_data_rule=missing_data_rule,
            duplicate_cell_policy=duplicate_cell_policy,
            exact_reference_max_n=exact_reference_max_n,
            exact_reference_requires_verified_proof=exact_reference_requires_verified_proof,
        )
        return cls(
            lock_version=lock_version,
            endpoint_metric=endpoint_metric,
            comparator_reference=comparator_reference,
            primary_gamma=primary_gamma,
            manifest_collapse_rule=manifest_collapse_rule,
            repository_aggregation_rule=repository_aggregation_rule,
            missing_data_rule=missing_data_rule,
            estimand_checksum=checksum,
            duplicate_cell_policy=duplicate_cell_policy,
            exact_reference_max_n=exact_reference_max_n,
            exact_reference_requires_verified_proof=exact_reference_requires_verified_proof,
        )

    def __post_init__(self) -> None:
        _choice(self.lock_version, "lock_version", ("v1",))
        for field in (
            "endpoint_metric",
            "comparator_reference",
            "manifest_collapse_rule",
            "repository_aggregation_rule",
            "missing_data_rule",
        ):
            _text(getattr(self, field), field)
        gamma = _finite_positive(self.primary_gamma, "primary_gamma", allow_zero=True)
        object.__setattr__(self, "primary_gamma", gamma)
        if self.duplicate_cell_policy != "reject":
            raise ValueError("duplicate_cell_policy must be 'reject'")
        if self.exact_reference_max_n != EXACT_REFERENCE_MAX_TASKS:
            raise ValueError(
                "exact_reference_max_n must match the frozen exact-reference policy"
            )
        if self.exact_reference_requires_verified_proof is not True:
            raise ValueError("exact-reference eligibility requires verified proof")
        provided = _checksum(self.estimand_checksum, "estimand_checksum")
        expected = self.checksum_for(
            lock_version=self.lock_version,
            endpoint_metric=self.endpoint_metric,
            comparator_reference=self.comparator_reference,
            primary_gamma=gamma,
            manifest_collapse_rule=self.manifest_collapse_rule,
            repository_aggregation_rule=self.repository_aggregation_rule,
            missing_data_rule=self.missing_data_rule,
            duplicate_cell_policy=self.duplicate_cell_policy,
            exact_reference_max_n=self.exact_reference_max_n,
            exact_reference_requires_verified_proof=self.exact_reference_requires_verified_proof,
        )
        if provided != expected:
            raise ValueError("estimand_checksum does not match the locked estimand")

    def reference_class(
        self,
        *,
        task_count: int,
        solution_verified: bool,
        optimality_proven: bool,
        process_gone: bool = True,
    ) -> ReferenceClass:
        """Classify an ILP result without promoting budgeted runs to exact."""

        if isinstance(task_count, bool) or not isinstance(task_count, int) or task_count < 1:
            raise ValueError("task_count must be a positive integer")
        if task_count > self.exact_reference_max_n:
            return "budgeted"
        if solution_verified and optimality_proven and process_gone:
            return "exact"
        return "no_solution"


@dataclass(frozen=True, slots=True)
class ArtifactLifecycle:
    """Lifecycle state kept separate from scientific evidence class."""

    artifact_status: ArtifactStatus = "active"
    analysis_eligibility: AnalysisEligibility = "eligible"
    resume_eligible: bool = True

    def __post_init__(self) -> None:
        _choice(
            self.artifact_status,
            "artifact_status",
            ("active", "superseded"),
        )
        _choice(
            self.analysis_eligibility,
            "analysis_eligibility",
            ("eligible", "audit_only"),
        )
        if self.artifact_status == "superseded":
            if self.analysis_eligibility != "audit_only":
                raise ValueError("superseded artifacts must be audit_only")
            if self.resume_eligible:
                raise ValueError("superseded artifacts cannot be resumable")


@dataclass(frozen=True, slots=True)
class SupersessionRecord:
    """Immutable record that quarantines an old run from resume and inference."""

    run_id: str
    reason: str
    artifact_checksum: str
    superseded_by: str | None = None
    artifact_status: ArtifactStatus = "superseded"
    analysis_eligibility: AnalysisEligibility = "audit_only"
    resume_eligible: bool = False

    def __post_init__(self) -> None:
        _text(self.run_id, "run_id")
        _text(self.reason, "reason")
        _checksum(self.artifact_checksum, "artifact_checksum")
        if self.superseded_by is not None:
            _text(self.superseded_by, "superseded_by")
        ArtifactLifecycle(
            artifact_status=self.artifact_status,
            analysis_eligibility=self.analysis_eligibility,
            resume_eligible=self.resume_eligible,
        )
        if self.artifact_status != "superseded":
            raise ValueError("a SupersessionRecord must have artifact_status='superseded'")


@dataclass(frozen=True, slots=True)
class BlindedVarianceInputs:
    """Outcome-blinded inputs used by the sample-size rule."""

    current_repository_count: int
    contrast_variance: float
    available_repository_count: int

    def __post_init__(self) -> None:
        if not isinstance(self.current_repository_count, int) or self.current_repository_count < 0:
            raise ValueError("current_repository_count must be a non-negative integer")
        _finite_positive(self.contrast_variance, "contrast_variance", allow_zero=True)
        if not isinstance(self.available_repository_count, int) or self.available_repository_count < 0:
            raise ValueError("available_repository_count must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class SampleSizeAdaptationDecision:
    status: AdaptationStatus
    current_repository_count: int
    required_repository_count: int
    final_repository_count: int
    reason: str


@dataclass(frozen=True, slots=True)
class SampleSizeAdaptationRule:
    """Deterministically keep or increase repository count from blinded variance."""

    k_min: int
    k_max: int
    block_size: int
    minimum_effect: float
    critical_value_alpha: float
    critical_value_power: float

    def __post_init__(self) -> None:
        if not isinstance(self.k_min, int) or self.k_min < 1:
            raise ValueError("k_min must be a positive integer")
        if not isinstance(self.k_max, int) or self.k_max < self.k_min:
            raise ValueError("k_max must be an integer >= k_min")
        if not isinstance(self.block_size, int) or self.block_size < 1:
            raise ValueError("block_size must be a positive integer")
        _finite_positive(self.minimum_effect, "minimum_effect")
        _finite_positive(self.critical_value_alpha, "critical_value_alpha")
        _finite_positive(self.critical_value_power, "critical_value_power")

    def decide(self, inputs: BlindedVarianceInputs) -> SampleSizeAdaptationDecision:
        if inputs.current_repository_count > self.k_max:
            raise ValueError("current repository count cannot exceed k_max")
        required_raw = (
            (self.critical_value_alpha + self.critical_value_power) ** 2
            * inputs.contrast_variance
            / self.minimum_effect**2
        )
        required = max(self.k_min, inputs.current_repository_count, math.ceil(required_raw))
        required = math.ceil(required / self.block_size) * self.block_size
        if required > self.k_max or required > inputs.available_repository_count:
            return SampleSizeAdaptationDecision(
                status="insufficient",
                current_repository_count=inputs.current_repository_count,
                required_repository_count=required,
                final_repository_count=inputs.current_repository_count,
                reason="required repository count exceeds the allowed or available pool",
            )
        status: AdaptationStatus = "keep" if required == inputs.current_repository_count else "increase"
        return SampleSizeAdaptationDecision(
            status=status,
            current_repository_count=inputs.current_repository_count,
            required_repository_count=required,
            final_repository_count=required,
            reason="repository count is retained or increased by the pre-registered rule",
        )


def validate_provenance_values(
    *,
    evidence_class: EvidenceClass,
    artifact_status: ArtifactStatus,
    analysis_eligibility: AnalysisEligibility,
) -> None:
    """Validate the small shared provenance vocabulary."""

    _choice(evidence_class, "evidence_class", ("pilot", "confirmatory"))
    _choice(artifact_status, "artifact_status", ("active", "superseded"))
    _choice(analysis_eligibility, "analysis_eligibility", ("eligible", "audit_only"))
    if artifact_status == "superseded" and analysis_eligibility != "audit_only":
        raise ValueError("superseded artifacts must be audit_only")
