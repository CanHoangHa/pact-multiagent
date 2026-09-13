"""Frozen repository-level paired analysis for confirmatory episode rows."""

from __future__ import annotations

import csv
import json
import math
import random
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from statistics import fmean
from typing import Iterable, Mapping, Sequence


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
    allow_target_budget_exhausted: bool = False,
) -> tuple[dict[str, float], int, int]:
    by_episode: dict[str, dict[str, Mapping[str, str]]] = defaultdict(dict)
    for row in rows:
        method = row["method"]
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
        if require_reference_optimal and baseline.get("solver_status") != "optimal":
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
        ci_low=_percentile(draws, 0.025),
        ci_high=_percentile(draws, 0.975),
        bootstrap_p_two_sided=p_value,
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
    gamma: float = 1.0,
    bootstrap_samples: int = 10_000,
    seed: int = 2027,
    allow_nonconfirmatory: bool = False,
) -> dict[str, object]:
    if bootstrap_samples < 100:
        raise ValueError("bootstrap_samples must be at least 100")
    selected = [row for row in rows if float(row["gamma"]) == gamma]
    if not selected:
        raise ValueError(f"no rows exist for gamma={gamma}")
    evidence = sorted({row["evidence_class"] for row in selected})
    if evidence != ["confirmatory"] and not allow_nonconfirmatory:
        raise ValueError(
            f"refusing inferential analysis for evidence classes {evidence}; "
            "non-confirmatory input is permitted only for pipeline smoke tests"
        )

    primary = contrast(
        selected, "independent_choice", bootstrap_samples=bootstrap_samples, seed=seed
    )
    secondary = _holm(
        [
            contrast(
                selected,
                reference,
                bootstrap_samples=bootstrap_samples,
                seed=seed + index + 1,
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
            ).to_json(),
        }
        for index, method in enumerate(ABLATION_VARIANTS)
    ]
    statuses = Counter(
        (row["method"], row["termination"], row.get("solver_status", ""))
        for row in selected
    )
    confirmatory_ready = evidence == ["confirmatory"] and primary.repository_count >= 20
    return {
        "schema_version": "1.0.0",
        "evidence_classes": evidence,
        "gamma": gamma,
        "bootstrap": {
            "unit": "repository",
            "samples": bootstrap_samples,
            "seed": seed,
            "interval": 0.95,
        },
        "primary": {
            **primary.to_json(),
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
