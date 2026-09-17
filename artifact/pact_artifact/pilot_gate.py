"""Registered configuration and validation helpers for the statistical pilot gate."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml


DEFAULT_PILOT_GATE_PATH = (
    Path(__file__).resolve().parents[2] / "artifact" / "configs" / "pilot_gate.yaml"
)


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a mapping")
    return value


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class PilotGateConfig:
    schema_version: str
    gate_rule_version: str
    protocol_version: str
    required_evidence_class: str
    min_pilot_repositories: int
    cohort_rule: Mapping[str, Any]
    variance_rule: Mapping[str, Any]
    blinding: Mapping[str, Any]
    clean_reproduction: Mapping[str, Any]
    checksum: str

def validate_blinded_pilot(
    summary: Mapping[str, Any],
    config: PilotGateConfig,
    *,
    conservative_power: float | None = None,
    stochastic_mc_fraction: float | None = None,
    clean_reproduction: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a blinded pilot and freeze the registered cohort decision inputs."""

    failures: list[str] = []
    if summary.get("schema_version") != "pilot-blinded-summary-v1":
        failures.append("invalid blinded summary schema")
    if summary.get("blinded") is not True:
        failures.append("summary is not blinded")
    if summary.get("evidence_classes") != [config.required_evidence_class]:
        failures.append("summary evidence class is not the registered pilot class")
    pilot_gate = summary.get("pilot_gate")
    if not isinstance(pilot_gate, Mapping) or pilot_gate.get("config_checksum") != config.checksum:
        failures.append("pilot gate config checksum is missing or mismatched")
    bootstrap = summary.get("bootstrap")
    variance_rule = config.variance_rule
    if not isinstance(bootstrap, Mapping):
        failures.append("pre-unblind bootstrap record is missing")
    else:
        expected_bootstrap = {
            "samples": variance_rule["bootstrap_samples"],
            "seed": variance_rule["bootstrap_seed"],
            "interval": variance_rule["confidence_level"],
        }
        for key, expected in expected_bootstrap.items():
            if bootstrap.get(key) != expected:
                failures.append(f"bootstrap {key} does not match registration")
    primary = summary.get("primary_comparison")
    if not isinstance(primary, Mapping):
        failures.append("primary blinded comparison is missing")
    else:
        if int(primary.get("repository_count", 0)) < config.min_pilot_repositories:
            failures.append(
                f"pilot has fewer than {config.min_pilot_repositories} repositories"
            )
        if primary.get("repository_variance") is None:
            failures.append("pre-unblind repository variance is missing")
    blinding = summary.get("blinding")
    if not isinstance(blinding, Mapping) or blinding.get("mapping_released") is not False:
        failures.append("blinding mapping was released before the decision")
    elif blinding.get("algorithm") != "aggregate-only-no-method-labels-v1":
        failures.append("pilot summary does not use aggregate-only blinding")
    if clean_reproduction is None:
        failures.append("clean-environment reproduction record is missing")
    else:
        if clean_reproduction.get("success") is not True:
            failures.append("clean-environment reproduction did not succeed")
        if clean_reproduction.get("pilot_gate_config_checksum") != config.checksum:
            failures.append("clean reproduction is bound to a different pilot config")

    decision: dict[str, Any] = {"status": "BLOCKED", "reason": "; ".join(failures)}
    if not failures:
        cohort = config.cohort_rule
        if conservative_power is None or stochastic_mc_fraction is None:
            decision = {
                "status": "BLOCKED",
                "reason": "pre-registered power and stochastic MC error inputs are required",
            }
        else:
            if not math.isfinite(float(conservative_power)) or not 0.0 <= float(conservative_power) <= 1.0:
                raise ValueError("conservative_power must be finite and in [0, 1]")
            if not math.isfinite(float(stochastic_mc_fraction)) or float(stochastic_mc_fraction) < 0.0:
                raise ValueError("stochastic_mc_fraction must be finite and non-negative")
            expanded = float(conservative_power) < float(cohort["target_power"])
            more_seeds = float(stochastic_mc_fraction) > float(
                variance_rule["max_stochastic_mc_fraction_of_between_repository_variance"]
            )
            decision = {
                "status": "PASS",
                "confirmatory_repositories": (
                    cohort["expanded_confirmatory_repositories"]
                    if expanded
                    else cohort["initial_confirmatory_repositories"]
                ),
                "confirmatory_seed_slots": (
                    cohort["expanded_seed_slots"] if more_seeds else cohort["initial_seed_slots"]
                ),
                "expanded_for_power": expanded,
                "expanded_for_stochastic_error": more_seeds,
            }
    return {
        "schema_version": "pilot-gate-report-v1",
        "decision": decision,
        "pilot_gate_config_checksum": config.checksum,
        "gate_rule_version": config.gate_rule_version,
        "repository_count": (
            summary.get("primary_comparison", {}).get("repository_count")
            if isinstance(summary.get("primary_comparison"), Mapping)
            else None
        ),
        "variance_recorded_before_unblind": not failures
        and isinstance(primary, Mapping)
        and primary.get("repository_variance") is not None,
        "clean_reproduction_verified": not any(
            failure.startswith("clean-environment") or failure.startswith("clean reproduction")
            for failure in failures
        ),
    }


