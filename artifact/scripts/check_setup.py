"""Preflight a teammate machine before assigning confirmatory run cells."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination import (  # noqa: E402
    ABLATION_METHODS,
    PRIMARY_METHODS,
    RQ3_METHODS,
    load_parameters,
)
from pact_artifact.coordination.methods.ilp import (  # noqa: E402
    approved_solver_identity,
    measured_solver_identity,
    solver_identity_checksum,
    validate_solver_protocol,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    load_runtime_protocol,
    method_registry_checksum,
)
from pact_artifact.coordination.workload import (  # noqa: E402
    EpisodeManifest,
    resolve_manifest_path,
)
from pact_artifact.pilot_gate import (  # noqa: E402
    canonical_digest,
    load_pilot_gate,
    validate_blinded_pilot,
    verify_bound_artifacts,
)
from pact_artifact.data.benchmark.concurrent_swe.package_release import (  # noqa: E402
    validate_package_closure,
    validate_external_candidate_release,
)
from pact_artifact.data.benchmark.concurrent_swe.release_paths import (  # noqa: E402
    canonical_candidate_path,
    CURRENT_CANDIDATE_RELEASE_TARGET,
)


# This is the canonical checksum of the checked-in runtime protocol.  A YAML
# map may be transported with different formatting or line endings, but a
# changed effective control must not silently become a new production protocol.
EXPECTED_PROTOCOL_CHECKSUM = "d0607685240ffd4af5a778b044582ab74d416479608f55ec2f9c4a804b19cc72"
EXPECTED_PARAMETERS_FILE_CHECKSUM = "30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6"


def _error_message(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def _parameters_match_protocol(protocol: Any, parameters: Any) -> None:
    if parameters.file_checksum != EXPECTED_PARAMETERS_FILE_CHECKSUM:
        raise ValueError(
            "parameters binding mismatch: parameters file checksum does not match "
            "the checked-in parameters.yaml"
        )
    if parameters.gamma != protocol.primary_gamma:
        raise ValueError(
            "parameters binding mismatch: parameters.yaml primary gamma does not "
            "match the RuntimeProtocol"
        )
    if parameters.gamma_sweep != protocol.gamma_sweep:
        raise ValueError(
            "parameters binding mismatch: parameters.yaml gamma sweep does not "
            "match the RuntimeProtocol"
        )


def _solver_report(protocol: Any, *, require_solver: bool) -> tuple[dict[str, Any], list[str]]:
    backend = str(protocol.ilp["backend"])
    approved = dict(approved_solver_identity(backend))
    report: dict[str, Any] = {
        "backend": backend,
        "pulp_importable": False,
        "solver_available": False,
        "cbc_available": False,
        "highs_available": False,
        "approved_identity": approved,
        "approved_identity_checksum": solver_identity_checksum(
            approved
        ),
        "measured_identity": None,
        "measured_identity_checksum": "ERROR",
        "identity_status": "not_requested" if not require_solver else "fail",
    }
    errors: list[str] = []
    if not require_solver:
        return report, errors

    try:
        import pulp

        report["pulp_importable"] = True
        if backend == "cbc":
            report["cbc_available"] = bool(pulp.PULP_CBC_CMD(msg=False).available())
            report["solver_available"] = report["cbc_available"]
        elif backend == "highs":
            report["highs_available"] = bool(pulp.HiGHS(msg=False).available())
            report["solver_available"] = report["highs_available"]
        else:
            raise ValueError(f"unsupported solver backend: {backend!r}")
    except (ImportError, OSError, RuntimeError) as error:
        report["identity_error"] = _error_message(error)
        errors.append(f"solver identity: {report['identity_error']}")
        return report, errors

    try:
        measured = dict(measured_solver_identity(backend))
        report["measured_identity"] = measured
        report["measured_identity_checksum"] = solver_identity_checksum(measured)
        validate_solver_protocol(protocol, measured)
    except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
        report["identity_error"] = _error_message(error)
        errors.append(f"solver identity: {report['identity_error']}")
        return report, errors

    if not report["solver_available"]:
        report["identity_error"] = f"{backend} executable/API is unavailable"
        errors.append(f"solver identity: {report['identity_error']}")
        return report, errors

    report["identity_status"] = "pass"
    return report, errors


def _validate_confirmatory_gate(
    path: str | None,
    config_path: str,
    protocol: Any,
    summary_path: str | None,
) -> None:
    if not path:
        raise ValueError("confirmatory execution requires --pilot-gate-report")
    if not summary_path:
        raise ValueError("confirmatory execution requires --pilot-summary")
    config = load_pilot_gate(config_path)
    try:
        report = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read pilot gate report at {path}") from error
    if not isinstance(report, dict):
        raise ValueError("pilot gate report must be a JSON object")
    if report.get("schema_version") != "pilot-gate-report-v2":
        raise ValueError("pilot gate report schema is not the registered immutable schema")
    decision = report.get("decision")
    if not isinstance(decision, dict) or decision.get("status") != "PASS":
        raise ValueError("confirmatory execution requires a frozen pilot gate PASS")
    if report.get("pilot_gate_config_checksum") != config.checksum:
        raise ValueError("pilot gate report does not match the registered config")
    if report.get("variance_recorded_before_unblind") is not True:
        raise ValueError("pilot gate variance was not recorded before unblinding")
    if report.get("clean_reproduction_verified") is not True:
        raise ValueError("pilot gate clean reproduction was not verified")
    binding = report.get("binding")
    if not isinstance(binding, dict):
        raise ValueError("pilot gate report provenance binding is missing")
    if binding.get("protocol_checksum") != protocol.checksum:
        raise ValueError("pilot gate report is bound to a different runtime protocol")
    if binding.get("method_registry_checksum") != method_registry_checksum(protocol):
        raise ValueError("pilot gate report is bound to a different method registry")
    summary_sha256 = binding.get("summary_sha256")
    if not isinstance(summary_sha256, str) or len(summary_sha256) != 64:
        raise ValueError("pilot gate report summary digest is missing")
    clean = binding.get("clean_reproduction")
    if not isinstance(clean, dict):
        raise ValueError("pilot gate clean reproduction binding is missing")
    if clean.get("success") is not True or clean.get("evaluator_verified") is not True:
        raise ValueError("pilot gate clean reproduction is not verified")
    if clean.get("pilot_gate_config_checksum") != config.checksum:
        raise ValueError("pilot gate clean reproduction uses a different config")
    if clean.get("protocol_checksum") != protocol.checksum:
        raise ValueError("pilot gate clean reproduction uses a different protocol")
    if clean.get("method_registry_checksum") != method_registry_checksum(protocol):
        raise ValueError("pilot gate clean reproduction uses a different method registry")
    if clean.get("blinded_summary_sha256") != summary_sha256:
        raise ValueError("pilot gate clean reproduction summary digest does not match gate binding")
    try:
        summary_bytes = Path(summary_path).read_bytes()
        summary = json.loads(summary_bytes)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("cannot read blinded pilot summary artifact") from error
    if not isinstance(summary, dict):
        raise ValueError("blinded pilot summary artifact must be a JSON object")
    actual_summary_sha256 = hashlib.sha256(summary_bytes).hexdigest()
    if summary_sha256 != actual_summary_sha256:
        raise ValueError(
            "pilot gate summary digest does not match the supplied blinded summary artifact"
        )
    recomputed = validate_blinded_pilot(
        summary,
        config,
        clean_reproduction=clean,
        summary_sha256=actual_summary_sha256,
    )
    if recomputed != report:
        raise ValueError("pilot gate report does not match shared blinded-pilot validation")
    metrics = report.get("design_metrics")
    if not isinstance(metrics, dict) or metrics.get("is_design_metric") is not True:
        raise ValueError("pilot gate design metrics are missing or invalid")
    for key in ("repository_count", "conservative_power", "stochastic_mc_fraction"):
        if key not in metrics:
            raise ValueError(f"pilot gate design metric is missing: {key}")
    if decision.get("confirmatory_repositories") not in {
        config.cohort_rule["initial_confirmatory_repositories"],
        config.cohort_rule["expanded_confirmatory_repositories"],
    }:
        raise ValueError("pilot gate confirmatory repository cohort is not registered")
    if decision.get("confirmatory_seed_slots") not in {
        config.cohort_rule["initial_seed_slots"],
        config.cohort_rule["expanded_seed_slots"],
    }:
        raise ValueError("pilot gate confirmatory seed selection is not registered")
    if decision.get("pilot_runtime_seed_slots") != config.cohort_rule["initial_seed_slots"]:
        raise ValueError("pilot gate pilot seed selection is not registered")
    try:
        decision_id = report.get("decision_id")
        expected_decision_id = canonical_digest({"decision": decision, "binding": binding})
    except (TypeError, ValueError) as error:
        raise ValueError("pilot gate decision binding is invalid") from error
    if decision_id != expected_decision_id:
        raise ValueError("pilot gate decision ID does not match its binding")
    artifact_failures = verify_bound_artifacts(
        clean,
        base_dir=clean.get("artifact_base_dir"),
    )
    if artifact_failures:
        raise ValueError("pilot gate bound artifacts failed verification: " + "; ".join(artifact_failures))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--protocol",
        required=True,
        help="explicit RuntimeProtocol YAML used for this production preflight",
    )
    parser.add_argument("--manifest", action="append", default=[])
    parser.add_argument(
        "--manifest-list",
        action="append",
        default=[],
        help="UTF-8 file containing one manifest path per line; blank/# lines ignored",
    )
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--require-solver", action="store_true")
    parser.add_argument(
        "--allow-pilot",
        action="store_true",
        help="allow preflighting non-confirmatory manifests labelled evidence_class=pilot",
    )
    parser.add_argument(
        "--pilot-gate-report",
        help="frozen PASS report required for confirmatory execution",
    )
    parser.add_argument(
        "--pilot-summary",
        help="blinded pilot summary artifact bound by the frozen gate report",
    )
    parser.add_argument(
        "--pilot-config",
        default="artifact/configs/pilot_gate.yaml",
    )
    parser.add_argument(
        "--package-manifest",
        help=(
            "benchmark handoff package_manifest.json; validates the external "
            "candidate release before consuming a runlist"
        ),
    )
    args = parser.parse_args(argv)

    for list_path in args.manifest_list:
        source = Path(list_path).resolve()
        for raw in source.read_text(encoding="utf-8").splitlines():
            path = raw.strip()
            if path and not path.startswith("#"):
                args.manifest.append(
                    str(resolve_manifest_path(path, base_dir=source.parent))
                )

    has_candidate_manifest = any(
        canonical_candidate_path(str(path).replace("\\", "/")).startswith(
            CURRENT_CANDIDATE_RELEASE_TARGET + "/"
        )
        for path in args.manifest
    )

    errors: list[str] = []
    if has_candidate_manifest and not args.package_manifest:
        errors.append(
            "external candidate release: candidate manifests require "
            "--package-manifest so the mounted 9,261-file release is verified"
        )
    candidate_release = None
    if args.package_manifest:
        try:
            validate_package_closure(args.package_manifest)
            candidate_release = validate_external_candidate_release(
                args.package_manifest,
                repo_root=REPO_ROOT,
                requested_manifests=args.manifest,
            )
        except (FileNotFoundError, OSError, TypeError, ValueError) as error:
            errors.append(f"external candidate release: {_error_message(error)}")
    protocol = None
    parameters = None
    try:
        protocol = load_runtime_protocol(args.protocol)
    except (OSError, TypeError, ValueError) as error:
        errors.append(f"protocol: {_error_message(error)}")

    if protocol is not None:
        protocol_report = {
            "path": str(Path(args.protocol)),
            "version": protocol.protocol_version,
            "file_checksum": protocol.file_checksum,
            "checksum": protocol.checksum,
        }
        if protocol.checksum != EXPECTED_PROTOCOL_CHECKSUM:
            errors.append(
                "protocol checksum: loaded effective checksum does not match the "
                "checked-in RuntimeProtocol"
            )
    else:
        protocol_report = {
            "path": str(Path(args.protocol)),
            "version": None,
            "file_checksum": None,
            "checksum": None,
        }

    try:
        parameters = load_parameters(args.parameters)
    except (OSError, TypeError, ValueError) as error:
        errors.append(f"parameters: {_error_message(error)}")

    if protocol is not None and parameters is not None:
        try:
            _parameters_match_protocol(protocol, parameters)
        except ValueError as error:
            errors.append(str(error))

    if args.pilot_gate_report:
        try:
            if protocol is None:
                raise ValueError("pilot gate validation requires a valid runtime protocol")
            _validate_confirmatory_gate(
                args.pilot_gate_report,
                args.pilot_config,
                protocol,
                args.pilot_summary,
            )
        except (OSError, TypeError, ValueError, KeyError) as error:
            errors.append(f"pilot gate: {_error_message(error)}")

    manifests = []
    if parameters is not None:
        for path in args.manifest:
            try:
                manifest = EpisodeManifest.from_path(path)
                if manifest.evidence_class == "pilot" and not args.allow_pilot:
                    raise ValueError(
                        "pilot evidence requires explicit --allow-pilot and remains "
                        "non-confirmatory"
                    )
                manifest.require_parameters_binding(parameters.file_checksum)
                manifests.append(
                    {
                        "path": str(Path(path)),
                        "episode_id": manifest.episode_id,
                        "evidence_class": manifest.evidence_class,
                        "checksum": manifest.checksum(),
                    }
                )
            except (OSError, TypeError, ValueError) as error:
                errors.append(f"manifest {path}: {_error_message(error)}")

    if any(item.get("evidence_class") == "confirmatory" for item in manifests):
        if not args.pilot_gate_report:
            errors.append("pilot gate: confirmatory manifests require --pilot-gate-report")

    if protocol is not None:
        solver, solver_errors = _solver_report(
            protocol,
            require_solver=args.require_solver,
        )
        errors.extend(solver_errors)
    else:
        solver = {
            "pulp_importable": False,
            "backend": None,
            "solver_available": False,
            "cbc_available": False,
            "highs_available": False,
            "approved_identity": None,
            "approved_identity_checksum": solver_identity_checksum(
                {}
            ),
            "measured_identity": None,
            "measured_identity_checksum": "ERROR",
            "identity_status": "not_checked",
        }

    report = {
        "protocol": protocol_report,
        "protocol_file_checksum": protocol_report["file_checksum"],
        "protocol_checksum": protocol_report["checksum"],
        "parameters": {
            "path": str(Path(args.parameters)),
            "file_checksum": (
                parameters.file_checksum if parameters is not None else None
            ),
            "effective_checksum": (
                parameters.checksum if parameters is not None else None
            ),
        },
        "python": sys.version.split()[0],
        "git_available": shutil.which("git") is not None,
        "parameters_file_checksum": (
            parameters.file_checksum if parameters is not None else None
        ),
        "effective_parameters_checksum": (
            parameters.checksum if parameters is not None else None
        ),
        "primary_methods": list(PRIMARY_METHODS),
        "ablation_methods": list(ABLATION_METHODS),
        "rq3_methods": list(RQ3_METHODS),
        "solver": solver,
        "manifests": manifests,
        "candidate_release": candidate_release,
        "errors": errors,
    }
    print(json.dumps(report, indent=2, sort_keys=True))

    if not report["git_available"]:
        print("setup failed: git is unavailable", file=sys.stderr)
        return 2
    if errors:
        print("setup failed: " + "; ".join(errors), file=sys.stderr)
        return 3 if any(error.startswith("solver identity:") for error in errors) else 2
    if args.require_solver and not solver["solver_available"]:
        print(
            'setup failed: configured solver is unavailable; install with `python -m pip install -e ".[solver]"`',
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
