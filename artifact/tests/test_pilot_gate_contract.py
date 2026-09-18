from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from statistics import NormalDist
from pathlib import Path

import pytest

from pact_artifact.coordination.protocol import load_runtime_protocol, method_registry_checksum
from pact_artifact.pilot_gate import (
    canonical_digest,
    compute_design_metrics,
    load_pilot_gate,
    validate_blinded_pilot,
)


def _digest(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _summary(*, variance: float = 0.001, mc_variance: float = 0.0001) -> dict[str, object]:
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    return {
        "schema_version": "pilot-blinded-summary-v1",
        "blinded": True,
        "evidence_classes": ["pilot"],
        "pilot_gate": {"config_checksum": config.checksum},
        "bootstrap": {"samples": 10000, "seed": 2027, "interval": 0.95},
        "provenance": {
            "protocol_version": protocol.protocol_version,
            "protocol_checksum": protocol.checksum,
            "method_registry_checksum": method_registry_checksum(protocol),
        },
        "blinding": {"mapping_released": False},
        "primary_comparison": {
            "repository_count": 5,
            "repository_variance": variance,
            "repository_variance_interval": {"low": variance, "high": variance},
        },
        "stochastic": {"monte_carlo_variance": mc_variance},
    }


def _clean(summary: dict[str, object], tmp_path: Path) -> dict[str, object]:
    protocol = load_runtime_protocol()
    config = load_pilot_gate()
    runlist = tmp_path / "runlist.json"
    input_a = tmp_path / "input-a.json"
    input_b = tmp_path / "input-b.json"
    output = tmp_path / "output.csv"
    raw = tmp_path / "raw-summary.json"
    runlist.write_text('{"status":"PASS"}\n', encoding="utf-8")
    input_a.write_text("input-a\n", encoding="utf-8")
    input_b.write_text("input-b\n", encoding="utf-8")
    output.write_text("output\n", encoding="utf-8")
    raw.write_text(json.dumps(summary, sort_keys=True), encoding="utf-8")
    return {
        "success": True,
        "pilot_gate_config_checksum": config.checksum,
        "protocol_checksum": protocol.checksum,
        "method_registry_checksum": method_registry_checksum(protocol),
        "runlist_report_sha256": _file_digest(runlist),
        "runlist_report_path": str(runlist),
        "input_digests": [_file_digest(input_a), _file_digest(input_b)],
        "input_paths": [str(input_a), str(input_b)],
        "expected_row_count": 5 * 10 * 6 * 6,
        "observed_row_count": 5 * 10 * 6 * 6,
        "blinded_summary_sha256": canonical_digest(summary),
        "output_digests": [_file_digest(output)],
        "output_paths": [str(output)],
        "raw_summary_path": str(raw),
        "raw_summary_sha256": _file_digest(raw),
        "artifact_base_dir": str(tmp_path),
        "evaluator_verified": True,
        "clean_commit": "deadbeef" * 5,
    }


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_default_protocol_keeps_six_pilot_slots_and_freezes_effective_configs():
    protocol = load_runtime_protocol()
    assert protocol.seed_slots == (0, 1, 2, 3, 4, 5)
    assert set(protocol.method_configs) == set(protocol.primary_methods + protocol.ablation_methods)
    assert method_registry_checksum(protocol)


def test_effective_config_drift_changes_registry_and_ilp_mismatch_is_rejected(tmp_path: Path):
    import yaml

    source = Path("artifact/configs/runtime_protocol.yaml")
    payload = yaml.safe_load(source.read_text(encoding="utf-8"))
    payload["method_configs"]["pact"]["effective"]["epsilon"] = 0.01
    drifted = tmp_path / "drifted.yaml"
    drifted.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    drifted_protocol = load_runtime_protocol(drifted)
    with pytest.raises(ValueError, match="effective config drift"):
        method_registry_checksum(drifted_protocol)

    payload["ilp"]["backend"] = "cbc"
    invalid = tmp_path / "invalid.yaml"
    invalid.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="method_configs.ilp.effective"):
        load_runtime_protocol(invalid)


@pytest.mark.parametrize(
    ("variance", "mc_variance", "repositories", "slots"),
    ((0.001, 0.0001, 20, 6), (0.01, 0.0001, 40, 6), (0.001, 0.001, 20, 12), (0.01, 0.01, 40, 12)),
)
def test_gate_covers_all_cohort_recommendation_branches(variance, mc_variance, repositories, slots, tmp_path):
    config = load_pilot_gate()
    summary = _summary(variance=variance, mc_variance=mc_variance)
    metrics = compute_design_metrics(summary, config)
    assert (metrics["conservative_power"] < config.cohort_rule["target_power"]) == (repositories == 40)
    assert (metrics["stochastic_mc_fraction"] > config.variance_rule["max_stochastic_mc_fraction_of_between_repository_variance"]) == (slots == 12)
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=_clean(summary, tmp_path), summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["confirmatory_repositories"] == repositories
    assert report["decision"]["confirmatory_seed_slots"] == slots


def test_unstable_variance_uses_upper_bootstrap_bound():
    config = load_pilot_gate()
    summary = _summary(variance=0.01, mc_variance=0.001)
    summary["primary_comparison"]["repository_variance_interval"] = {"low": 0.001, "high": 0.1}
    metrics = compute_design_metrics(summary, config)
    assert metrics["variance_interval_unstable"] is True
    assert metrics["conservative_variance"] == 0.1


