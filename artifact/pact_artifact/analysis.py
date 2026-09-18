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
from typing import Iterable, Mapping, Sequence

from .coordination.parameters import load_parameters
from .coordination.protocol import (
    RuntimeProtocol,
    load_runtime_protocol,
    method_registry_checksum,
)
from .analysis_grid import (
    FrozenRunlist,
    load_frozen_runlist_report,
    validate_complete_grid,
)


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

ALL_ANALYSIS_METHODS = (*SECONDARY_REFERENCES, "independent_choice", "pact", "ilp", *ABLATION_VARIANTS)
_IDENTITY_COLUMNS = (
    "runtime_protocol_version",
    "protocol_checksum",
    "parameters_checksum",
    "parameters_file_checksum",
    "method_registry_checksum",
    "seed_slot",
    "repetition_index",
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


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() in {"1", "true", "yes"}


def _exact_reference_reason(row: Mapping[str, object]) -> str | None:
    """Return a stable exclusion reason for one ILP reference row."""

    status = str(row.get("solver_status", "")).strip().lower()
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
    if not _as_bool(row.get("solver_solution_verified")):
        return "optimality_proof_not_verified"
    if not _as_bool(row.get("solver_optimality_proven")):
        return "optimality_proof_not_verified"
    if not _as_bool(row.get("solver_allocation_is_reportable")):
        return "allocation_not_reportable"
    if row.get("solver_process_gone") is False or str(
        row.get("solver_process_gone", "")
    ).strip().lower() == "false":
        return "solver_process_not_gone"
    return None


def _is_exact_reference(row: Mapping[str, object]) -> bool:
    return row.get("method") == "ilp" and _exact_reference_reason(row) is None


def _primary_reference(protocol: RuntimeProtocol) -> str:
    reference = protocol.analysis["primary_reference"]
    registered_methods = set(protocol.primary_methods + protocol.ablation_methods)
    if reference not in registered_methods:
        raise ValueError(
            "analysis.primary_reference is not registered in the runtime protocol: "
            f"{reference!r}"
        )
    return reference


def _analysis_protocol_checksum(protocol: RuntimeProtocol) -> str:
    """Hash the complete analysis contract and its executable method registry."""

    payload = {
        "protocol_checksum": protocol.checksum,
        "method_registry_checksum": method_registry_checksum(protocol),
        "analysis": dict(protocol.analysis),
        "primary_gamma": protocol.primary_gamma,
        "gamma_sweep": protocol.gamma_sweep,
        "primary_methods": protocol.primary_methods,
        "ablation_methods": protocol.ablation_methods,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def validate_analysis_inputs(
    rows: Sequence[Mapping[str, str]],
    protocol: RuntimeProtocol,
    *,
    allow_nonconfirmatory: bool = False,
) -> None:
    """Validate the immutable identity and pairing contract before statistics.

    Validation is deliberately independent of the statistic functions.  A row may be
    a valid timeout observation, but it cannot be advertised as an exact ILP reference
    unless the common evaluator recorded a verified solution and proof.
    """

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    if not rows:
        raise ValueError("analysis input contains no episode rows")

    expected_methods = set(protocol.primary_methods + protocol.ablation_methods)
    _primary_reference(protocol)
    expected_registry = method_registry_checksum(protocol)
    observed_protocol = {str(row.get("protocol_checksum", "")) for row in rows}
    observed_parameters = {str(row.get("parameters_checksum", "")) for row in rows}
    observed_registries = {str(row.get("method_registry_checksum", "")) for row in rows}
    if len(observed_protocol) != 1 or next(iter(observed_protocol)) != protocol.checksum:
        raise ValueError(f"mixed or mismatched protocol checksums: {sorted(observed_protocol)}")
    if len(observed_parameters) > 1:
        raise ValueError(f"mixed parameters checksums: {sorted(observed_parameters)}")
    if len(observed_registries) != 1 or next(iter(observed_registries)) != expected_registry:
        raise ValueError(f"mixed or mismatched method registries: {sorted(observed_registries)}")

    versions = {str(row.get("runtime_protocol_version", "")) for row in rows}
    if versions != {protocol.protocol_version}:
        raise ValueError(f"mixed runtime protocol versions: {sorted(versions)}")
    evidence = {str(row.get("evidence_class", "")) for row in rows}
    if not allow_nonconfirmatory and evidence != {"confirmatory"}:
        raise ValueError(
            f"refusing inferential analysis for non-confirmatory evidence {sorted(evidence)}"
        )

    cells: dict[tuple[str, str, int, int], set[str]] = defaultdict(set)
    repositories: dict[str, str] = {}
    for row in rows:
        missing = [key for key in _IDENTITY_COLUMNS if key not in row or row[key] == ""]
        if missing:
            raise ValueError(f"analysis rows are missing protocol identity fields {missing}")
        method = str(row.get("method", ""))
        if method not in expected_methods:
            raise ValueError(f"method is not registered in protocol: {method}")
        try:
            gamma = float(row["gamma"])
            seed_slot = int(row["seed_slot"])
            repetition_index = int(row["repetition_index"])
        except (TypeError, ValueError) as error:
            raise ValueError("analysis row has invalid gamma/seed_slot/repetition_index") from error
        protocol.validate_gamma(gamma)
        if seed_slot not in protocol.seed_slots:
            raise ValueError(f"seed_slot is not registered: {seed_slot}")
        if not 0 <= repetition_index < protocol.repetitions:
            raise ValueError(f"repetition_index is not registered: {repetition_index}")
        manifest = str(row.get("manifest_checksum", ""))
        if not manifest:
            raise ValueError("analysis rows require manifest_checksum")
        cell = (manifest, str(gamma), seed_slot, repetition_index)
        if method in cells[cell]:
            raise ValueError(f"duplicate method row in analysis cell: {cell} / {method}")
        cells[cell].add(method)
        repository = str(row.get("repository", ""))
        if manifest in repositories and repositories[manifest] != repository:
            raise ValueError(f"paired rows disagree on repository for {manifest}")
        repositories[manifest] = repository

        if method == "ilp":
            exact_claim = any(
                _as_bool(row.get(key))
                for key in ("solver_is_exact", "exact_reference_eligible", "exact_reference_claim")
            )
            if exact_claim and not _is_exact_reference(row):
                raise ValueError(
                    "exact-reference claim is invalid for non-optimal/unverified ILP row"
                )

        parameters = load_parameters(gamma=gamma)
        if row.get("parameters_checksum") != parameters.checksum:
            raise ValueError(f"parameters checksum does not match gamma={gamma}")
        if row.get("parameters_file_checksum") != parameters.file_checksum:
            raise ValueError("parameters file checksum does not match frozen parameters")

    for cell, methods in cells.items():
        missing = sorted(expected_methods - methods)
        extra = sorted(methods - expected_methods)
        if missing or extra:
            raise ValueError(
                f"paired method cells incomplete for {cell}: missing={missing}, extra={extra}"
            )


def _percentile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _repository_variance_interval(
    values: Sequence[float], *, samples: int, seed: int, confidence_level: float
) -> tuple[float, float]:
    """Bootstrap the between-repository sample variance for the pilot design gate."""

    if len(values) < 2:
        variance = 0.0
        return variance, variance
    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(samples):
        sample = [rng.choice(values) for _ in values]
        mean = fmean(sample)
        draws.append(sum((value - mean) ** 2 for value in sample) / (len(sample) - 1))
    tail = (1.0 - confidence_level) / 2.0
    return _percentile(draws, tail), _percentile(draws, 1.0 - tail)


def _within_repository_mc_variance(
    rows: Sequence[Mapping[str, str]], reference: str, target: str = "pact"
) -> float:
    """Estimate stochastic variance within each repository across protocol cells."""

    by_cell: dict[tuple[str, str, str, str], dict[str, Mapping[str, str]]] = defaultdict(dict)
    for row in rows:
        if row.get("method") not in {reference, target}:
            continue
        key = (
            str(row.get("manifest_checksum", "")),
            str(row.get("gamma", "")),
            str(row.get("seed_slot", "")),
            str(row.get("repetition_index", "")),
        )
        by_cell[key][str(row["method"])] = row
    by_repository: dict[str, list[float]] = defaultdict(list)
    for cell in by_cell.values():
        if reference not in cell or target not in cell:
            continue
        baseline = float(cell[reference]["modeled_social_cost"])
        if baseline == 0:
            continue
        if cell[target]["termination"] not in {"completed", "converged"}:
            continue
        by_repository[str(cell[target]["repository"])].append(
            (float(cell[target]["modeled_social_cost"]) - baseline) / baseline
        )
    variances = []
    for values in by_repository.values():
        if len(values) >= 2:
            mean = fmean(values)
            variances.append(sum((value - mean) ** 2 for value in values) / (len(values) - 1))
    return fmean(variances) if variances else 0.0


def _repository_effects(
    rows: Sequence[Mapping[str, str]],
    reference: str,
    *,
    target: str = "pact",
    require_reference_optimal: bool = False,
    allow_target_budget_exhausted: bool = False,
) -> tuple[dict[str, float], int, int]:
    by_episode: dict[object, dict[str, Mapping[str, str]]] = defaultdict(dict)
    for row in rows:
        method = row["method"]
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
    zero_reference = 0
    episode_count = 0
    for methods in by_episode.values():
        if target not in methods or reference not in methods:
            continue
        treatment, baseline = methods[target], methods[reference]
        valid_target_terminations = {"completed", "converged"}
        if allow_target_budget_exhausted:
            valid_target_terminations.add("budget_exhausted")
        if treatment["termination"] not in valid_target_terminations:
            continue
        if baseline["termination"] not in {"completed", "converged"}:
            continue
        if require_reference_optimal and not _is_exact_reference(baseline):
            continue
        baseline_cost = float(baseline["modeled_social_cost"])
        if baseline_cost == 0:
            zero_reference += 1
            continue
        if treatment["repository"] != baseline["repository"]:
            raise ValueError("paired rows disagree on repository")
        effects[treatment["repository"]].append(
            (float(treatment["modeled_social_cost"]) - baseline_cost) / baseline_cost
        )
        episode_count += 1
    return ({repo: fmean(values) for repo, values in effects.items()}, episode_count, zero_reference)


def contrast(
    rows: Sequence[Mapping[str, str]],
    reference: str,
    *,
    bootstrap_samples: int,
    seed: int,
    target: str = "pact",
    require_reference_optimal: bool = False,
    allow_target_budget_exhausted: bool = False,
    confidence_level: float = 0.95,
) -> Contrast:
    by_repository, episode_count, zero_reference = _repository_effects(
        rows,
        reference,
        target=target,
        require_reference_optimal=require_reference_optimal,
        allow_target_budget_exhausted=allow_target_budget_exhausted,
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
        (item for item in contrasts if item.bootstrap_p_two_sided is not None),
        key=lambda item: float(item.bootstrap_p_two_sided),
    )
    adjusted: dict[str, float] = {}
    running = 0.0
    for rank, item in enumerate(ordered):
        candidate = min(
            1.0,
            (len(ordered) - rank) * float(item.bootstrap_p_two_sided),
        )
        running = max(running, candidate)
        adjusted[item.reference] = running
    return [replace(item, holm_adjusted_p=adjusted.get(item.reference)) for item in contrasts]


def analyze(
    rows: Sequence[Mapping[str, str]],
    *,
    protocol: RuntimeProtocol | None = None,
    gamma: float | None = None,
    bootstrap_samples: int | None = None,
    seed: int | None = None,
    allow_nonconfirmatory: bool = False,
    runlist_report: str | Path | FrozenRunlist | None = None,
) -> dict[str, object]:
    protocol_bound = protocol is not None
    protocol = protocol or load_runtime_protocol()
    settings = protocol.analysis
    selected_gamma = protocol.primary_gamma if gamma is None else float(gamma)
    protocol.validate_gamma(selected_gamma)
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
            rows, protocol, allow_nonconfirmatory=allow_nonconfirmatory
        )

    selected = [row for row in rows if float(row["gamma"]) == selected_gamma]
    if not selected:
        raise ValueError(f"no rows exist for gamma={selected_gamma}")
    evidence = sorted({row["evidence_class"] for row in selected})
    if (
        (protocol_bound or identity_bound)
        and
        evidence
        and set(evidence) & {"pilot", "confirmatory"}
        and runlist_report is None
        and not allow_nonconfirmatory
    ):
        raise ValueError(
            "pilot/confirmatory analysis requires a frozen runlist report"
        )
    if evidence != ["confirmatory"] and not allow_nonconfirmatory:
        raise ValueError(
            f"refusing inferential analysis for evidence classes {evidence}; "
            "non-confirmatory input is permitted only for pipeline smoke tests"
        )

    grid_summary: dict[str, object] | None = None
    if runlist_report is not None:
        frozen = (
            runlist_report
            if isinstance(runlist_report, FrozenRunlist)
            else load_frozen_runlist_report(runlist_report)
        )
        grid_summary = validate_complete_grid(
            selected,
            protocol,
            frozen,
            gamma=selected_gamma,
            evidence_class=evidence[0] if len(evidence) == 1 else None,
        )

    primary_reference = _primary_reference(protocol)
    primary = contrast(
        selected,
        primary_reference,
        bootstrap_samples=bootstrap_samples,
        seed=seed,
        confidence_level=confidence_level,
    )
    primary_values, _, _ = _repository_effects(selected, primary_reference)
    primary_payload = primary.to_json()
    variance_low, variance_high = _repository_variance_interval(
        list(primary_values.values()),
        samples=bootstrap_samples,
        seed=seed + 300,
        confidence_level=confidence_level,
    )
    primary_payload["repository_variance_interval"] = {
        "low": variance_low,
        "high": variance_high,
    }
    stochastic = {
        "monte_carlo_variance": _within_repository_mc_variance(
            selected, primary_reference
        ),
        "estimator": "mean_within_repository_cell_sample_variance",
    }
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
                bootstrap_samples=bootstrap_samples,
                seed=seed + 100 + index,
                confidence_level=confidence_level,
            ).to_json(),
        }
        for index, method in enumerate(OPTIMALITY_METHODS)
    ]
    ablations = [
        {
            "method": method,
            **contrast(
                selected,
                "pact",
                target=method,
                allow_target_budget_exhausted=method == "pact_log_linear",
                bootstrap_samples=bootstrap_samples,
                seed=seed + 200 + index,
                confidence_level=confidence_level,
            ).to_json(),
        }
        for index, method in enumerate(ABLATION_VARIANTS)
    ]
    statuses = Counter(
        (row["method"], row["termination"], row.get("solver_status", ""))
        for row in selected
    )
    confirmatory_ready = evidence == ["confirmatory"] and primary.repository_count >= 20
    exact_exclusions = Counter()
    for row in selected:
        if row.get("method") == "ilp":
            reason = _exact_reference_reason(row)
            if reason is not None:
                exact_exclusions[reason] += 1
    analysis_checksum = _analysis_protocol_checksum(protocol)
    method_registry = method_registry_checksum(protocol)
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
    reportable = evidence == ["confirmatory"]
    result = {
        "schema_version": "1.0.0",
        "evidence_classes": evidence,
        "reportable": reportable,
        "analysis_protocol_checksum": analysis_checksum,
        "gamma": selected_gamma,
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
            "unit": settings["unit"],
            "identity_bound": identity_bound,
        },
        "primary": {
            **primary_payload,
            "smallest_effect_of_interest": -0.10,
            "decision_status": (
                "evaluated"
                if confirmatory_ready
                else "not_evaluated_nonconfirmatory"
                if evidence != ["confirmatory"]
                else "not_evaluated_insufficient_repositories"
            ),
            "claim_supported": (
                primary.ci_high is not None and primary.ci_high < -0.10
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
        "stochastic": stochastic,
    }
    if grid_summary is not None:
        result["analysis_grid"] = grid_summary
        result["provenance"].update(
            {
                "runlist_universe_digest": grid_summary["runlist_universe_digest"],
                "expected_row_count": grid_summary["expected_row_count"],
                "observed_row_count": grid_summary["observed_row_count"],
                "manifest_count": grid_summary["manifest_count"],
                "runlist_report_sha256": grid_summary["report_sha256"],
            }
        )
    return result


def _opaque_method_label(method: str, commitment: str) -> str:
    digest = hashlib.sha256(f"{commitment}\0{method}".encode("utf-8")).hexdigest()
    return f"arm-{digest[:16]}"


def opaque_method_labels(protocol: RuntimeProtocol, commitment: str) -> dict[str, str]:
    """Return the deterministic label mapping used only at the unblind boundary."""

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    if not isinstance(commitment, str) or not commitment.strip():
        raise ValueError("blinding commitment must be a non-empty string")
    result = {
        method: _opaque_method_label(method, commitment)
        for method in (*protocol.primary_methods, *protocol.ablation_methods)
    }
    return result


def blind_summary(
    summary: Mapping[str, object],
    *,
    protocol: RuntimeProtocol,
    commitment: str,
) -> dict[str, object]:
    """Return a method-blinded derived summary without changing raw analysis data."""

    if not isinstance(protocol, RuntimeProtocol):
        raise TypeError("protocol must be a RuntimeProtocol")
    if not isinstance(commitment, str) or not commitment.strip():
        raise ValueError("blinding commitment must be a non-empty string")
    labels = opaque_method_labels(protocol, commitment)

    def blinded_contrast(item: Mapping[str, object], comparison_id: str) -> dict[str, object]:
        reference = str(item["reference"])
        if reference not in labels:
            raise ValueError(f"contrast references an unregistered method: {reference}")
        result = {
            key: value
            for key, value in item.items()
            if key not in {"reference", "method", "decision_status", "claim_supported"}
        }
        result.update(
            {
                "comparison_id": comparison_id,
                "treatment_label": labels["pact"],
                "reference_label": labels[reference],
            }
        )
        return result

    primary = summary.get("primary")
    if not isinstance(primary, Mapping):
        raise ValueError("analysis summary is missing primary contrast")
    blinded_primary = blinded_contrast(primary, "primary")

    contrasts = [
        blinded_contrast(item, f"secondary-{index}")
        for index, item in enumerate(summary.get("secondary", ()), start=1)
        if isinstance(item, Mapping)
    ]
    contrast_index = len(contrasts) + 1
    for group_name in ("optimality_gaps", "ablations"):
        group = summary.get(group_name, ())
        for item in group:
            if isinstance(item, Mapping):
                contrasts.append(blinded_contrast(item, f"contrast-{contrast_index}"))
                contrast_index += 1

    provenance = summary.get("provenance", {})
    if not isinstance(provenance, Mapping):
        raise ValueError("analysis summary has invalid provenance")
    blinded_provenance = {
        key: value for key, value in provenance.items() if key != "primary_reference"
    }
    commitment_digest = hashlib.sha256(commitment.encode("utf-8")).hexdigest()
    result = {
        "schema_version": "pilot-blinded-summary-v1",
        "blinded": True,
        "evidence_classes": summary.get("evidence_classes", []),
        "reportable": False,
        "gamma": summary.get("gamma"),
        "bootstrap": summary.get("bootstrap"),
        "provenance": blinded_provenance,
        "blinding": {
            "algorithm": "sha256(commitment + NUL + registered_method)",
            "commitment_digest": commitment_digest,
            "mapping_released": False,
        },
        "primary_comparison": blinded_primary,
        "stochastic": summary.get("stochastic", {}),
        "contrasts": contrasts,
    }
    if isinstance(summary.get("analysis_grid"), Mapping):
        result["analysis_grid"] = dict(summary["analysis_grid"])
    serialized = json.dumps(result, sort_keys=True)
    leaked = [method for method in labels if method in serialized]
    if leaked:
        raise ValueError(f"blinded summary leaks registered method names: {leaked}")
    return result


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
