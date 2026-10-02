from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from pact_artifact.reproduction.reporting import normalize_summary, require_reporting_summary
from pact_artifact.reproduction.comparison import compare_json


def _inputs():
    family = {"family_id": "log-linear-r2", "cell_plan_family": "log_linear_exploratory",
              "inference_class": "exploratory_sensitivity", "protocol_checksum": "a" * 64}
    summary = {"analysis_scope": "LOG_LINEAR", "cell_plan_family": "log_linear_exploratory",
               "evidence_classes": ["confirmatory"], "reportable": True,
               "analysis_protocol_checksum": "b" * 64,
               "provenance": {"protocol_checksum": "a" * 64, "analysis_protocol_checksum": "b" * 64},
               "bootstrap": {"samples": 10000, "seed": 2027},
               "ablations": [{"mean_relative_difference": 0.123, "ci_low": 0.1}]}
    return summary, family


def test_reporting_amendment_does_not_mutate_statistics_or_input():
    summary, family = _inputs()
    original = copy.deepcopy(summary)
    normalized = normalize_summary(summary, family)
    assert summary == original
    assert normalized["ablations"] == summary["ablations"]
    assert normalized["bootstrap"] == summary["bootstrap"]
    assert normalized["analysis_protocol_checksum"] == summary["analysis_protocol_checksum"]
    assert normalized["analysis_classification"] == "exploratory"
    assert normalized["reportable_as_confirmatory"] is False
    require_reporting_summary(normalized, "LOG_LINEAR")
    assert normalize_summary(normalized, family) == normalized


@pytest.mark.parametrize("field,value", [("inference_class", "confirmatory"), ("protocol_checksum", "wrong"),
                                          ("cell_plan_family", "primary_gamma"), ("family_id", "primary-r2")])
def test_contradictory_family_contract_is_rejected(field, value):
    summary, family = _inputs()
    family[field] = value
    with pytest.raises(ValueError):
        normalize_summary(summary, family)


@pytest.mark.parametrize("field,value", [("reportable", True), ("reportable_as_confirmatory", True),
                                         ("inference_class", "confirmatory")])
def test_renderer_rejects_exploratory_claimed_confirmatory(field, value):
    summary, family = _inputs()
    normalized = normalize_summary(summary, family)
    normalized[field] = value
    with pytest.raises(ValueError):
        require_reporting_summary(normalized, "LOG_LINEAR")


def test_path_relocation_is_hash_bound_and_does_not_hide_metrics(tmp_path):
    policy = {"ignored_fields": [], "sha256_bound_path_records": ["$.input_files.*"],
              "floating_tolerances": {"analysis": {"rtol": 1e-10, "atol": 1e-12}}}
    expected = {"input_files": [{"path": "/machine-a/rows.csv", "sha256": "a" * 64}], "cost": 0.2}
    actual = copy.deepcopy(expected)
    actual["input_files"][0]["path"] = "D:/package/rows.csv"
    left, right = tmp_path / "left.json", tmp_path / "right.json"
    def compare():
        left.write_text(json.dumps(expected))
        right.write_text(json.dumps(actual))
        return compare_json(left, right, policy)
    assert compare().equal
    actual["cost"] = 0.3
    assert not compare().equal
    actual["cost"] = 0.2
    actual["input_files"][0]["sha256"] = "b" * 64
    assert not compare().equal
    actual["input_files"][0]["sha256"] = "invalid"
    expected["input_files"][0]["sha256"] = "invalid"
    assert not compare().equal


def test_normalizer_must_not_promote_nonreportable_primary():
    summary, family = _inputs()
    summary.update(analysis_scope="PRIMARY", cell_plan_family="primary_gamma", reportable=False)
    family.update(family_id="primary-r2", cell_plan_family="primary_gamma", inference_class="confirmatory")
    with pytest.raises(ValueError, match="cannot promote"):
        normalize_summary(summary, family)


def test_core_holm_amendment_binds_the_canonical_reference():
    root = Path(__file__).resolve().parents[3]
    reference_relative = "artifact/results/statistics/confirmatory-v6-active-v5-r2-core-ablation.json"
    amendment_path = root / "artifact/results/statistics/amendments/2026-10-03-core-ablation-holm.json"
    reference_bytes = subprocess.run(
        ["git", "show", f"HEAD:{reference_relative}"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout
    reference = json.loads(reference_bytes)
    amendment = json.loads(amendment_path.read_bytes())

    assert amendment["status"] == "APPROVED"
    assert amendment["canonical_reference_sha256"] == hashlib.sha256(reference_bytes).hexdigest()
    actual = {
        item["method"]: {
            "bootstrap_p_two_sided": item["bootstrap_p_two_sided"],
            "holm_adjusted_p": item["holm_adjusted_p"],
        }
        for item in reference["ablations"]
    }
    assert actual == amendment["canonical_values"]
    assert all(item["holm_adjusted_p"] is not None for item in reference["ablations"])
    assert amendment["effect"]["raw_rows_changed"] is False
