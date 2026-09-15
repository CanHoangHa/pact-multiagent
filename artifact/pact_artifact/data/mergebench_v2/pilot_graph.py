"""Discovery-only formula search for Interaction Graph evidence."""

from __future__ import annotations

import itertools
import math
from typing import Any, Iterable, Mapping


FEATURE_NAMES = (
    "direct_overlap_jaccard",
    "import_call_density",
    "cochange_log1p",
    "shared_test_coverage_jaccard",
)


def _jaccard(left: set[str] | None, right: set[str] | None) -> float | None:
    if left is None or right is None:
        return None
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def build_pair_features(
    files_left: set[str] | None,
    files_right: set[str] | None,
    *,
    import_edges: int | None,
    call_edges: int | None,
    cochange_count: int | None,
    tests_left: set[str] | None,
    tests_right: set[str] | None,
) -> dict[str, float | None]:
    union_size = len((files_left or set()) | (files_right or set()))
    density = None
    if import_edges is not None and call_edges is not None and files_left is not None and files_right is not None:
        density = (import_edges + call_edges) / max(union_size, 1)
    return {
        "direct_overlap_jaccard": _jaccard(files_left, files_right),
        "import_call_density": density,
        "cochange_log1p": math.log1p(cochange_count) if cochange_count is not None else None,
        "shared_test_coverage_jaccard": _jaccard(tests_left, tests_right),
    }


def score_pair(features: Mapping[str, float | None], weights: Mapping[str, float]) -> dict[str, Any]:
    support = {name: features.get(name) is not None for name in FEATURE_NAMES}
    supported_weight = sum(float(weights.get(name, 0.0)) for name in FEATURE_NAMES if support[name])
    if supported_weight <= 0:
        return {"score": None, "support_mask": support, "supported": False}
    score = sum(float(features[name]) * float(weights.get(name, 0.0)) for name in FEATURE_NAMES if support[name]) / supported_weight
    return {"score": score, "support_mask": support, "supported": True}


def simplex_weights(*, step: float = 0.25) -> Iterable[dict[str, float]]:
    if step <= 0 or step > 1:
        raise ValueError("simplex step must be in (0, 1]")
    units = round(1.0 / step)
    if abs(units * step - 1.0) > 1e-9:
        raise ValueError("simplex step must divide 1")
    for allocation in itertools.product(range(units + 1), repeat=len(FEATURE_NAMES)):
        if sum(allocation) != units:
            continue
        yield {name: allocation[index] / units for index, name in enumerate(FEATURE_NAMES)}


def _auprc(rows: list[dict[str, Any]], weights: Mapping[str, float]) -> float:
    scored = []
    for row in rows:
        result = score_pair(row.get("features", {}), weights)
        if result["supported"]:
            scored.append((float(result["score"]), int(row.get("label", 0)), str(row.get("repository_uid", ""))))
    scored.sort(key=lambda item: (-item[0], item[2]))
    positives = sum(label for _, label, _ in scored)
    if not positives:
        return 0.0
    seen = 0
    precision_sum = 0.0
    for index, (_, label, _) in enumerate(scored, 1):
        if label:
            seen += 1
            precision_sum += seen / index
    return precision_sum / positives


def _grouped_auprc(rows: list[dict[str, Any]], weights: Mapping[str, float]) -> tuple[float, int]:
    by_repository: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_repository.setdefault(str(row.get("repository_uid", "")), []).append(row)
    values = []
    for group in by_repository.values():
        if any(int(row.get("label", 0)) for row in group):
            values.append(_auprc(group, weights))
    return (sum(values) / len(values) if values else 0.0, len(values))


def fit_discovery_formula(rows: Iterable[Mapping[str, Any]], *, simplex_step: float = 0.25) -> dict[str, Any]:
    rows = [dict(row) for row in rows]
    if not rows:
        raise ValueError("formula search requires rows")
    candidates = []
    for weights in simplex_weights(step=simplex_step):
        grouped_score, grouped_count = _grouped_auprc(rows, weights)
        candidates.append({"weights": weights, "auprc": grouped_score, "groups_with_positive": grouped_count})
    candidates.sort(key=lambda item: (-item["auprc"], sum(value > 0 for value in item["weights"].values()), tuple(item["weights"].values())))
    winner = candidates[0]
    baseline_weights = {name: (1.0 if name == "direct_overlap_jaccard" else 0.0) for name in FEATURE_NAMES}
    baseline_auprc, baseline_groups = _grouped_auprc(rows, baseline_weights)
    groups = sorted({str(row.get("repository_uid", "")) for row in rows})
    return {
        "schema": "pact.mergebench-v2-pilot-graph-formula/1",
        "evaluation_unit": "repository_grouped",
        "selection": "simplex_grid_max_auprc_then_simplest",
        "simplex_step": simplex_step,
        "candidate_count": len(candidates),
        "weights": winner["weights"],
        "auprc": winner["auprc"],
        "groups_with_positive": winner["groups_with_positive"],
        "baseline_direct_overlap_auprc": baseline_auprc,
        "baseline_groups_with_positive": baseline_groups,
        "repository_groups": groups,
        "support_masks_required": True,
        "heldout_evaluation": "not_run_until_formula_freeze",
    }
