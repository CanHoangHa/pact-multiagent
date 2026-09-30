"""Frozen repository-level paired analysis for confirmatory episode rows."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from statistics import fmean
from typing import Iterable, Iterator, Mapping, Sequence

from .coordination.cell_plan_families import (
    CELL_PLAN_FAMILIES,
    CONFIRMATORY_INFERENCE_CLASS,
    CORE_ABLATION_FAMILY,
    CORE_ABLATION_METHODS,
    LEGACY_ABLATION_FAMILY,
    LOG_LINEAR_EXPLORATORY_FAMILY,
    LOG_LINEAR_EXPLORATORY_METHODS,
    PRIMARY_FAMILY,
    SCALAR_PARAMETER_FAMILIES,
    SENSITIVITY_FAMILY,
    family_inference_class,
    family_semantics,
)
from .coordination.parameters import load_parameters
from .coordination.protocol import (
    EXACT_REFERENCE_MAX_TASKS,
    RuntimeProtocol,
    _canonical_json,
    iter_protocol_cells,
    load_runtime_protocol,
    method_registry_checksum,
)
from .coordination.release_contract import CellPlanLockV2, parse_cell_keys
from .data.confirmatory.log_linear_subset import verify_selection_package


SECONDARY_REFERENCES = (
    "fixed_order_greedy",
    "conflict_aware_greedy",
    "central_greedy",
)

OPTIMALITY_METHODS = (
    "pact",
    "central_greedy",
    "conflict_aware_greedy",
    "fixed_order_greedy",
)

ABLATION_VARIANTS = (
    "pact_no_prices",
    "pact_congestion_only",
    "pact_conflict_only",
    "pact_log_linear",
)
LOG_LINEAR_METHODS = LOG_LINEAR_EXPLORATORY_METHODS

ALL_ANALYSIS_METHODS = (*SECONDARY_REFERENCES, "independent_choice", "pact", "ilp", *ABLATION_VARIANTS)
ANALYSIS_SCOPES = (
    "PRIMARY",
    "ABLATION",
    "CORE_ABLATION",
    "ABLATION_CORE",
    "LOG_LINEAR",
    "LOG_LINEAR_EXPLORATORY",
    "ALL",
)
_ABLATION_SCOPE_FAMILIES = {
    "ABLATION": LEGACY_ABLATION_FAMILY,
    "CORE_ABLATION": CORE_ABLATION_FAMILY,
    "ABLATION_CORE": CORE_ABLATION_FAMILY,
    "LOG_LINEAR": LOG_LINEAR_EXPLORATORY_FAMILY,
    "LOG_LINEAR_EXPLORATORY": LOG_LINEAR_EXPLORATORY_FAMILY,
}
LockedCellKey = tuple[str, float, int, int, str]
LockedCellIdentity = tuple[str, str, str]


@dataclass(frozen=True)
class LockedAnalysisCells(Mapping[LockedCellKey, LockedCellIdentity]):
    cells: Mapping[LockedCellKey, LockedCellIdentity]
    protocol_checksums: frozenset[str]
    protocol_versions: frozenset[str]
    method_registry_checksums: frozenset[str]
    parameters_checksums: frozenset[str]
    partitions: frozenset[str]
    evidence_classes: frozenset[str]
    manifest_index_checksums: frozenset[str]
    manifest_list_checksums: frozenset[str] = frozenset()
    release_bindings: frozenset[tuple[str, str]] = frozenset()

    def __getitem__(self, key: LockedCellKey) -> LockedCellIdentity:
        return self.cells[key]

    def __iter__(self) -> Iterator[LockedCellKey]:
        return iter(self.cells)

    def __len__(self) -> int:
        return len(self.cells)
_IDENTITY_COLUMNS = (
    "runtime_protocol_version",
    "protocol_checksum",
    "parameters_checksum",
    "parameters_file_checksum",
    "method_registry_checksum",
    "seed_slot",
    "repetition_index",
)
_V5_IDENTITY_COLUMNS = (
    "cell_plan_id",
    "cell_plan_family",
    "cell_plan_checksum",
    "bundle_checksum",
    "manifest_list_checksum",
    "bundle_generation_revision",
    "execution_revision",
    "repo_tree_checksum",
    "analysis_revision",
    "execution_image",
    "package_lock_checksum",
    "package_set_checksum",
    "python_version",
)


@dataclass(frozen=True)
class Contrast:
    reference: str
    repository_count: int
    episode_count: int
    zero_reference_episodes: int
    mean_relative_difference: float | None
    ci_low: float | None
    ci_high: float | None
    bootstrap_p_two_sided: float | None
    holm_adjusted_p: float | None = None
    repository_variance: float | None = None

    def to_json(self) -> dict[str, object]:
        return asdict(self)


def read_episode_rows(paths: Iterable[str | Path]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in paths:
        with Path(path).open("r", encoding="utf-8", newline="") as stream:
            rows.extend(dict(row) for row in csv.DictReader(stream))
    if not rows:
        raise ValueError("analysis input contains no episode rows")
    required = {
        "manifest_checksum",
        "repository",
        "method",
        "gamma",
        "modeled_social_cost",
        "termination",
        "evidence_class",
    }
    missing = required - set(rows[0])
    if missing:
        raise ValueError(f"episode rows are missing required columns {sorted(missing)}")
    return rows


def read_locked_analysis_cells(paths: Iterable[str | Path]) -> LockedAnalysisCells:
    result: dict[LockedCellKey, LockedCellIdentity] = {}
    identities: dict[str, set[str]] = defaultdict(set)
    release_bindings: set[tuple[str, str]] = set()
    for path in paths:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        lock = CellPlanLockV2.from_payload(payload).payload
        provenance = lock["cell_plan"]["provenance"]
        parameters = provenance.get("parameters_checksums")
        if isinstance(parameters, Mapping):
            identities["parameters"].update(str(value) for value in parameters.values())
        else:
            identities["parameters"].add(str(provenance["parameters_checksum"]))
        identities["protocol"].add(str(lock["protocol"]["sha256"]))
        identities["protocol_version"].add(str(lock["protocol"]["version"]))
        identities["method_registry"].add(str(provenance["method_registry_checksum"]))
        identities["partition"].add(str(lock["partition"]))
        identities["evidence"].add(str(lock["evidence_class"]))
        identities["manifest_index"].add(str(lock["manifest_index"]["sha256"]))
        identities["manifest_list"].add(str(provenance["manifest_list_checksum"]))
        release_bindings.add(
            (str(lock["release"]["id"]), str(lock["release"]["namespace"]))
        )
        manifest_paths = dict(zip(lock["manifest_ids"], lock["manifest_paths"]))
        manifest_checksums = lock["manifest_checksums"]
        identity = (
            str(lock["cell_plan_id"]),
            str(lock["cell_plan_family"]),
            str(lock["cell_plan_checksum"]),
        )
        for cell in parse_cell_keys(lock["cell_plan"]["cell_keys"]):
            manifest_path = manifest_paths[cell.manifest_id]
            key = (
                str(manifest_checksums[manifest_path]),
                float(cell.gamma),
                int(cell.seed_slot),
                int(cell.repetition_index),
                str(cell.method_id),
            )
            if key in result:
                raise ValueError(f"duplicate cell across analysis locks: {key}")
            result[key] = identity
    if not result:
        raise ValueError("analysis cell-plan locks contain no cells")
    return LockedAnalysisCells(
        cells=result,
        protocol_checksums=frozenset(identities["protocol"]),
        protocol_versions=frozenset(identities["protocol_version"]),
        method_registry_checksums=frozenset(identities["method_registry"]),
        parameters_checksums=frozenset(identities["parameters"]),
        partitions=frozenset(identities["partition"]),
        evidence_classes=frozenset(identities["evidence"]),
        manifest_index_checksums=frozenset(identities["manifest_index"]),
        manifest_list_checksums=frozenset(identities["manifest_list"]),
        release_bindings=frozenset(release_bindings),
    )


def verify_log_linear_selection(
    rows: Sequence[Mapping[str, str]], selection_root: str | Path
) -> str:
    """Verify that exploratory rows cover exactly one locked manifest subset."""

    root = Path(selection_root)
    lock = verify_selection_package(root)
    expected: set[tuple[str, str]] = set()
    manifest_path = root / "selection_manifest.jsonl"
    for line_number, line in enumerate(
        manifest_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        item = json.loads(line)
        identity = (
            str(item.get("episode_id", "")),
            str(item.get("manifest_checksum", "")),
        )
        if not all(identity) or identity in expected:
            raise ValueError(
                f"selection manifest has invalid identity at line {line_number}"
            )
        expected.add(identity)
    observed = {
        (str(row.get("episode_id", "")), str(row.get("manifest_checksum", "")))
        for row in rows
    }
    if expected != observed:
        raise ValueError(
            "analysis rows do not match the locked log-linear manifest selection"
        )
    identity = str(lock.get("selection_identity_sha256", ""))
    if len(identity) != 64:
        raise ValueError("selection lock lacks selection_identity_sha256")
    lock_checksum = hashlib.sha256(
        (root / "selection_lock.json").read_bytes()
    ).hexdigest()
    if any("method" in row for row in rows):
        row_identities = {
            str(row.get("selection_identity_sha256", "")) for row in rows
        }
        row_lock_checksums = {
            str(row.get("selection_lock_checksum", "")) for row in rows
        }
        if row_identities != {identity}:
            raise ValueError(
                "analysis rows are not bound to the locked selection identity"
            )
        if row_lock_checksums != {lock_checksum}:
            raise ValueError(
                "analysis rows are not bound to the selection lock checksum"
            )
    return identity


def log_linear_selection_provenance(
    rows: Sequence[Mapping[str, str]], selection_root: str | Path
) -> dict[str, object]:
    """Return checksum-bound selection identity and frozen coverage metadata."""

    root = Path(selection_root)
    identity = verify_log_linear_selection(rows, root)
    try:
        report = json.loads(
            (root / "selection_report.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("cannot read the locked selection report") from error
    if not isinstance(report, dict):
        raise ValueError("selection report must contain an object")
    if report.get("selection_identity_sha256") != identity:
        raise ValueError("selection report identity does not match selection lock")
    coverage = report.get("coverage")
    required = {"repositories", "N", "interaction_control_class"}
    if not isinstance(coverage, dict) or set(coverage) != required:
        raise ValueError("selection report coverage is incomplete")
    if not all(isinstance(coverage[key], dict) for key in required):
        raise ValueError("selection report coverage maps are invalid")
    return {
        "selection_identity_sha256": identity,
        "selection_lock_checksum": hashlib.sha256(
            (root / "selection_lock.json").read_bytes()
        ).hexdigest(),
        "coverage": coverage,
    }


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() in {"1", "true", "yes"}


def _is_solver_exact(row: Mapping[str, object]) -> bool:
    """Return whether the solver itself proved and verified an optimal solution."""

    return (
        str(row.get("solver_status", "")).strip().lower() == "optimal"
        and _as_bool(row.get("solver_solution_verified"))
        and _as_bool(row.get("solver_optimality_proven"))
    )


def _exact_reference_reason(
    row: Mapping[str, object],
    *,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
) -> str | None:
    """Return a stable exclusion reason for one ILP reference row."""

    status = str(row.get("solver_status", "")).strip().lower()
    protocol_version = str(row.get("runtime_protocol_version", "")).strip()
    # Historical analysis rows predate the protocol identity fields.  Preserve their
    # old status-only behavior for the unbound Python smoke API; protocol-bound rows
    # always take the proof-aware path below.
    if "protocol_checksum" not in row and status == "optimal":
        return None
    if status != "optimal":
        if status in {"timed_out", "timeout", "feasible_timeout"}:
            return (
                "timeout_incumbent_not_exact"
                if _as_bool(row.get("solver_solution_verified"))
                else "timeout_without_verified_incumbent"
            )
        if status in {"unavailable", "none"}:
            return "solver_unavailable"
        if status in {"error", "failed"}:
            return "solver_error"
        return "solver_status_not_optimal"
    if protocol_version == "runtime-confirmatory-v5" or (
        "protocol_checksum" in row and not protocol_version
    ):
        try:
            task_count = int(str(row.get("task_count", "")))
        except (TypeError, ValueError):
            return "task_count_not_verified"
        if task_count > exact_reference_max_tasks:
            return "budgeted_n_gt_16_not_exact"
        if task_count < 1:
            return "task_count_not_verified"
    if not _as_bool(row.get("solver_solution_verified")):
        return "optimality_proof_not_verified"
    if not _as_bool(row.get("solver_optimality_proven")):
        return "optimality_proof_not_verified"
    if not _as_bool(row.get("solver_allocation_is_reportable")):
        return "allocation_not_reportable"
    if not _as_bool(row.get("solver_process_gone")):
        return "solver_process_not_gone"
    return None


def _is_exact_reference(
    row: Mapping[str, object],
    *,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
) -> bool:
    return row.get("method") == "ilp" and _exact_reference_reason(
        row, exact_reference_max_tasks=exact_reference_max_tasks
    ) is None


def _primary_reference(protocol: RuntimeProtocol) -> str:
    reference = protocol.analysis["primary_reference"]
    registered_methods = set(protocol.primary_methods + protocol.ablation_methods)
    if reference not in registered_methods:
        raise ValueError(
            "analysis.primary_reference is not registered in the runtime protocol: "
            f"{reference!r}"
        )
    return reference


def _normalize_analysis_scope(value: str) -> str:
    scope = str(value).strip().upper()
    if scope not in ANALYSIS_SCOPES:
        raise ValueError(
            f"analysis_scope must be one of {list(ANALYSIS_SCOPES)}, got {value!r}"
        )
    return scope


def expected_analysis_methods(
    protocol: RuntimeProtocol, analysis_scope: str = "ALL"
) -> tuple[str, ...]:
    """Return the method registry required by one explicit analysis scope."""

    scope = _normalize_analysis_scope(analysis_scope)
    if scope == "PRIMARY":
        return tuple(protocol.primary_methods)
    if scope == "ABLATION":
        return ("pact", *protocol.ablation_methods)
    if scope in {"CORE_ABLATION", "ABLATION_CORE"}:
        return CORE_ABLATION_METHODS
    if scope in {"LOG_LINEAR", "LOG_LINEAR_EXPLORATORY"}:
        return LOG_LINEAR_METHODS
    return (*protocol.primary_methods, *protocol.ablation_methods)


def _analysis_protocol_checksum(
    protocol: RuntimeProtocol, *, analysis_scope: str = "ALL"
) -> str:
    """Hash the complete analysis contract and its executable method registry."""

    payload = {
        "protocol_checksum": protocol.checksum,
        "method_registry_checksum": method_registry_checksum(protocol),
        "analysis": dict(protocol.analysis),
        "primary_gamma": protocol.primary_gamma,
        "gamma_sweep": protocol.gamma_sweep,
        "primary_methods": protocol.primary_methods,
        "ablation_methods": protocol.ablation_methods,
        "analysis_scope": _normalize_analysis_scope(analysis_scope),
    }
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def validate_analysis_inputs(
    rows: Iterable[Mapping[str, str]],
    protocol: RuntimeProtocol,
    *,
    allow_nonconfirmatory: bool = False,
    analysis_scope: str = "ALL",
    locked_cells: LockedAnalysisCells | None = None,
    cell_plan_family: str | None = None,
    selection_identity_sha256: str | None = None,
    selection_lock_checksum: str | None = None,
) -> None:
    """Validate the immutable identity and pairing contract before statistics.

    Validation is deliberately independent of the statistic functions.  A row may be
    a valid timeout observation, but it cannot be advertised as an exact ILP reference
    unless the common evaluator recorded a verified solution and proof.
    """

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")

    scope = _normalize_analysis_scope(analysis_scope)
    if scope == "LOG_LINEAR" and locked_cells is None:
        raise ValueError("LOG_LINEAR analysis requires exact cell-plan locks")
    if cell_plan_family is not None and cell_plan_family not in CELL_PLAN_FAMILIES:
        raise ValueError(f"unknown cell_plan_family: {cell_plan_family}")
    required_family = _ABLATION_SCOPE_FAMILIES.get(scope)
    if (
        required_family is not None
        and cell_plan_family is not None
        and cell_plan_family != required_family
    ):
        raise ValueError(
            f"{scope} analysis requires the {required_family} cell-plan family"
        )
    expected_methods = set(expected_analysis_methods(protocol, scope))
    if scope not in _ABLATION_SCOPE_FAMILIES:
        _primary_reference(protocol)
    expected_registry = method_registry_checksum(protocol)
    rows = list(rows)
    observed_protocol = {str(row.get("protocol_checksum", "")) for row in rows}
    observed_registries = {str(row.get("method_registry_checksum", "")) for row in rows}
    if len(observed_protocol) != 1 or next(iter(observed_protocol)) != protocol.checksum:
        raise ValueError(f"mixed or mismatched protocol checksums: {sorted(observed_protocol)}")
    if len(observed_registries) != 1 or next(iter(observed_registries)) != expected_registry:
        raise ValueError(f"mixed or mismatched method registries: {sorted(observed_registries)}")
    observed_families = {str(row.get("cell_plan_family", "")) for row in rows}
    resolved_family = cell_plan_family
    if protocol.protocol_version == "runtime-confirmatory-v5":
        if len(observed_families) != 1:
            raise ValueError(f"mixed cell-plan families: {sorted(observed_families)}")
        if cell_plan_family is not None and observed_families != {cell_plan_family}:
            raise ValueError(
                "analysis input cell-plan family does not match requested family"
            )
        if resolved_family is None:
            resolved_family = next(iter(observed_families))
        if required_family is not None and resolved_family != required_family:
            raise ValueError(
                f"{scope} analysis requires the {required_family} cell-plan family"
            )
        expected_inference_class = family_inference_class(resolved_family)
        observed_inference_classes = {
            str(row.get("inference_class", "")) for row in rows
        }
        # Missing inference_class is tolerated only for historical v5 families.
        # Both replacement families were introduced with this field in their
        # release contract, so accepting an empty value would weaken the new
        # end-to-end identity binding.
        strict_inference_scope = scope in {
            "ABLATION_CORE",
            "LOG_LINEAR_EXPLORATORY",
        }
        allowed_inference_classes = (
            ({expected_inference_class},)
            if strict_inference_scope
            else ({expected_inference_class}, {""})
        )
        if observed_inference_classes not in allowed_inference_classes:
            raise ValueError(
                "analysis rows have mixed or mismatched inference_class: "
                f"expected {expected_inference_class!r}, observed "
                f"{sorted(observed_inference_classes)}"
            )
        if resolved_family == LOG_LINEAR_EXPLORATORY_FAMILY:
            if (
                scope == "LOG_LINEAR_EXPLORATORY"
                and (not selection_identity_sha256 or not selection_lock_checksum)
            ):
                raise ValueError(
                    "log-linear analysis requires the locked selection identity "
                    "and lock checksum"
                )
            if selection_identity_sha256 and selection_lock_checksum:
                row_selection_identities = {
                    str(row.get("selection_identity_sha256", "")) for row in rows
                }
                row_selection_locks = {
                    str(row.get("selection_lock_checksum", "")) for row in rows
                }
                if row_selection_identities != {selection_identity_sha256}:
                    raise ValueError(
                        "analysis rows do not carry the requested selection identity"
                    )
                if row_selection_locks != {selection_lock_checksum}:
                    raise ValueError(
                        "analysis rows do not carry the requested selection lock checksum"
                    )
            elif locked_cells is None:
                raise ValueError(
                    "log-linear analysis requires selection provenance or exact locks"
                )
        elif any(
            str(row.get(field, ""))
            for row in rows
            for field in (
                "selection_identity_sha256",
                "selection_lock_checksum",
            )
        ):
            raise ValueError(
                "selection identity fields are only valid for log-linear analysis"
            )
    semantics = (
        family_semantics(protocol, cell_plan_family)
        if (
            cell_plan_family is not None
            and protocol.protocol_version == "runtime-confirmatory-v5"
            and not (scope == "LOG_LINEAR" and locked_cells is not None)
        )
        else None
    )

    versions = {str(row.get("runtime_protocol_version", "")) for row in rows}
    if versions != {protocol.protocol_version}:
        raise ValueError(f"mixed runtime protocol versions: {sorted(versions)}")
    evidence = {str(row.get("evidence_class", "")) for row in rows}
    if not allow_nonconfirmatory and evidence != {"confirmatory"}:
        raise ValueError(
            f"refusing inferential analysis for non-confirmatory evidence {sorted(evidence)}"
        )

    if locked_cells is not None:
        expected_parameters = frozenset(
            load_parameters(gamma=key[1]).checksum for key in locked_cells
        )
        lock_expectations = (
            ("protocol checksums", locked_cells.protocol_checksums, {protocol.checksum}),
            (
                "protocol versions",
                locked_cells.protocol_versions,
                {protocol.protocol_version},
            ),
            (
                "method registries",
                locked_cells.method_registry_checksums,
                {expected_registry},
            ),
            ("parameter checksums", locked_cells.parameters_checksums, expected_parameters),
            ("partitions", locked_cells.partitions, {"confirmatory"}),
            ("evidence classes", locked_cells.evidence_classes, {"confirmatory"}),
        )
        for label, observed, expected in lock_expectations:
            if observed != expected:
                raise ValueError(
                    f"cell-plan lock {label} mismatch: "
                    f"expected={sorted(expected)}, got={sorted(observed)}"
                )
        if len(locked_cells.manifest_index_checksums) != 1:
            raise ValueError(
                "cell-plan locks mix manifest indexes: "
                f"{sorted(locked_cells.manifest_index_checksums)}"
            )
        if not locked_cells.release_bindings:
            raise ValueError("cell-plan locks are missing release identity")
        release_cohorts: set[tuple[str, str]] = set()
        for release_id, namespace in locked_cells.release_bindings:
            namespace_parent, separator, shard = namespace.rpartition("/")
            if not separator or not shard.startswith("shard-"):
                raise ValueError("cell-plan lock release namespace is not shard-bound")
            suffix = f"-{shard}"
            if not release_id.endswith(suffix):
                raise ValueError("cell-plan lock release id/namespace mismatch")
            release_cohorts.add((release_id[: -len(suffix)], namespace_parent))
        if len(release_cohorts) != 1:
            raise ValueError(
                f"cell-plan locks mix release cohorts: {sorted(release_cohorts)}"
            )
    expected_family = _ABLATION_SCOPE_FAMILIES.get(scope)

    cells: dict[tuple[str, float, int, int], set[str]] = defaultdict(set)
    repositories: dict[str, str] = {}
    observed_gammas: set[float] = set()
    parameters_by_gamma: dict[float, set[str]] = defaultdict(set)
    parameter_files: set[str] = set()
    # v3/v4 protocol artifacts predate the explicit policy field.  Keep their
    # historical 16-task cutoff while allowing v5 to bind the value from its
    # frozen analysis settings.
    exact_reference_max_tasks = int(
        protocol.analysis.get("exact_reference_max_tasks", EXACT_REFERENCE_MAX_TASKS)
    )
    v5_identity_by_cell: dict[tuple[str, float, int, int], tuple[object, ...]] = {}
    solver_identity_by_method: dict[str, str] = {}
    observed_protocol: set[str] = set()
    observed_registries: set[str] = set()
    observed_manifest_lists: set[str] = set()
    versions: set[str] = set()
    evidence: set[str] = set()
    observed_families: set[str] = set()
    row_count = 0
    for row in rows:
        row_count += 1
        observed_protocol.add(str(row.get("protocol_checksum", "")))
        observed_registries.add(str(row.get("method_registry_checksum", "")))
        observed_manifest_lists.add(str(row.get("manifest_list_checksum", "")))
        versions.add(str(row.get("runtime_protocol_version", "")))
        evidence.add(str(row.get("evidence_class", "")))
        observed_families.add(str(row.get("cell_plan_family", "")))
        missing = [key for key in _IDENTITY_COLUMNS if key not in row or row[key] == ""]
        if missing:
            raise ValueError(f"analysis rows are missing protocol identity fields {missing}")
        if protocol.protocol_version == "runtime-confirmatory-v5":
            missing_v5 = [
                key
                for key in _V5_IDENTITY_COLUMNS
                if key not in row or row[key] == ""
            ]
            if missing_v5:
                raise ValueError(
                    f"analysis rows are missing v5 identity fields {missing_v5}"
                )
        method = str(row.get("method", ""))
        if method not in expected_methods:
            registered = set(protocol.primary_methods + protocol.ablation_methods)
            if method not in registered:
                raise ValueError(f"method is not registered in protocol: {method}")
            raise ValueError(
                f"method {method!r} is outside analysis scope {scope}; "
                f"expected {sorted(expected_methods)}"
            )
        if protocol.protocol_version == "runtime-confirmatory-v5":
            solver_identity = str(row.get("solver_identity_checksum", ""))
            if not solver_identity:
                raise ValueError(
                    "analysis rows are missing v5 method identity field "
                    "solver_identity_checksum"
                )
            previous_solver_identity = solver_identity_by_method.setdefault(
                method, solver_identity
            )
            if previous_solver_identity != solver_identity:
                raise ValueError(
                    "v5 rows have mixed solver identity for method "
                    f"{method!r}"
                )
        try:
            gamma = float(row["gamma"])
            seed_slot = int(row["seed_slot"])
            repetition_index = int(row["repetition_index"])
        except (TypeError, ValueError) as error:
            raise ValueError("analysis row has invalid gamma/seed_slot/repetition_index") from error
        protocol.validate_gamma(gamma)
        observed_gammas.add(gamma)
        if seed_slot not in protocol.seed_slots:
            raise ValueError(f"seed_slot is not registered: {seed_slot}")
        if not 0 <= repetition_index < protocol.repetitions:
            raise ValueError(f"repetition_index is not registered: {repetition_index}")
        if semantics is not None and (
            gamma not in semantics.gamma_values
            or seed_slot not in semantics.seed_slots
            or repetition_index not in semantics.repetitions
        ):
            raise ValueError(
                "analysis row is outside the requested cell-plan family semantics"
            )
        manifest = str(row.get("manifest_checksum", ""))
        if not manifest:
            raise ValueError("analysis rows require manifest_checksum")
        cell = (manifest, gamma, seed_slot, repetition_index)
        if locked_cells is not None:
            locked_identity = locked_cells.get((*cell, method))
            if locked_identity is None:
                raise ValueError(
                    f"analysis row is outside supplied cell-plan locks: {cell} / {method}"
                )
            observed_identity = tuple(
                str(row.get(key, ""))
                for key in (
                    "cell_plan_id",
                    "cell_plan_family",
                    "cell_plan_checksum",
                )
            )
            if observed_identity != locked_identity:
                raise ValueError(
                    "analysis row does not match supplied cell-plan lock identity: "
                    f"{cell} / {method}"
                )
        if protocol.protocol_version == "runtime-confirmatory-v5":
            identity = tuple(row[key] for key in _V5_IDENTITY_COLUMNS)
            previous_identity = v5_identity_by_cell.setdefault(cell, identity)
            if previous_identity != identity:
                differing = [
                    key
                    for key, previous, current in zip(
                        _V5_IDENTITY_COLUMNS, previous_identity, identity
                    )
                    if previous != current
                ]
                raise ValueError(
                    "v5 rows have mixed locked provenance identity in cell "
                    f"{cell}: {differing}"
                )
        if method in cells[cell]:
            raise ValueError(f"duplicate method row in analysis cell: {cell} / {method}")
        cells[cell].add(method)
        repository = str(row.get("repository", ""))
        if manifest in repositories and repositories[manifest] != repository:
            raise ValueError(f"paired rows disagree on repository for {manifest}")
        repositories[manifest] = repository

        if method == "ilp":
            if _as_bool(row.get("solver_is_exact")) and not _is_solver_exact(row):
                raise ValueError(
                    "solver exactness claim is invalid for non-optimal/unverified ILP row"
                )
            exact_reference_claim = any(
                _as_bool(row.get(key))
                for key in ("exact_reference_eligible", "exact_reference_claim")
            )
            if exact_reference_claim and not _is_exact_reference(
                row, exact_reference_max_tasks=exact_reference_max_tasks
            ):
                raise ValueError(
                    "exact-reference claim is invalid for non-optimal/unverified ILP row"
                )

        parameters_by_gamma[gamma].add(str(row.get("parameters_checksum", "")))
        parameter_files.add(str(row.get("parameters_file_checksum", "")))

    if row_count == 0:
        raise ValueError("analysis input contains no episode rows")
    if observed_protocol != {protocol.checksum}:
        raise ValueError(
            f"mixed or mismatched protocol checksums: {sorted(observed_protocol)}"
        )
    if observed_registries != {expected_registry}:
        raise ValueError(
            f"mixed or mismatched method registries: {sorted(observed_registries)}"
        )
    if versions != {protocol.protocol_version}:
        raise ValueError(f"mixed runtime protocol versions: {sorted(versions)}")
    if not allow_nonconfirmatory and evidence != {"confirmatory"}:
        raise ValueError(
            f"refusing inferential analysis for non-confirmatory evidence {sorted(evidence)}"
        )
    if (
        locked_cells is not None
        and locked_cells.manifest_list_checksums
        and observed_manifest_lists != locked_cells.manifest_list_checksums
    ):
        raise ValueError(
            "analysis rows do not match cell-plan lock manifest list: "
            f"rows={sorted(observed_manifest_lists)}, "
            f"locks={sorted(locked_cells.manifest_list_checksums)}"
        )
    if (
        protocol.protocol_version == "runtime-confirmatory-v5"
        and expected_family
        and observed_families != {expected_family}
    ):
        raise ValueError(
            "analysis input cell-plan family does not match analysis scope: "
            f"expected {expected_family!r}, got {sorted(observed_families)}"
        )

    for gamma, checksums in parameters_by_gamma.items():
        expected_parameters = load_parameters(gamma=gamma)
        if checksums != {expected_parameters.checksum}:
            raise ValueError(
                f"mixed or mismatched parameters checksums for gamma={gamma}: "
                f"{sorted(checksums)}"
            )
        if parameter_files != {expected_parameters.file_checksum}:
            raise ValueError(
                "mixed or mismatched parameters file checksums: "
                f"{sorted(parameter_files)}"
            )

    expected_by_cell: dict[tuple[str, float, int, int], set[str]] = defaultdict(set)
    if locked_cells is not None:
        locked_methods = {key[-1] for key in locked_cells}
        if locked_methods != expected_methods:
            raise ValueError(
                "cell-plan locks do not match analysis scope methods: "
                f"expected={sorted(expected_methods)}, got={sorted(locked_methods)}"
            )
        for manifest, gamma, seed_slot, repetition_index, method in locked_cells:
            expected_by_cell[(manifest, gamma, seed_slot, repetition_index)].add(
                method
            )
    else:
        for manifest in repositories:
            for protocol_cell in iter_protocol_cells(protocol, manifest):
                if semantics is not None and not semantics.includes(protocol_cell):
                    continue
                if protocol_cell.gamma not in observed_gammas:
                    continue
                if protocol_cell.method_id not in expected_methods:
                    continue
                expected_by_cell[
                    (
                        manifest,
                        protocol_cell.gamma,
                        protocol_cell.seed_slot,
                        protocol_cell.repetition_index,
                    )
                ].add(protocol_cell.method_id)

    unexpected_cells = sorted(set(cells) - set(expected_by_cell))
    if unexpected_cells:
        raise ValueError(
            "analysis contains runtime cells outside the protocol plan: "
            f"sample={unexpected_cells[:5]}"
        )

    for cell, methods in cells.items():
        expected_for_cell = expected_by_cell[cell]
        missing = sorted(expected_for_cell - methods)
        extra = sorted(methods - expected_for_cell)
        if missing or extra:
            raise ValueError(
                f"paired method cells incomplete for {cell}: missing={missing}, extra={extra}"
            )

    missing_cells = sorted(set(expected_by_cell) - set(cells))
    if missing_cells:
        sample = missing_cells[:5]
        raise ValueError(
            "analysis runtime cell coverage incomplete: "
            f"missing {len(missing_cells)} cells; sample={sample}"
        )


def _percentile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _repository_effects(
    rows: Sequence[Mapping[str, str]],
    reference: str,
    *,
    target: str = "pact",
    require_reference_optimal: bool = False,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
    allow_target_budget_exhausted: bool = False,
    episode_level_reference: bool = False,
) -> tuple[dict[str, float], int, int]:
    observed_versions = {
        str(row.get("runtime_protocol_version", "")).strip()
        for row in rows
        if row.get("runtime_protocol_version")
    }
    collapse_manifests = not observed_versions or observed_versions == {
        "runtime-confirmatory-v5"
    }
    by_episode: dict[object, dict[str, Mapping[str, str]]] = defaultdict(dict)
    episode_references: dict[str, Mapping[str, str]] = {}
    for row in rows:
        method = row["method"]
        manifest = row["manifest_checksum"]
        if episode_level_reference and method == reference:
            if manifest in episode_references:
                raise ValueError(
                    f"duplicate episode-level {reference} row for manifest {manifest}"
                )
            episode_references[manifest] = row
            continue
        # Protocol-bound traces can contain every gamma/seed/repetition cell for one
        # manifest.  Keep those paired cells distinct; legacy rows retain the old key.
        if all(key in row for key in ("gamma", "seed_slot", "repetition_index")):
            key = (
                row["manifest_checksum"],
                row["gamma"],
                row["seed_slot"],
                row["repetition_index"],
            )
        else:
            key = row["manifest_checksum"]
        if method in by_episode[key]:
            raise ValueError(f"duplicate {method} row for manifest {key}")
        by_episode[key][method] = row

    effects: dict[str, list[float]] = defaultdict(list)
    manifest_effects: dict[str, list[float]] = defaultdict(list)
    manifest_repositories: dict[str, str] = {}
    zero_reference = 0
    episode_count = 0
    for key, methods in by_episode.items():
        if target not in methods:
            continue
        if episode_level_reference:
            manifest = key[0] if isinstance(key, tuple) else str(key)
            baseline = episode_references.get(manifest)
            if baseline is None:
                continue
        else:
            baseline = methods.get(reference)
            if baseline is None:
                continue
        treatment = methods[target]
        valid_target_terminations = {"completed", "converged"}
        if allow_target_budget_exhausted:
            valid_target_terminations.add("budget_exhausted")
        if treatment["termination"] not in valid_target_terminations:
            continue
        if baseline["termination"] not in {"completed", "converged"}:
            continue
        if require_reference_optimal and not _is_exact_reference(
            baseline, exact_reference_max_tasks=exact_reference_max_tasks
        ):
            continue
        baseline_cost = float(baseline["modeled_social_cost"])
        if baseline_cost == 0:
            zero_reference += 1
            continue
        if treatment["repository"] != baseline["repository"]:
            raise ValueError("paired rows disagree on repository")
        repository = treatment["repository"]
        effect = (float(treatment["modeled_social_cost"]) - baseline_cost) / baseline_cost
        if collapse_manifests:
            manifest = key[0] if isinstance(key, tuple) else str(key)
            previous_repository = manifest_repositories.setdefault(manifest, repository)
            if previous_repository != repository:
                raise ValueError(
                    f"runtime cells disagree on repository for manifest {manifest}"
                )
            manifest_effects[manifest].append(effect)
        else:
            effects[repository].append(effect)
        episode_count += 1
    if not collapse_manifests:
        return ({repo: fmean(values) for repo, values in effects.items()}, episode_count, zero_reference)
    repository_effects: dict[str, list[float]] = defaultdict(list)
    for manifest, values in manifest_effects.items():
        repository_effects[manifest_repositories[manifest]].append(fmean(values))
    return (
        {
            repository: fmean(values)
            for repository, values in repository_effects.items()
        },
        episode_count,
        zero_reference,
    )


def contrast(
    rows: Sequence[Mapping[str, str]],
    reference: str,
    *,
    bootstrap_samples: int,
    seed: int,
    target: str = "pact",
    require_reference_optimal: bool = False,
    exact_reference_max_tasks: int = EXACT_REFERENCE_MAX_TASKS,
    allow_target_budget_exhausted: bool = False,
    episode_level_reference: bool = False,
    confidence_level: float = 0.95,
) -> Contrast:
    by_repository, episode_count, zero_reference = _repository_effects(
        rows,
        reference,
        target=target,
        require_reference_optimal=require_reference_optimal,
        exact_reference_max_tasks=exact_reference_max_tasks,
        allow_target_budget_exhausted=allow_target_budget_exhausted,
        episode_level_reference=episode_level_reference,
    )
    values = list(by_repository.values())
    if not values:
        return Contrast(reference, 0, episode_count, zero_reference, None, None, None, None)
    rng = random.Random(seed)
    draws = [fmean(rng.choice(values) for _ in values) for _ in range(bootstrap_samples)]
    estimate = fmean(values)
    centered = [value - estimate for value in values]
    null_draws = [
        fmean(rng.choice(centered) for _ in centered)
        for _ in range(bootstrap_samples)
    ]
    p_value = (
        (1 + sum(abs(value) >= abs(estimate) for value in null_draws))
        / (bootstrap_samples + 1)
        if len(values) >= 2
        else None
    )
    return Contrast(
        reference=reference,
        repository_count=len(values),
        episode_count=episode_count,
        zero_reference_episodes=zero_reference,
        mean_relative_difference=estimate,
        ci_low=_percentile(draws, (1.0 - confidence_level) / 2.0),
        ci_high=_percentile(draws, 1.0 - (1.0 - confidence_level) / 2.0),
        bootstrap_p_two_sided=p_value,
        repository_variance=(
            sum((value - estimate) ** 2 for value in values) / (len(values) - 1)
            if len(values) >= 2
            else None
        ),
    )


def _holm(contrasts: Sequence[Contrast]) -> list[Contrast]:
    ordered = sorted(
        (
            (index, item)
            for index, item in enumerate(contrasts)
            if item.bootstrap_p_two_sided is not None
        ),
        key=lambda indexed: float(indexed[1].bootstrap_p_two_sided),
    )
    adjusted: dict[int, float] = {}
    running = 0.0
    for rank, (index, item) in enumerate(ordered):
        candidate = min(
            1.0,
            (len(ordered) - rank) * float(item.bootstrap_p_two_sided),
        )
        running = max(running, candidate)
        adjusted[index] = running
    return [
        replace(item, holm_adjusted_p=adjusted.get(index))
        for index, item in enumerate(contrasts)
    ]


def analyze(
    rows: Sequence[Mapping[str, str]],
    *,
    protocol: RuntimeProtocol | None = None,
    gamma: float | None = None,
    bootstrap_samples: int | None = None,
    seed: int | None = None,
    allow_nonconfirmatory: bool = False,
    cell_plan_family: str | None = None,
    analysis_scope: str = "ALL",
    locked_cells: LockedAnalysisCells | None = None,
    selection_identity_sha256: str | None = None,
    selection_lock_checksum: str | None = None,
    selection_coverage: Mapping[str, object] | None = None,
) -> dict[str, object]:
    protocol_bound = protocol is not None
    protocol = protocol or load_runtime_protocol()
    settings = protocol.analysis
    exact_reference_max_tasks = int(
        settings.get("exact_reference_max_tasks", EXACT_REFERENCE_MAX_TASKS)
    )
    analysis_scope = _normalize_analysis_scope(analysis_scope)
    expected_family = _ABLATION_SCOPE_FAMILIES.get(analysis_scope)
    if cell_plan_family is None:
        cell_plan_family = expected_family or PRIMARY_FAMILY
    if expected_family is not None and cell_plan_family != expected_family:
        raise ValueError(
            "analysis input cell-plan family does not match analysis scope: "
            f"expected {expected_family!r}, got {cell_plan_family!r}"
        )
    if cell_plan_family not in CELL_PLAN_FAMILIES:
        raise ValueError("unknown cell_plan_family")
    required_family = _ABLATION_SCOPE_FAMILIES.get(analysis_scope)
    if required_family is not None and cell_plan_family != required_family:
        raise ValueError(
            f"{analysis_scope} analysis requires the {required_family} cell-plan family"
        )
    if cell_plan_family == SENSITIVITY_FAMILY and gamma is None:
        raise ValueError("sensitivity analysis requires an explicit gamma")
    if analysis_scope == "LOG_LINEAR_EXPLORATORY" and not selection_identity_sha256:
        raise ValueError(
            "LOG_LINEAR_EXPLORATORY analysis requires a verified selection identity"
        )
    if analysis_scope == "LOG_LINEAR_EXPLORATORY" and not selection_lock_checksum:
        raise ValueError(
            "LOG_LINEAR_EXPLORATORY analysis requires a verified selection lock"
        )
    if analysis_scope == "LOG_LINEAR_EXPLORATORY" and not selection_coverage:
        raise ValueError(
            "LOG_LINEAR_EXPLORATORY analysis requires locked selection coverage"
        )
    if analysis_scope != "LOG_LINEAR_EXPLORATORY" and (
        selection_identity_sha256 or selection_lock_checksum
    ):
        raise ValueError(
            "selection identity is only valid for LOG_LINEAR_EXPLORATORY analysis"
        )
    if analysis_scope != "LOG_LINEAR_EXPLORATORY" and selection_coverage:
        raise ValueError(
            "selection coverage is only valid for LOG_LINEAR_EXPLORATORY analysis"
        )
    selected_gamma = protocol.primary_gamma if gamma is None else float(gamma)
    protocol.validate_gamma(selected_gamma)
    if protocol.protocol_version == "runtime-confirmatory-v5":
        observed_gammas = {float(row["gamma"]) for row in rows}
        observed_families = {
            str(row.get("cell_plan_family", "")) for row in rows
        }
        if observed_families != {cell_plan_family}:
            raise ValueError(
                "analysis input cell-plan family does not match the requested "
                "analysis family"
            )
        if cell_plan_family in SCALAR_PARAMETER_FAMILIES:
            if selected_gamma != protocol.primary_gamma:
                raise ValueError(
                    f"{cell_plan_family} analysis must use the primary gamma"
                )
            if observed_gammas != {protocol.primary_gamma}:
                raise ValueError(
                    f"{cell_plan_family} input must contain only the primary-gamma "
                    "cell plan"
                )
        else:
            sensitivity_gammas = {
                float(value) for value in settings["sensitivity_gammas"]
            }
            if selected_gamma not in sensitivity_gammas:
                raise ValueError(
                    "sensitivity analysis gamma is not preregistered"
                )
            if observed_gammas != sensitivity_gammas:
                raise ValueError(
                    "sensitivity analysis input must contain exactly the "
                    "preregistered sensitivity cell plan"
                )
    protocol_bootstrap_samples = int(settings["bootstrap_samples"])
    protocol_seed = int(settings["bootstrap_seed"])
    confidence_level = float(settings["confidence_level"])
    if protocol_bound and bootstrap_samples is not None and int(bootstrap_samples) != protocol_bootstrap_samples:
        raise ValueError("bootstrap_samples is controlled by RuntimeProtocol")
    if protocol_bound and seed is not None and int(seed) != protocol_seed:
        raise ValueError("bootstrap seed is controlled by RuntimeProtocol")
    bootstrap_samples = protocol_bootstrap_samples if protocol_bound or bootstrap_samples is None else int(bootstrap_samples)
    seed = protocol_seed if protocol_bound or seed is None else int(seed)
    if bootstrap_samples < 100:
        raise ValueError("protocol bootstrap_samples must be at least 100")

    identity_bound = all(
        all(key in row for key in _IDENTITY_COLUMNS) for row in rows
    )
    any_identity = any(
        any(key in row for key in _IDENTITY_COLUMNS) for row in rows
    )
    if any_identity and not identity_bound:
        raise ValueError("analysis rows have a partial protocol identity")
    if protocol_bound or identity_bound:
        validate_analysis_inputs(
            rows,
            protocol,
            allow_nonconfirmatory=allow_nonconfirmatory,
            analysis_scope=analysis_scope,
            locked_cells=locked_cells,
            cell_plan_family=cell_plan_family,
            selection_identity_sha256=selection_identity_sha256,
            selection_lock_checksum=selection_lock_checksum,
        )

    selected = [row for row in rows if float(row["gamma"]) == selected_gamma]
    if not selected:
        raise ValueError(f"no rows exist for gamma={selected_gamma}")
    evidence = sorted({row["evidence_class"] for row in selected})
    if evidence != ["confirmatory"] and not allow_nonconfirmatory:
        raise ValueError(
            f"refusing inferential analysis for evidence classes {evidence}; "
            "non-confirmatory input is permitted only for pipeline smoke tests"
        )

    if analysis_scope in {
        "ABLATION",
        "CORE_ABLATION",
        "ABLATION_CORE",
        "LOG_LINEAR",
        "LOG_LINEAR_EXPLORATORY",
    }:
        primary_reference = "pact"
    else:
        primary_reference = _primary_reference(protocol)
    primary = None
    secondary: list[Contrast] = []
    optimality_gaps: list[dict[str, object]] = []
    ablations: list[dict[str, object]] = []
    if analysis_scope in {"PRIMARY", "ALL"}:
        primary = contrast(
            selected,
            primary_reference,
            bootstrap_samples=bootstrap_samples,
            seed=seed,
            confidence_level=confidence_level,
        )
        secondary = _holm(
            [
                contrast(
                    selected,
                    reference,
                    bootstrap_samples=bootstrap_samples,
                    seed=seed + index + 1,
                    confidence_level=confidence_level,
                )
                for index, reference in enumerate(SECONDARY_REFERENCES)
            ]
        )
        optimality_gaps = [
            {
                "method": method,
                **contrast(
                    selected,
                    "ilp",
                    target=method,
                    require_reference_optimal=True,
                    exact_reference_max_tasks=exact_reference_max_tasks,
                    episode_level_reference=(
                        protocol.ilp.get("cell_policy") == "one_per_episode"
                    ),
                    bootstrap_samples=bootstrap_samples,
                    seed=seed + 100 + index,
                    confidence_level=confidence_level,
                ).to_json(),
            }
            for index, method in enumerate(OPTIMALITY_METHODS)
        ]
    if analysis_scope in {
        "ABLATION",
        "CORE_ABLATION",
        "ABLATION_CORE",
        "LOG_LINEAR",
        "LOG_LINEAR_EXPLORATORY",
        "ALL",
    }:
        variants = (
            ABLATION_VARIANTS
            if analysis_scope == "ALL"
            else tuple(
                method
                for method in expected_analysis_methods(protocol, analysis_scope)
                if method != "pact"
            )
        )
        ablation_contrasts = [
            contrast(
                selected,
                "pact",
                target=method,
                allow_target_budget_exhausted=method == "pact_log_linear",
                bootstrap_samples=bootstrap_samples,
                seed=seed + 200 + index,
                confidence_level=confidence_level,
            )
            for index, method in enumerate(variants)
        ]
        if analysis_scope in {"CORE_ABLATION", "ABLATION_CORE"}:
            ablation_contrasts = _holm(ablation_contrasts)
        ablations = [
            {"method": method, **item.to_json()}
            for method, item in zip(variants, ablation_contrasts)
        ]
    statuses = Counter(
        (row["method"], row["termination"], row.get("solver_status", ""))
        for row in selected
    )
    inference_class = family_inference_class(cell_plan_family)
    confirmatory_ready = (
        evidence == ["confirmatory"]
        and inference_class == CONFIRMATORY_INFERENCE_CLASS
        and primary is not None
        and primary.repository_count >= 20
    )
    exact_exclusions = Counter()
    for row in selected:
        if row.get("method") == "ilp":
            reason = _exact_reference_reason(
                row, exact_reference_max_tasks=exact_reference_max_tasks
            )
            if reason is not None:
                exact_exclusions[reason] += 1
    analysis_checksum = _analysis_protocol_checksum(
        protocol, analysis_scope=analysis_scope
    )
    method_registry = method_registry_checksum(protocol)
    expected_methods = list(expected_analysis_methods(protocol, analysis_scope))
    observed_methods = sorted({str(row.get("method", "")) for row in selected})
    manifest_checksums = sorted(
        {str(row["manifest_checksum"]) for row in selected if row.get("manifest_checksum")}
    )
    parameters_checksums = sorted(
        {
            str(row["parameters_checksum"])
            for row in selected
            if row.get("parameters_checksum")
        }
    )
    parameters_file_checksums = sorted(
        {
            str(row["parameters_file_checksum"])
            for row in selected
            if row.get("parameters_file_checksum")
        }
    )
    reportable = (
        evidence == ["confirmatory"]
        and (
            inference_class == CONFIRMATORY_INFERENCE_CLASS
            or analysis_scope == "LOG_LINEAR"
        )
    )
    report: dict[str, object] = {
        "schema_version": "1.0.0",
        "evidence_classes": evidence,
        "reportable": reportable,
        "analysis_protocol_checksum": analysis_checksum,
        "analysis_scope": analysis_scope,
        "analysis_classification": (
            "exploratory"
            if analysis_scope == "LOG_LINEAR_EXPLORATORY"
            else "confirmatory"
        ),
        "gamma": selected_gamma,
        "cell_plan_family": cell_plan_family,
        "selection_coverage": (
            dict(selection_coverage) if selection_coverage is not None else None
        ),
        "bootstrap": {
            "unit": settings["unit"],
            "samples": bootstrap_samples,
            "seed": seed,
            "interval": confidence_level,
        },
        "provenance": {
            "protocol_version": protocol.protocol_version,
            "protocol_checksum": protocol.checksum,
            "analysis_protocol_checksum": analysis_checksum,
            "method_registry_checksum": method_registry,
            "parameters_checksums": parameters_checksums,
            "parameters_file_checksums": parameters_file_checksums,
            "primary_reference": primary_reference,
            "analysis_scope": analysis_scope,
            "expected_methods": expected_methods,
            "observed_methods": observed_methods,
            "manifest_checksums": manifest_checksums,
            "unit": settings["unit"],
            "identity_bound": identity_bound,
            "locked_cell_count": 0 if locked_cells is None else len(locked_cells),
            "selection_identity_sha256": selection_identity_sha256,
        },
        "primary": {
            **({} if primary is None else primary.to_json()),
            "smallest_effect_of_interest": -0.10,
            "decision_status": (
                "not_applicable_analysis_scope"
                if analysis_scope in _ABLATION_SCOPE_FAMILIES
                else
                "evaluated"
                if confirmatory_ready
                else "not_evaluated_nonconfirmatory"
                if evidence != ["confirmatory"]
                else "not_evaluated_insufficient_repositories"
            ),
            "claim_supported": (
                primary is not None
                and primary.ci_high is not None
                and primary.ci_high < -0.10
                if confirmatory_ready
                else None
            ),
        },
        "secondary": [item.to_json() for item in secondary],
        "optimality_gaps": optimality_gaps,
        "ablations": ablations,
        "exclusions": {
            "exact_reference": dict(sorted(exact_exclusions.items())),
            "nonconfirmatory_smoke": 0 if evidence == ["confirmatory"] else len(selected),
        },
        "status_counts": [
            {
                "method": method,
                "termination": termination,
                "solver_status": solver_status,
                "count": count,
            }
            for (method, termination, solver_status), count in sorted(statuses.items())
        ],
    }
    if analysis_scope in {"ABLATION_CORE", "LOG_LINEAR_EXPLORATORY"}:
        report["inference_class"] = inference_class
        report["estimand"] = {
            "name": "repository_mean_paired_relative_cost_difference",
            "formula": "(variant_cost - pact_cost) / pact_cost",
            "direction": {
                "positive": "variant has higher modeled social cost; favors pact",
                "negative": "variant has lower modeled social cost; favors variant",
            },
            "aggregation": (
                "paired cell effects are averaged within manifest, then within "
                "repository; uncertainty bootstraps repositories"
            ),
            "missingness": (
                "complete valid paired cells only; no imputation or synthetic "
                "costs; protocol-authorized pact_log_linear budget exhaustion is "
                "retained as an observed result"
            ),
        }
    if analysis_scope == "LOG_LINEAR_EXPLORATORY":
        provenance = report["provenance"]
        assert isinstance(provenance, dict)
        provenance["selection_lock_checksum"] = selection_lock_checksum
    return report


def adjusted_robustness_model(
    rows: Sequence[Mapping[str, str]], *, gamma: float = 1.0
) -> dict[str, object]:
    """Fit PLAN 6.5's repository-random-intercept robustness model.

    This is deliberately separate from :func:`analyze`: the registered primary
    estimand has no optional dependency, while this adjusted secondary model requires
    the ``analysis`` extra.
    """

    try:
        import pandas as pd
        import statsmodels.formula.api as smf
    except ImportError as error:  # pragma: no cover - environment dependent
        raise RuntimeError(
            'the adjusted model requires `python -m pip install -e ".[analysis]"`'
        ) from error

    eligible = [
        row
        for row in rows
        if float(row["gamma"]) == gamma
        and row["termination"] in {"completed", "converged"}
        and row["method"]
        in {
            "independent_choice",
            "fixed_order_greedy",
            "conflict_aware_greedy",
            "central_greedy",
            "pact",
        }
    ]
    if len({row["repository"] for row in eligible}) < 2:
        raise ValueError("adjusted model requires at least two repositories")
    frame = pd.DataFrame(eligible)
    for column in (
        "modeled_social_cost",
        "task_count",
        "interaction_density",
        "validation_capacity",
    ):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
    frame["log2_task_count"] = frame["task_count"].map(math.log2)
    treatment = "C(method, Treatment(reference='independent_choice'))"
    formula = (
        "modeled_social_cost ~ "
        f"{treatment} + log2_task_count + interaction_density + "
        f"validation_capacity + {treatment}:interaction_density + "
        f"{treatment}:validation_capacity"
    )
    fitted = smf.mixedlm(
        formula,
        frame,
        groups=frame["repository"],
    ).fit(reml=False, method="lbfgs")
    intervals = fitted.conf_int()
    return {
        "status": "fit",
        "formula": formula,
        "rows": int(len(frame)),
        "repositories": int(frame["repository"].nunique()),
        "converged": bool(fitted.converged),
        "parameters": {
            name: {
                "estimate": float(value),
                "ci_low": float(intervals.loc[name, 0]),
                "ci_high": float(intervals.loc[name, 1]),
            }
            for name, value in fitted.params.items()
        },
    }


def write_summary(summary: Mapping[str, object], path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return destination