def load_pilot_gate(path: str | Path = DEFAULT_PILOT_GATE_PATH) -> PilotGateConfig:
    source = Path(path)
    try:
        payload = yaml.safe_load(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"cannot read pilot gate config at {source}") from error
    root = _mapping(payload, "pilot gate config")
    required = {
        "schema_version",
        "gate_rule_version",
        "protocol_version",
        "required_evidence_class",
        "min_pilot_repositories",
        "cohort_rule",
        "variance_rule",
        "blinding",
        "clean_reproduction",
    }
    missing = sorted(required - set(root))
    unknown = sorted(set(root) - required)
    if missing or unknown:
        raise ValueError(f"pilot gate config keys invalid: missing={missing}, unknown={unknown}")
    for key in ("schema_version", "gate_rule_version", "protocol_version", "required_evidence_class"):
        if not isinstance(root[key], str) or not root[key].strip():
            raise ValueError(f"{key} must be a non-empty string")
    cohort_rule = dict(_mapping(root["cohort_rule"], "cohort_rule"))
    variance_rule = dict(_mapping(root["variance_rule"], "variance_rule"))
    blinding = dict(_mapping(root["blinding"], "blinding"))
    clean_reproduction = dict(_mapping(root["clean_reproduction"], "clean_reproduction"))
    _positive_int(root["min_pilot_repositories"], "min_pilot_repositories")
    _positive_int(cohort_rule.get("initial_confirmatory_repositories"), "cohort_rule.initial_confirmatory_repositories")
    _positive_int(cohort_rule.get("expanded_confirmatory_repositories"), "cohort_rule.expanded_confirmatory_repositories")
    _positive_int(cohort_rule.get("initial_seed_slots"), "cohort_rule.initial_seed_slots")
    _positive_int(cohort_rule.get("expanded_seed_slots"), "cohort_rule.expanded_seed_slots")
    _positive_int(variance_rule.get("bootstrap_samples"), "variance_rule.bootstrap_samples")
    if blinding != {"mode": "aggregate_only_no_method_labels"}:
        raise ValueError("blinding must select aggregate_only_no_method_labels")
    if not isinstance(clean_reproduction.get("command"), str) or not clean_reproduction["command"].strip():
        raise ValueError("clean_reproduction.command must be a non-empty string")
    canonical = json.dumps(root, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    checksum = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return PilotGateConfig(
        schema_version=root["schema_version"],
        gate_rule_version=root["gate_rule_version"],
        protocol_version=root["protocol_version"],
        required_evidence_class=root["required_evidence_class"],
        min_pilot_repositories=root["min_pilot_repositories"],
        cohort_rule=cohort_rule,
        variance_rule=variance_rule,
        blinding=blinding,
        clean_reproduction=clean_reproduction,
        checksum=checksum,
    )
