"""Explicit reporting-only amendments for historical released summaries.

Never recompute or replace statistics here. Historical bytes remain audit
evidence; derived reference metadata follows the package's family contract.
"""
from __future__ import annotations

import copy
from typing import Any, Mapping

CONTRACTS = {
    "PRIMARY": ("primary-r2", "primary_gamma", "confirmatory"),
    "CORE_ABLATION": ("ablation-core-r2", "primary_ablation_core", "confirmatory"),
    "LOG_LINEAR": ("log-linear-r2", "log_linear_exploratory", "exploratory_sensitivity"),
}


def normalize_summary(summary: Mapping[str, Any], family: Mapping[str, Any]) -> dict:
    scope = summary.get("analysis_scope")
    if scope not in CONTRACTS:
        raise ValueError(f"unsupported reporting scope: {scope}")
    family_id, cell_family, inference = CONTRACTS[scope]
    if (family.get("family_id"), family.get("cell_plan_family"), family.get("inference_class")) != (
        family_id, cell_family, inference
    ):
        raise ValueError("reporting family contract mismatch")
    if summary.get("cell_plan_family") != cell_family or summary.get("evidence_classes") != ["confirmatory"]:
        raise ValueError("summary population/evidence differs from reporting contract")
    provenance = summary.get("provenance", {})
    if provenance.get("protocol_checksum") != family.get("protocol_checksum"):
        raise ValueError("summary runtime protocol differs from reporting contract")
    if not summary.get("analysis_protocol_checksum") or summary.get("analysis_protocol_checksum") != provenance.get("analysis_protocol_checksum"):
        raise ValueError("summary analysis protocol checksum mismatch")
    if summary.get("inference_class", inference) != inference:
        raise ValueError("contradictory summary inference class")
    if inference == "confirmatory" and (
        summary.get("reportable") is not True
        or summary.get("analysis_classification", "confirmatory") != "confirmatory"
        or summary.get("reportable_as_confirmatory", True) is not True
    ):
        raise ValueError("reporting amendment cannot promote non-reportable evidence")
    result = copy.deepcopy(dict(summary))
    # These two compatibility defaults are emitted by the current analyzer.
    result.setdefault("selection_coverage", None)
    result["provenance"].setdefault("selection_identity_sha256", None)
    result["inference_class"] = inference
    result["analysis_classification"] = "confirmatory" if inference == "confirmatory" else "exploratory"
    result["reportable"] = inference == "confirmatory"
    result["reportable_as_confirmatory"] = inference == "confirmatory"
    return result


def require_reporting_summary(summary: Mapping[str, Any], scope: str) -> None:
    """Permit explicitly labelled historical exploratory sensitivity only.

    Legacy confirmatory reporting remains supported for non-package callers;
    the package reproducer always applies its checksum-bound reporting lock.
    """
    if summary.get("analysis_scope") != scope or summary.get("evidence_classes") != ["confirmatory"]:
        raise ValueError(
            f"{scope} summary is not reportable confirmatory evidence "
            "(population/evidence mismatch)"
        )
    if scope == "LOG_LINEAR" and summary.get("analysis_classification") == "exploratory":
        if (summary.get("cell_plan_family") != "log_linear_exploratory"
            or summary.get("inference_class") != "exploratory_sensitivity"
            or summary.get("reportable") is not False
            or summary.get("reportable_as_confirmatory") is not False):
            raise ValueError("log-linear exploratory reporting contract mismatch")
    elif summary.get("reportable") is not True or summary.get("analysis_classification", "confirmatory") != "confirmatory":
        raise ValueError(f"{scope} summary is not reportable confirmatory evidence")