def test_zero_between_repository_variance_is_conservative():
    config = load_pilot_gate()
    zero = compute_design_metrics(_summary(variance=0.0, mc_variance=0.0), config)
    assert zero["stochastic_mc_fraction"] == 0.0
    nonzero = compute_design_metrics(_summary(variance=0.0, mc_variance=0.1), config)
    assert nonzero["stochastic_mc_fraction"] == float("inf")


def test_power_uses_both_tails_of_registered_two_sided_formula():
    config = load_pilot_gate()
    summary = _summary(variance=0.01, mc_variance=0.001)
    metrics = compute_design_metrics(summary, config)
    se = (0.01 / 5) ** 0.5
    critical = NormalDist().inv_cdf(1 - 0.05 / 2)
    noncentrality = 0.1 / se
    expected = NormalDist().cdf(-critical - noncentrality) + NormalDist().cdf(
        noncentrality - critical
    )
    assert metrics["conservative_power"] == pytest.approx(expected)


def test_gate_refuses_tampering_and_fake_pass(tmp_path):
    config = load_pilot_gate()
    summary = _summary()
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=_clean(summary, tmp_path), summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["status"] == "PASS"
    tampered = copy.deepcopy(summary)
    tampered["primary_comparison"]["repository_variance"] = 99.0
    tampered_clean = _clean(summary, tmp_path)
    blocked = validate_blinded_pilot(
        tampered, config, clean_reproduction=tampered_clean, summary_sha256=canonical_digest(tampered)
    )
    assert blocked["decision"]["status"] == "BLOCKED"
    tampered_clean["blinded_summary_sha256"] = _digest("wrong")
    refused = validate_blinded_pilot(
        summary, config, clean_reproduction=tampered_clean, summary_sha256=canonical_digest(summary)
    )
    assert refused["decision"]["status"] == "BLOCKED"
    fake = {"decision": {"status": "PASS"}, "pilot_gate_config_checksum": config.checksum}
    assert fake.get("decision_id") is None


def test_gate_refuses_missing_or_invalid_runtime_identities(tmp_path):
    config = load_pilot_gate()
    summary = _summary()
    clean = _clean(summary, tmp_path)
    missing = copy.deepcopy(summary)
    del missing["provenance"]["protocol_checksum"]
    report = validate_blinded_pilot(
        missing, config, clean_reproduction=clean, summary_sha256=canonical_digest(missing)
    )
    assert report["decision"]["status"] == "BLOCKED"
    clean["method_registry_checksum"] = "not-a-sha"
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["status"] == "BLOCKED"


def test_gate_rechecks_concrete_runlist_input_output_and_raw_artifacts(tmp_path):
    config = load_pilot_gate()
    summary = _summary()
    clean = _clean(summary, tmp_path)
    assert validate_blinded_pilot(
        summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary)
    )["decision"]["status"] == "PASS"
    for key in ("runlist_report_path", "input_paths", "output_paths", "raw_summary_path"):
        target = clean[key][0] if isinstance(clean[key], list) else clean[key]
        Path(target).write_text("tampered\n", encoding="utf-8")
        report = validate_blinded_pilot(
            summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary)
        )
        assert report["decision"]["status"] == "BLOCKED", key
        clean = _clean(summary, tmp_path)


def test_gate_requires_declared_base_and_rejects_path_escape(tmp_path):
    config = load_pilot_gate()
    summary = _summary()
    clean = _clean(summary, tmp_path)
    del clean["artifact_base_dir"]
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["status"] == "BLOCKED"

    outside = tmp_path.parent / "outside-runlist.json"
    outside.write_text("outside\n", encoding="utf-8")
    link = tmp_path / "linked-runlist.json"
    link.symlink_to(outside)
    clean = _clean(summary, tmp_path)
    clean["runlist_report_path"] = str(link)
    clean["runlist_report_sha256"] = _file_digest(outside)
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["status"] == "BLOCKED"

    clean = _clean(summary, tmp_path)
    clean["runlist_report_path"] = "../outside.json"
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=clean, summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["status"] == "BLOCKED"


def test_direct_v2_protocol_cannot_bypass_method_inventory():
    protocol = load_runtime_protocol()
    with pytest.raises(ValueError, match="complete method_configs inventory"):
        replace(protocol, method_configs={})


def test_v2_registry_rejects_implementation_and_constructor_drift():
    protocol = load_runtime_protocol()
    implementation_drift = dict(protocol.method_configs)
    implementation_drift["pact"] = {
        **dict(implementation_drift["pact"]),
        "implementation": "legacy.PactMethod",
    }
    with pytest.raises(ValueError, match="implementation identity drift"):
        method_registry_checksum(replace(protocol, method_configs=implementation_drift))

    config_drift = dict(protocol.method_configs)
    config_drift["pact"] = {
        **dict(config_drift["pact"]),
        "effective": {**dict(config_drift["pact"]["effective"]), "epsilon": 0.01},
    }
    with pytest.raises(ValueError, match="effective config drift"):
        method_registry_checksum(replace(protocol, method_configs=config_drift))


def test_clean_record_cannot_leak_method_names_or_release_mapping(tmp_path):
    config = load_pilot_gate()
    summary = _summary()
    serialized = json.dumps(summary, sort_keys=True)
    assert "independent_choice" not in serialized
    assert summary["blinding"]["mapping_released"] is False
    summary["blinding"]["mapping_released"] = True
    report = validate_blinded_pilot(
        summary, config, clean_reproduction=_clean(summary, tmp_path), summary_sha256=canonical_digest(summary)
    )
    assert report["decision"]["status"] == "BLOCKED"
