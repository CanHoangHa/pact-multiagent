"""Exploratory repository-cluster analysis for established baselines."""

from __future__ import annotations

from collections import defaultdict
import math
import random
from statistics import fmean
from typing import Any, Mapping, Sequence

from .coordination.extension_contract import (
    ESTABLISHED_BASELINE_EXTENSION_METHODS,
    ESTABLISHED_BASELINE_EXTENSION_REPETITIONS,
    ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS,
)


TARGETS = ("alns", "dgls")
VALID_TERMINATIONS = {"completed", "converged"}


def _percentile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _holm(p_values: Mapping[str, float]) -> dict[str, float]:
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    adjusted: dict[str, float] = {}
    running = 0.0
    count = len(ordered)
    for rank, (method, value) in enumerate(ordered):
        running = max(running, min(1.0, (count - rank) * value))
        adjusted[method] = running
    return adjusted


def analyze_established_baseline_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    expected_manifest_ids: Sequence[str],
    bootstrap_samples: int,
    bootstrap_seed: int,
    confidence_level: float,
    expected_gamma: float,
) -> dict[str, Any]:
    """Analyze a complete locked grid; missing/invalid pairs are fatal."""

    if bootstrap_samples < 100:
        raise ValueError("bootstrap_samples must be at least 100")
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be between zero and one")
    expected_manifests = set(expected_manifest_ids)
    if not expected_manifests or len(expected_manifests) != len(expected_manifest_ids):
        raise ValueError("expected manifests must be nonempty and unique")
    expected_controls = {
        (seed_slot, repetition)
        for seed_slot in ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS
        for repetition in ESTABLISHED_BASELINE_EXTENSION_REPETITIONS
    }
    cells: dict[tuple[str, int, int], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    repositories: dict[str, str] = {}
    for row in rows:
        manifest_id = str(row.get("manifest_id", ""))
        method = str(row.get("method", ""))
        if manifest_id not in expected_manifests:
            raise ValueError(f"analysis row has an unselected manifest: {manifest_id}")
        if method not in ESTABLISHED_BASELINE_EXTENSION_METHODS:
            raise ValueError(f"analysis row has an unauthorized method: {method}")
        try:
            control = (int(row["seed_slot"]), int(row["repetition_index"]))
            gamma = float(row["gamma"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("analysis row has an invalid control identity") from error
        if gamma != float(expected_gamma):
            raise ValueError("analysis row is outside the frozen primary gamma")
        if control not in expected_controls:
            raise ValueError(f"analysis row is outside frozen controls: {control}")
        if str(row.get("termination", "")) not in VALID_TERMINATIONS:
            raise ValueError("analysis contains an incomplete paired cell")
        repository = str(row.get("repository", ""))
        if not repository:
            raise ValueError("analysis row lacks repository identity")
        previous_repository = repositories.setdefault(manifest_id, repository)
        if previous_repository != repository:
            raise ValueError("paired rows disagree on repository identity")
        key = (manifest_id, *control)
        if method in cells[key]:
            raise ValueError(f"duplicate analysis cell: {key} / {method}")
        cells[key][method] = row

    expected_keys = {
        (manifest_id, seed_slot, repetition)
        for manifest_id in expected_manifests
        for seed_slot, repetition in expected_controls
    }
    if set(cells) != expected_keys:
        raise ValueError(
            "paired cell grid is incomplete; no imputation or partial-pair deletion is allowed"
        )
    expected_methods = set(ESTABLISHED_BASELINE_EXTENSION_METHODS)
    for key, methods in cells.items():
        if set(methods) != expected_methods:
            raise ValueError(f"paired methods are incomplete for {key}")

    manifest_effects: dict[str, dict[str, list[float]]] = {
        target: defaultdict(list) for target in TARGETS
    }
    for (manifest_id, _slot, _repetition), methods in cells.items():
        pact_cost = float(methods["pact"]["modeled_social_cost"])
        if not math.isfinite(pact_cost) or pact_cost == 0.0:
            raise ValueError("PACT reference cost must be finite and nonzero")
        for target in TARGETS:
            target_cost = float(methods[target]["modeled_social_cost"])
            if not math.isfinite(target_cost):
                raise ValueError("baseline cost must be finite")
            manifest_effects[target][manifest_id].append(
                (target_cost - pact_cost) / pact_cost
            )

    repository_effects: dict[str, dict[str, float]] = {}
    raw_p_values: dict[str, float] = {}
    alpha = 1.0 - confidence_level
    rng = random.Random(bootstrap_seed)
    for target in TARGETS:
        by_repository: dict[str, list[float]] = defaultdict(list)
        for manifest_id, values in manifest_effects[target].items():
            if len(values) != len(expected_controls):
                raise AssertionError("validated manifest lost a control")
            by_repository[repositories[manifest_id]].append(fmean(values))
        collapsed = {
            repository: fmean(values)
            for repository, values in sorted(by_repository.items())
        }
        values = list(collapsed.values())
        if not values:
            raise ValueError("analysis contains no repositories")
        draws = [
            fmean(rng.choice(values) for _ in values)
            for _ in range(bootstrap_samples)
        ]
        positive = sum(value >= 0.0 for value in draws)
        negative = sum(value <= 0.0 for value in draws)
        p_value = min(1.0, 2.0 * min(positive, negative) / bootstrap_samples)
        raw_p_values[target] = p_value
        repository_effects[target] = {
            "repository_count": len(values),
            "manifest_count": len(manifest_effects[target]),
            "mean_relative_difference": fmean(values),
            "ci_low": _percentile(draws, alpha / 2.0),
            "ci_high": _percentile(draws, 1.0 - alpha / 2.0),
            "bootstrap_p_two_sided": p_value,
            "repository_effects": collapsed,
        }
    adjusted = _holm(raw_p_values)
    contrasts = []
    for target in TARGETS:
        contrast = dict(repository_effects[target])
        contrast["method"] = target
        contrast["reference"] = "pact"
        contrast["holm_adjusted_p"] = adjusted[target]
        contrasts.append(contrast)

    return {
        "schema": "pact.established-baseline-exploratory-analysis/v1",
        "analysis_classification": "exploratory",
        "reportable_as_confirmatory": False,
        "manifest_count": len(expected_manifests),
        "cell_count": len(rows),
        "methods": list(ESTABLISHED_BASELINE_EXTENSION_METHODS),
        "controls": {
            "seed_slots": list(ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS),
            "repetitions": list(ESTABLISHED_BASELINE_EXTENSION_REPETITIONS),
        },
        "estimand": {
            "formula": "(baseline_cost - pact_cost) / pact_cost",
            "direction": "positive favors PACT; negative favors the baseline",
            "collapse": "mean controls within manifest, mean manifests within repository",
            "uncertainty": "equal-weight repository bootstrap",
            "missingness": "fail on any missing or incomplete paired cell; no imputation",
        },
        "bootstrap": {
            "unit": "repository",
            "samples": bootstrap_samples,
            "seed": bootstrap_seed,
            "confidence_level": confidence_level,
        },
        "multiplicity": "Holm correction across PACT-ALNS and PACT-DGLS",
        "contrasts": contrasts,
    }


__all__ = ["analyze_established_baseline_rows"]
