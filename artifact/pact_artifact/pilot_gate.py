"""Checksum-bound, method-blinded statistical pilot gate."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import NormalDist
from typing import Any, Mapping

import yaml


DEFAULT_PILOT_GATE_PATH = (
    Path(__file__).resolve().parents[2] / "artifact" / "configs" / "pilot_gate.yaml"
)
_SHA256_LENGTH = 64


def canonical_digest(value: Any) -> str:
    """Hash an artifact's canonical JSON representation."""

    canonical = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a mapping")
    return value


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _finite_nonnegative(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite non-negative number")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    return result


def _sha256(value: Any, name: str) -> str:
    if not isinstance(value, str) or len(value) != _SHA256_LENGTH:
        raise ValueError(f"{name} must be a SHA-256 digest")
    try:
        int(value, 16)
    except ValueError as error:
        raise ValueError(f"{name} must be a SHA-256 digest") from error
    return value


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact_path(value: Any, name: str, base_dir: Path | None) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty artifact path")
    if base_dir is None:
        raise ValueError("artifact_base_dir is required for bound artifacts")
    root = base_dir.resolve()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("artifact_base_dir must be an existing absolute directory")
    path = Path(value)
    resolved = (root / path).resolve() if not path.is_absolute() else path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError(f"{name} escapes artifact_base_dir") from error
    return resolved


def verify_bound_artifacts(
    clean: Mapping[str, Any], *, base_dir: str | Path | None = None
) -> list[str]:
    """Verify every concrete file named by a clean-reproduction record."""

    failures: list[str] = []
    root = Path(base_dir).resolve() if base_dir is not None else None
    if base_dir is None:
        return ["artifact_base_dir is required for clean reproduction"]
    if not Path(base_dir).is_absolute() or not Path(base_dir).is_dir():
        return ["artifact_base_dir must be an existing absolute directory"]
    try:
        runlist = _artifact_path(clean.get("runlist_report_path"), "runlist_report_path", root)
        if _file_sha256(runlist) != clean.get("runlist_report_sha256"):
            failures.append("runlist report digest does not match concrete artifact")
    except (OSError, TypeError, ValueError) as error:
        failures.append(f"runlist report artifact is invalid: {error}")
    for kind in ("input", "output"):
        paths = clean.get(f"{kind}_paths")
        digests = clean.get(f"{kind}_digests")
        if not isinstance(paths, list) or not isinstance(digests, list) or len(paths) != len(digests):
            failures.append(f"{kind} artifact paths/digests are not aligned")
            continue
        for index, (path_value, digest) in enumerate(zip(paths, digests, strict=True)):
            try:
                path = _artifact_path(path_value, f"{kind}_paths[{index}]", root)
                _sha256(digest, f"{kind}_digests[{index}]")
                if _file_sha256(path) != digest:
                    failures.append(f"{kind} artifact digest mismatch at index {index}")
            except (OSError, TypeError, ValueError) as error:
                failures.append(f"{kind} artifact {index} is invalid: {error}")
    try:
        raw_path = _artifact_path(clean.get("raw_summary_path"), "raw_summary_path", root)
        _sha256(clean.get("raw_summary_sha256"), "raw_summary_sha256")
        if _file_sha256(raw_path) != clean.get("raw_summary_sha256"):
            failures.append("raw summary digest does not match concrete artifact")
    except (OSError, TypeError, ValueError) as error:
        failures.append(f"raw summary artifact is invalid: {error}")
    return failures


@dataclass(frozen=True)
class PilotGateConfig:
    schema_version: str
    gate_rule_version: str
    protocol_version: str
    required_evidence_class: str
    min_pilot_repositories: int
    cohort_rule: Mapping[str, Any]
    variance_rule: Mapping[str, Any]
    design_metrics: Mapping[str, Any]
    blinding: Mapping[str, Any]
    clean_reproduction: Mapping[str, Any]
    checksum: str

    @property
    def commitment(self) -> str:
        value = self.blinding["commitment"]
        if not isinstance(value, str) or not value.strip():
            raise ValueError("blinding.commitment must be a non-empty string")
        return value


def _summary_variance_interval(primary: Mapping[str, Any], estimate: float) -> tuple[float, float]:
    interval = primary.get("repository_variance_interval")
    if interval is None:
        interval = primary.get("variance_interval")
    if interval is None:
        return estimate, estimate
    interval = _mapping(interval, "primary_comparison.repository_variance_interval")
    low = _finite_nonnegative(interval.get("low"), "repository variance interval low")
    high = _finite_nonnegative(interval.get("high"), "repository variance interval high")
    if high < low:
        raise ValueError("repository variance interval high is below low")
    return low, high


def _stochastic_variance(summary: Mapping[str, Any]) -> float:
    stochastic = summary.get("stochastic")
    if isinstance(stochastic, Mapping) and "monte_carlo_variance" in stochastic:
        return _finite_nonnegative(
            stochastic["monte_carlo_variance"], "stochastic.monte_carlo_variance"
        )
    primary = summary.get("primary_comparison")
    if isinstance(primary, Mapping) and "stochastic_mc_variance" in primary:
        return _finite_nonnegative(
            primary["stochastic_mc_variance"],
            "primary_comparison.stochastic_mc_variance",
        )
    if "stochastic_mc_variance" in summary:
        return _finite_nonnegative(
            summary["stochastic_mc_variance"], "stochastic_mc_variance"
        )
    raise ValueError("blinded summary is missing registered stochastic MC variance")


def compute_design_metrics(
    summary: Mapping[str, Any], config: PilotGateConfig
) -> dict[str, Any]:
    """Compute registered design metrics from blinded repository-level evidence."""

    primary = _mapping(summary.get("primary_comparison"), "primary_comparison")
    repository_count = _positive_int(
        primary.get("repository_count"), "primary_comparison.repository_count"
    )
    if repository_count < config.min_pilot_repositories:
        raise ValueError(
            f"pilot has fewer than {config.min_pilot_repositories} repositories"
        )
    variance = _finite_nonnegative(
        primary.get("repository_variance"), "primary_comparison.repository_variance"
    )
    lower, upper = _summary_variance_interval(primary, variance)
    unstable = lower <= 0 or (lower > 0 and upper / lower > 2.0)
    conservative_variance = upper if unstable else variance
    effect = _finite_nonnegative(
        config.cohort_rule["target_effect"], "cohort_rule.target_effect"
    )
    alpha = float(config.cohort_rule["alpha"])
    target_power = float(config.cohort_rule["target_power"])
    standard_error = math.sqrt(conservative_variance / repository_count)
    if standard_error == 0:
        conservative_power = 1.0 if effect > 0 else 0.0
    else:
        critical = NormalDist().inv_cdf(1.0 - alpha / 2.0)
        noncentrality = effect / standard_error
        normal = NormalDist()
        conservative_power = normal.cdf(-critical - noncentrality) + normal.cdf(
            noncentrality - critical
        )
    conservative_power = min(1.0, max(0.0, conservative_power))

    mc_variance = _stochastic_variance(summary)
    if conservative_variance == 0:
        mc_fraction = 0.0 if mc_variance == 0 else math.inf
    else:
        mc_fraction = mc_variance / conservative_variance
    return {
        "repository_count": repository_count,
        "target_effect": effect,
        "alpha": alpha,
        "target_power": target_power,
        "repository_variance": variance,
        "repository_variance_interval": {"low": lower, "high": upper},
        "conservative_variance": conservative_variance,
        "variance_interval_unstable": unstable,
        "conservative_power": conservative_power,
        "stochastic_mc_variance": mc_variance,
        "stochastic_mc_fraction": mc_fraction,
        "formula": config.design_metrics["power_formula"],
        "variance_rule": config.variance_rule["unstable_interval_rule"],
        "mc_zero_denominator_rule": config.variance_rule["zero_between_repository_variance_rule"],
        "is_design_metric": True,
    }


def _clean_record_failures(
    summary: Mapping[str, Any],
    config: PilotGateConfig,
    clean: Mapping[str, Any],
    *,
    summary_sha256: str | None,
) -> list[str]:
    failures: list[str] = []
    required = (
        "protocol_checksum",
        "method_registry_checksum",
        "runlist_report_sha256",
        "input_digests",
        "expected_row_count",
        "observed_row_count",
        "blinded_summary_sha256",
        "output_digests",
        "evaluator_verified",
        "clean_commit",
        "runlist_report_path",
        "input_paths",
        "output_paths",
        "raw_summary_path",
        "raw_summary_sha256",
        "artifact_base_dir",
    )
    missing = [key for key in required if key not in clean]
    if missing:
        failures.append(f"clean reproduction binding is incomplete: {missing}")
    if clean.get("success") is not True:
        failures.append("clean-environment reproduction did not succeed")
    if clean.get("pilot_gate_config_checksum") != config.checksum:
        failures.append("clean reproduction is bound to a different pilot config")
    provenance = _mapping(summary.get("provenance"), "summary.provenance")
    for key in ("protocol_checksum", "method_registry_checksum"):
        if clean.get(key) != provenance.get(key):
            failures.append(f"clean reproduction {key} does not match summary")
    try:
        _sha256(clean.get("runlist_report_sha256"), "runlist_report_sha256")
        _sha256(clean.get("blinded_summary_sha256"), "blinded_summary_sha256")
        _sha256(clean.get("protocol_checksum"), "protocol_checksum")
        _sha256(clean.get("method_registry_checksum"), "method_registry_checksum")
    except ValueError as error:
        failures.append(str(error))
    if summary_sha256 is not None:
        expected_summary_digests = {summary_sha256, canonical_digest(summary)}
        if clean.get("blinded_summary_sha256") not in expected_summary_digests:
            failures.append("clean reproduction summary digest does not match blinded summary")
    if not isinstance(clean.get("input_digests"), list) or not clean["input_digests"]:
        failures.append("clean reproduction input digests are missing")
    else:
        for index, digest in enumerate(clean["input_digests"]):
            try:
                _sha256(digest, f"input_digests[{index}]")
            except ValueError as error:
                failures.append(str(error))
    if not isinstance(clean.get("output_digests"), list) or not clean["output_digests"]:
        failures.append("clean reproduction output digests are missing")
    else:
        for index, digest in enumerate(clean["output_digests"]):
            try:
                _sha256(digest, f"output_digests[{index}]")
            except ValueError as error:
                failures.append(str(error))
    failures.extend(verify_bound_artifacts(clean, base_dir=clean.get("artifact_base_dir")))
    if clean.get("evaluator_verified") is not True:
        failures.append("clean reproduction evaluator verification is missing")
    if not isinstance(clean.get("clean_commit"), str) or not clean["clean_commit"].strip():
        failures.append("clean reproduction commit identity is missing")
    try:
        expected_count = _positive_int(clean.get("expected_row_count"), "expected_row_count")
        observed_count = _positive_int(clean.get("observed_row_count"), "observed_row_count")
        if expected_count != observed_count:
            failures.append("clean reproduction row counts differ")
    except ValueError as error:
        failures.append(str(error))
    return failures


def validate_blinded_pilot(
    summary: Mapping[str, Any],
    config: PilotGateConfig,
    *,
    clean_reproduction: Mapping[str, Any] | None = None,
    summary_sha256: str | None = None,
) -> dict[str, Any]:
    """Validate evidence and return an immutable decision payload."""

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
    provenance = summary.get("provenance")
    if not isinstance(provenance, Mapping):
        failures.append("blinded summary provenance is missing")
    else:
        if provenance.get("protocol_version") != config.protocol_version:
            failures.append("summary protocol version is not registered")
        for key in ("protocol_checksum", "method_registry_checksum"):
            try:
                _sha256(provenance.get(key), f"summary provenance {key}")
            except ValueError as error:
                failures.append(str(error))
    bootstrap = summary.get("bootstrap")
    expected_bootstrap = {
        "samples": config.variance_rule["bootstrap_samples"],
        "seed": config.variance_rule["bootstrap_seed"],
        "interval": config.variance_rule["confidence_level"],
    }
    if not isinstance(bootstrap, Mapping):
        failures.append("pre-unblind bootstrap record is missing")
    else:
        for key, expected in expected_bootstrap.items():
            if bootstrap.get(key) != expected:
                failures.append(f"bootstrap {key} does not match registration")
    blinding = summary.get("blinding")
    if not isinstance(blinding, Mapping) or blinding.get("mapping_released") is not False:
        failures.append("blinding mapping was released before the decision")
    metrics: dict[str, Any] | None = None
    try:
        metrics = compute_design_metrics(summary, config)
    except (TypeError, ValueError, KeyError, ZeroDivisionError) as error:
        failures.append(f"design metrics are invalid: {error}")
    if clean_reproduction is None:
        failures.append("clean-environment reproduction record is missing")
    else:
        try:
            failures.extend(
                _clean_record_failures(
                    summary, config, clean_reproduction, summary_sha256=summary_sha256
                )
            )
        except (TypeError, ValueError, KeyError) as error:
            failures.append(f"clean reproduction binding is invalid: {error}")

    if failures or metrics is None:
        decision: dict[str, Any] = {"status": "BLOCKED", "reason": "; ".join(failures)}
    else:
        expanded_power = metrics["conservative_power"] < float(config.cohort_rule["target_power"])
        expanded_mc = metrics["stochastic_mc_fraction"] > float(
            config.variance_rule["max_stochastic_mc_fraction_of_between_repository_variance"]
        )
        decision = {
            "status": "PASS",
            "confirmatory_repositories": (
                config.cohort_rule["expanded_confirmatory_repositories"]
                if expanded_power
                else config.cohort_rule["initial_confirmatory_repositories"]
            ),
            "confirmatory_seed_slots": (
                config.cohort_rule["expanded_seed_slots"] if expanded_mc else config.cohort_rule["initial_seed_slots"]
            ),
            "expanded_for_power": expanded_power,
            "expanded_for_stochastic_error": expanded_mc,
            "recommendation_scope": "post_pilot_confirmatory_protocol_freeze",
            "pilot_runtime_seed_slots": config.cohort_rule["initial_seed_slots"],
        }
    binding = {
        "pilot_gate_config_checksum": config.checksum,
        "protocol_checksum": provenance.get("protocol_checksum") if isinstance(provenance, Mapping) else None,
        "method_registry_checksum": provenance.get("method_registry_checksum") if isinstance(provenance, Mapping) else None,
        "summary_sha256": summary_sha256 or canonical_digest(summary),
        "clean_reproduction": dict(clean_reproduction) if clean_reproduction is not None else None,
    }
    decision_id = canonical_digest({"decision": decision, "binding": binding})
    return {
        "schema_version": "pilot-gate-report-v2",
        "decision": decision,
        "decision_id": decision_id,
        "pilot_gate_config_checksum": config.checksum,
        "gate_rule_version": config.gate_rule_version,
        "design_metrics": metrics,
        "binding": binding,
        "repository_count": metrics.get("repository_count") if metrics else None,
        "variance_recorded_before_unblind": metrics is not None and not failures,
        "clean_reproduction_verified": metrics is not None and not failures,
    }


def load_pilot_gate(path: str | Path = DEFAULT_PILOT_GATE_PATH) -> PilotGateConfig:
    source = Path(path)
    try:
        payload = yaml.safe_load(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"cannot read pilot gate config at {source}") from error
    root = _mapping(payload, "pilot gate config")
    required = {
        "schema_version", "gate_rule_version", "protocol_version",
        "required_evidence_class", "min_pilot_repositories", "cohort_rule",
        "variance_rule", "design_metrics", "blinding", "clean_reproduction",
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
    design_metrics = dict(_mapping(root["design_metrics"], "design_metrics"))
    blinding = dict(_mapping(root["blinding"], "blinding"))
    clean_reproduction = dict(_mapping(root["clean_reproduction"], "clean_reproduction"))
    _positive_int(root["min_pilot_repositories"], "min_pilot_repositories")
    for key in ("initial_confirmatory_repositories", "expanded_confirmatory_repositories"):
        _positive_int(cohort_rule.get(key), f"cohort_rule.{key}")
    if cohort_rule.get("initial_seed_slots") != 6 or cohort_rule.get("expanded_seed_slots") != 12:
        raise ValueError("cohort seed recommendations must be exactly 6 and 12")
    _finite_nonnegative(cohort_rule.get("target_effect"), "cohort_rule.target_effect")
    target_power = _finite_nonnegative(cohort_rule.get("target_power"), "cohort_rule.target_power")
    alpha = _finite_nonnegative(cohort_rule.get("alpha"), "cohort_rule.alpha")
    if not 0 < target_power < 1 or not 0 < alpha < 1:
        raise ValueError("target_power and alpha must be between zero and one")
    _positive_int(variance_rule.get("bootstrap_samples"), "variance_rule.bootstrap_samples")
    if variance_rule.get("bootstrap_seed") != 2027:
        raise ValueError("bootstrap_seed must equal registered value 2027")
    if variance_rule.get("confidence_level") != 0.95:
        raise ValueError("confidence_level must equal registered value 0.95")
    if not isinstance(design_metrics.get("power_formula"), str) or not design_metrics["power_formula"].strip():
        raise ValueError("design_metrics.power_formula must be registered")
    if not isinstance(blinding.get("commitment"), str) or not blinding["commitment"].strip():
        raise ValueError("blinding.commitment must be a non-empty string")
    if not isinstance(clean_reproduction.get("command"), str) or not clean_reproduction["command"].strip():
        raise ValueError("clean_reproduction.command must be a non-empty string")
    if "--conservative-power" in clean_reproduction["command"] or "--stochastic-mc-fraction" in clean_reproduction["command"]:
        raise ValueError("clean reproduction command must not accept decision floats")
    canonical = json.dumps(root, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    checksum = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return PilotGateConfig(
        schema_version=root["schema_version"], gate_rule_version=root["gate_rule_version"],
        protocol_version=root["protocol_version"], required_evidence_class=root["required_evidence_class"],
        min_pilot_repositories=root["min_pilot_repositories"], cohort_rule=cohort_rule,
        variance_rule=variance_rule, design_metrics=design_metrics, blinding=blinding,
        clean_reproduction=clean_reproduction, checksum=checksum,
    )
