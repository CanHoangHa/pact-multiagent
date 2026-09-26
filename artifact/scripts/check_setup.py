"""Preflight a teammate machine before assigning confirmatory run cells."""

from __future__ import annotations

import argparse
import hashlib
from importlib import metadata as package_metadata
import json
import os
import shutil
import subprocess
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
    APPROVED_RUNTIME_PROTOCOL_CHECKSUMS,
    iter_protocol_cells,
    load_runtime_protocol,
    method_registry_checksum,
)
from pact_artifact.coordination.provenance import (  # noqa: E402
    CellKey,
    CellPlanLock,
    canonical_json_sha256,
    reject_duplicate_cell_keys,
)
from pact_artifact.coordination.execution_context import (  # noqa: E402
    canonical_worker_runner_identity,
    create_verified_execution_context,
    load_active_release,
    revalidate_execution_plan,
)
from pact_artifact.coordination.release_contract import (  # noqa: E402
    CELL_PLAN_LOCK_V2_SCHEMA,
    validate_cell_plan_lock_v2,
)
from pact_artifact.coordination.workload import (  # noqa: E402
    EpisodeManifest,
    resolve_manifest_path,
)
from pact_artifact.data.confirmatory.pilot_gate import OUTPUT_SCHEMA  # noqa: E402
from pact_artifact.data.benchmark.concurrent_swe.package_release import (  # noqa: E402
    validate_external_candidate_release,
    validate_package_files,
)
from pact_artifact.data.benchmark.concurrent_swe.release_paths import (  # noqa: E402
    canonical_candidate_path,
    CURRENT_CANDIDATE_RELEASE_TARGET,
)
from pact_artifact.coordination.source_identity import (  # noqa: E402
    execution_revision as _source_execution_revision,
    tracked_tree_sha256 as _source_tracked_tree_sha256,
)


# This is the canonical checksum of the checked-in runtime protocol.  A YAML
# map may be transported with different formatting or line endings, but a
# changed effective control must not silently become a new production protocol.
EXPECTED_PROTOCOL_CHECKSUMS = APPROVED_RUNTIME_PROTOCOL_CHECKSUMS
CELL_PLAN_LOCK_SCHEMA = "pact.cell-plan-lock/v1"


def _tracked_tree_sha256() -> str:
    return _source_tracked_tree_sha256(REPO_ROOT)


def _execution_revision() -> str:
    return _source_execution_revision(REPO_ROOT)


def _installed_package_set_checksum() -> str:
    packages = sorted(
        {
            (
                str(distribution.metadata.get("Name", "")).lower(),
                str(distribution.version),
            )
            for distribution in package_metadata.distributions()
            if distribution.metadata.get("Name")
        }
    )
    return canonical_json_sha256(
        [{"name": name, "version": version} for name, version in packages]
    )


def _measured_environment_identity(solver: dict[str, Any]) -> dict[str, str]:
    lock_path = REPO_ROOT / "uv.lock"
    return {
        "execution_revision": _execution_revision(),
        "repo_tree_checksum": _tracked_tree_sha256(),
        "execution_image": os.environ.get("PACT_EXECUTION_IMAGE", ""),
        "package_lock_checksum": hashlib.sha256(lock_path.read_bytes()).hexdigest(),
        "package_set_checksum": _installed_package_set_checksum(),
        "python_version": sys.version.split()[0],
        "solver_identity_checksum": str(
            solver.get("measured_identity_checksum", "")
        ),
    }


def _validate_environment_lock(
    lock: dict[str, Any], solver: dict[str, Any]
) -> dict[str, str]:
    environment = _lock_section(lock, "environment")
    execution = _lock_section(lock, "execution")
    measured = _measured_environment_identity(solver)
    for field, actual in measured.items():
        expected = _lock_value(lock, environment, field)
        if expected is None:
            expected = _lock_value(lock, execution, field)
        if not isinstance(expected, str) or not expected:
            raise ValueError(f"cell-plan lock lacks environment field {field}")
        if expected != actual:
            raise ValueError(
                f"environment identity mismatch for {field}: "
                f"{actual!r} != {expected!r}"
            )
    for field in ("bundle_generation_revision", "analysis_revision"):
        value = _lock_value(lock, environment, field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"cell-plan lock lacks environment field {field}")
    return measured


def _lock_section(lock: dict[str, Any], name: str) -> dict[str, Any]:
    section = lock.get(name, {})
    if section is None:
        return {}
    if not isinstance(section, dict):
        raise ValueError(f"cell-plan lock {name} must be an object")
    return section


def _lock_value(lock: dict[str, Any], section: dict[str, Any], name: str) -> Any:
    return section[name] if name in section else lock.get(name)


def _relative_manifest_path(path: Path, bundle_root: Path) -> str:
    try:
        return path.resolve().relative_to(bundle_root.resolve()).as_posix()
    except ValueError:
        try:
            return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
        except ValueError:
            return path.resolve().as_posix()


def _cell_key_payload(key: CellKey) -> dict[str, Any]:
    return {
        "manifest_id": key.manifest_id,
        "method_id": key.method_id,
        "gamma": key.gamma,
        "seed_slot": key.seed_slot,
        "repetition_index": key.repetition_index,
    }


def _canonical_cell_key_payloads(keys: tuple[CellKey, ...]) -> list[dict[str, Any]]:
    return sorted(
        (_cell_key_payload(key) for key in keys),
        key=lambda item: (
            item["manifest_id"], item["method_id"], item["gamma"],
            str(item["seed_slot"]), item["repetition_index"] or -1,
        ),
    )


def _load_cell_plan_lock(path: str) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read cell-plan lock at {path}") from error
    if not isinstance(payload, dict):
        raise ValueError("cell-plan lock must be a JSON object")
    if payload.get("schema") == CELL_PLAN_LOCK_V2_SCHEMA:
        return validate_cell_plan_lock_v2(payload)
    if payload.get("schema") != CELL_PLAN_LOCK_SCHEMA:
        raise ValueError(f"cell-plan lock schema must be {CELL_PLAN_LOCK_SCHEMA!r}")
    if payload.get("lock_version") != 1:
        raise ValueError("cell-plan lock lock_version must be 1")
    return payload


def _validate_cell_plan_lock(
    path: str,
    lock: dict[str, Any],
    *,
    protocol: Any,
    parameters: Any,
    manifest_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Recompute lock claims from mounted bytes and the loaded protocol."""
    plan = _lock_section(lock, "cell_plan")
    bundle = _lock_section(lock, "bundle")
    family = _lock_value(lock, plan, "cell_plan_family")
    plan_id = _lock_value(lock, plan, "cell_plan_id")
    gamma_values = _lock_value(lock, plan, "gamma_values")
    expected_cell_count = _lock_value(lock, plan, "cell_count")
    expected_cell_keys = _lock_value(lock, plan, "cell_keys")
    bundle_root_value = _lock_value(lock, bundle, "root") or "."
    bundle_root = Path(bundle_root_value)
    if not bundle_root.is_absolute():
        bundle_root = REPO_ROOT / bundle_root
    if not isinstance(gamma_values, list) or not gamma_values:
        raise ValueError("cell-plan lock gamma_values must be a non-empty array")
    if not isinstance(expected_cell_keys, list):
        raise ValueError("cell-plan lock cell_keys must be an array")
    if not isinstance(expected_cell_count, int) or expected_cell_count < 0:
        raise ValueError("cell-plan lock cell_count must be a non-negative integer")
    if not isinstance(family, str):
        raise ValueError("cell-plan lock cell_plan_family is required")
    if not isinstance(plan_id, str) or not plan_id.strip():
        raise ValueError("cell-plan lock cell_plan_id is required")
    if family in {"primary_gamma", "primary_ablation"}:
        expected_gammas = (protocol.primary_gamma,)
    elif family == "preregistered_sensitivity":
        expected_gammas = tuple(
            gamma for gamma in protocol.gamma_sweep if gamma != protocol.primary_gamma
        )
    else:
        raise ValueError(
            "cell-plan lock family must be primary_gamma, primary_ablation, "
            "or preregistered_sensitivity"
        )
    if tuple(float(value) for value in gamma_values) != tuple(expected_gammas):
        raise ValueError(
            f"cell-plan gamma mismatch for {family}: lock={gamma_values!r}, "
            f"protocol={list(expected_gammas)!r}"
        )

    actual_paths = [Path(record["resolved_path"]) for record in manifest_records]
    if len(actual_paths) != len({path.resolve() for path in actual_paths}):
        raise ValueError("duplicate manifest path")
    actual_episode_ids = [str(record["episode_id"]) for record in manifest_records]
    if len(actual_episode_ids) != len(set(actual_episode_ids)):
        raise ValueError("duplicate manifest episode_id")
    actual_path_records = [
        {"path": _relative_manifest_path(path, bundle_root), "sha256": record["file_sha256"]}
        for path, record in zip(actual_paths, manifest_records, strict=True)
    ]
    actual_path_records.sort(key=lambda item: item["path"])
    actual_paths_canonical = [item["path"] for item in actual_path_records]
    actual_manifest_list_checksum = canonical_json_sha256(actual_paths_canonical)
    actual_bundle_checksum = canonical_json_sha256(actual_path_records)
    archive_path_value = _lock_value(lock, bundle, "archive_path")
    archive_checksum_value = _lock_value(lock, bundle, "archive_sha256")
    if protocol.protocol_version == "runtime-confirmatory-v5":
        if not archive_path_value or not archive_checksum_value:
            raise ValueError(
                "runtime-confirmatory-v5 requires bundle archive_path and "
                "archive_sha256 in the cell-plan lock"
            )
    if archive_path_value is not None or archive_checksum_value is not None:
        if not isinstance(archive_path_value, str) or not isinstance(
            archive_checksum_value, str
        ):
            raise ValueError(
                "bundle archive_path and archive_sha256 must both be strings"
            )
        archive_path = Path(archive_path_value)
        if not archive_path.is_absolute():
            archive_path = REPO_ROOT / archive_path
        measured_archive_checksum = hashlib.sha256(
            archive_path.read_bytes()
        ).hexdigest()
        if measured_archive_checksum != archive_checksum_value:
            raise ValueError("bundle archive checksum mismatch")

    expected_paths = _lock_value(lock, bundle, "manifest_paths")
    if expected_paths is not None:
        if not isinstance(expected_paths, list):
            raise ValueError("cell-plan lock manifest_paths must be an array")
        if sorted(str(value) for value in expected_paths) != actual_paths_canonical:
            raise ValueError("manifest list does not match cell-plan lock")
    expected_manifest_checksums = _lock_value(lock, bundle, "manifest_checksums")
    if expected_manifest_checksums is not None:
        if not isinstance(expected_manifest_checksums, dict):
            raise ValueError("cell-plan lock manifest_checksums must be an object")
        actual_map = {item["path"]: item["sha256"] for item in actual_path_records}
        if expected_manifest_checksums != actual_map:
            raise ValueError("manifest checksum map does not match mounted manifests")
    if _lock_value(lock, bundle, "bundle_checksum") != actual_bundle_checksum:
        raise ValueError("bundle checksum mismatch")
    expected_list_checksum = _lock_value(lock, bundle, "manifest_list_checksum")
    if expected_list_checksum is None:
        expected_list_checksum = lock.get("manifest_list_checksum")
    if expected_list_checksum != actual_manifest_list_checksum:
        raise ValueError("manifest list checksum mismatch")
    expected_manifest_count = _lock_value(lock, bundle, "manifest_count")
    if expected_manifest_count is not None and expected_manifest_count != len(manifest_records):
        raise ValueError("manifest count mismatch")

    if _lock_value(lock, plan, "protocol_checksum") != protocol.checksum:
        raise ValueError("cell-plan protocol checksum mismatch")
    if family in {"primary_gamma", "primary_ablation"}:
        if _lock_value(lock, plan, "parameters_checksum") != parameters.checksum:
            raise ValueError("cell-plan parameters checksum mismatch")
    elif family == "preregistered_sensitivity":
        expected_parameter_checksums = _lock_value(
            lock, plan, "parameters_checksums"
        )
        if not isinstance(expected_parameter_checksums, dict):
            raise ValueError(
                "sensitivity cell-plan lock requires parameters_checksums"
            )
        actual_parameter_checksums = {
            f"{float(gamma):g}": load_parameters(
                parameters.source_path, gamma=float(gamma)
            ).checksum
            for gamma in gamma_values
        }
        if expected_parameter_checksums != actual_parameter_checksums:
            raise ValueError(
                "sensitivity parameters checksums do not match gamma cells"
            )
    else:
        if _lock_value(lock, plan, "parameters_checksum") != parameters.checksum:
            raise ValueError("cell-plan parameters checksum mismatch")
    actual_registry_checksum = method_registry_checksum(protocol)
    if _lock_value(lock, plan, "method_registry_checksum") != actual_registry_checksum:
        raise ValueError("cell-plan method registry checksum mismatch")

    allowed_gammas = {float(value) for value in gamma_values}
    allowed_methods = (
        frozenset(protocol.primary_methods)
        if family == "primary_gamma"
        else frozenset(("pact", *protocol.ablation_methods))
        if family == "primary_ablation"
        else frozenset((*protocol.primary_methods, *protocol.ablation_methods))
    )
    actual_keys = tuple(
        CellKey(
            manifest_id=cell.episode_id,
            method_id=cell.method_id,
            gamma=cell.gamma,
            seed_slot=cell.seed_slot,
            repetition_index=cell.repetition_index,
        )
        for record in manifest_records
        for cell in iter_protocol_cells(protocol, str(record["episode_id"]))
        if float(cell.gamma) in allowed_gammas and cell.method_id in allowed_methods
    )
    reject_duplicate_cell_keys(actual_keys)
    try:
        parsed_expected_keys = tuple(
            CellKey(
                manifest_id=item["manifest_id"], method_id=item["method_id"],
                gamma=item["gamma"], seed_slot=item.get("seed_slot"),
                repetition_index=item.get("repetition_index"),
            )
            for item in expected_cell_keys
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("cell-plan lock contains an invalid cell key") from error
    reject_duplicate_cell_keys(parsed_expected_keys)
    if _canonical_cell_key_payloads(parsed_expected_keys) != _canonical_cell_key_payloads(actual_keys):
        raise ValueError("cell keys do not match the runtime protocol and manifests")
    if expected_cell_count != len(actual_keys):
        raise ValueError("cell count mismatch")
    actual_cell_plan_checksum = canonical_json_sha256(_canonical_cell_key_payloads(actual_keys))
    if _lock_value(lock, plan, "cell_plan_checksum") != actual_cell_plan_checksum:
        raise ValueError("cell-plan checksum mismatch")

    CellPlanLock(
        cell_plan_id=str(plan_id), cell_plan_family=family,
        cell_plan_checksum=actual_cell_plan_checksum,
        gamma_values=tuple(float(value) for value in gamma_values),
        bundle_checksum=actual_bundle_checksum,
        manifest_list_checksum=actual_manifest_list_checksum,
        protocol_checksum=protocol.checksum,
        parameters_checksum=(
            parameters.checksum
            if family in {"primary_gamma", "primary_ablation"}
            else canonical_json_sha256(expected_parameter_checksums)
        ),
        method_registry_checksum=actual_registry_checksum,
        evidence_class=str(lock.get("evidence_class", "pilot")), cell_keys=actual_keys,
    )
    return {
        "path": str(Path(path)), "schema": lock["schema"], "cell_plan_id": plan_id,
        "cell_plan_family": family, "bundle_checksum": actual_bundle_checksum,
        "manifest_list_checksum": actual_manifest_list_checksum,
        "manifest_count": len(manifest_records), "cell_count": len(actual_keys),
        "cell_plan_checksum": actual_cell_plan_checksum,
        "method_registry_checksum": actual_registry_checksum, "status": "PASS",
    }
# Compatibility alias for callers/tests bound to the canonical v2 protocol.
EXPECTED_PROTOCOL_CHECKSUM = EXPECTED_PROTOCOL_CHECKSUMS["runtime-confirmatory-v2"]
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


def _solver_report(protocol: Any) -> tuple[dict[str, Any], list[str]]:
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
        "identity_status": "fail",
    }
    errors: list[str] = []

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


def _validate_confirmatory_gate(path: str | None) -> None:
    if not path:
        raise ValueError("confirmatory execution requires --pilot-gate-report")
    try:
        report = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read pilot gate report at {path}") from error
    if not isinstance(report, dict):
        raise ValueError("pilot gate report must be a JSON object")
    if report.get("schema") != OUTPUT_SCHEMA or report.get("status") != "PILOT_GATE_DECISION":
        raise ValueError("confirmatory execution requires a frozen pilot gate decision")
    bindings = report.get("input_bindings")
    if not isinstance(bindings, dict) or any(
        not isinstance(bindings.get(key), str) or len(bindings[key]) != 64
        for key in (
            "decision_record_sha256",
            "method_blinded_summary_sha256",
            "source_report_sha256",
        )
    ):
        raise ValueError("pilot gate report lacks complete immutable input bindings")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--protocol",
        help="explicit historical or compatibility RuntimeProtocol YAML",
    )
    parser.add_argument(
        "--release",
        help="explicit active-v5 release descriptor; binds protocol, index, and lock",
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
        "--pilot-blinded",
        dest="allow_pilot",
        action="store_true",
        help="allow preflighting non-confirmatory manifests labelled evidence_class=pilot",
    )
    parser.add_argument(
        "--pilot-gate-report",
        help="frozen PASS report required for confirmatory execution",
    )
    parser.add_argument(
        "--package-manifest",
        help=(
            "benchmark handoff package_manifest.json; validates the external "
            "candidate release before consuming a runlist"
        ),
    )
    parser.add_argument(
        "--cell-plan-lock",
        help="versioned cell-plan lock; all bundle, manifest, and cell values are recomputed",
    )
    parser.add_argument(
        "--release-schema",
        action="store_true",
        help="require a versioned cell-plan lock for the new release schema",
    )
    args = parser.parse_args(argv)
    if not args.protocol and not args.release:
        parser.error("active preflight requires --release; historical paths require --protocol")

    errors: list[str] = []
    active_binding = None
    if args.release:
        try:
            active_binding = load_active_release(args.release, repo_root=REPO_ROOT)
            if args.protocol:
                supplied_protocol = load_runtime_protocol(args.protocol)
                if supplied_protocol.checksum != active_binding.protocol.checksum:
                    raise ValueError("--protocol does not match the active release")
            if args.cell_plan_lock and Path(args.cell_plan_lock).resolve() != active_binding.lock_path:
                raise ValueError("--cell-plan-lock does not match the active release")
            args.cell_plan_lock = str(active_binding.lock_path)
        except (OSError, TypeError, ValueError, KeyError) as error:
            errors.append(f"active release: {_error_message(error)}")
    for list_path in args.manifest_list:
        try:
            source = Path(list_path).resolve()
            for raw in source.read_text(encoding="utf-8").splitlines():
                path = raw.strip()
                if path and not path.startswith("#"):
                    args.manifest.append(
                        str(resolve_manifest_path(path, base_dir=source.parent))
                    )
        except (OSError, TypeError, ValueError) as error:
            errors.append(f"manifest list {list_path}: {_error_message(error)}")

    has_candidate_manifest = any(
        canonical_candidate_path(str(path).replace("\\", "/")).startswith(
            CURRENT_CANDIDATE_RELEASE_TARGET + "/"
        )
        for path in args.manifest
    )

    if args.release_schema and not args.cell_plan_lock:
        errors.append("release schema requires --cell-plan-lock")
    if has_candidate_manifest and not args.package_manifest:
        errors.append(
            "external candidate release: candidate manifests require "
            "--package-manifest so the mounted 9,261-file release is verified"
        )
    candidate_release = None
    package_integrity = None
    if args.package_manifest:
        try:
            package_integrity = validate_package_files(args.package_manifest)
            candidate_release = validate_external_candidate_release(
                args.package_manifest,
                repo_root=REPO_ROOT,
            )
        except (FileNotFoundError, OSError, TypeError, ValueError) as error:
            errors.append(f"external candidate release: {_error_message(error)}")
    protocol = None
    parameters = None
    if active_binding is not None:
        protocol = active_binding.protocol
    else:
        try:
            protocol = load_runtime_protocol(args.protocol)
        except (OSError, TypeError, ValueError) as error:
            errors.append(f"protocol: {_error_message(error)}")
    if protocol is not None and protocol.protocol_version == "runtime-confirmatory-v5" and active_binding is None:
        errors.append(
            "runtime-confirmatory-v5 requires an explicit active release descriptor"
        )

    if protocol is not None:
        protocol_report = {
            "path": str(
                active_binding.protocol_path
                if active_binding is not None
                else Path(args.protocol)
            ),
            "version": protocol.protocol_version,
            "file_checksum": protocol.file_checksum,
            "checksum": protocol.checksum,
        }
        expected_protocol_checksum = EXPECTED_PROTOCOL_CHECKSUMS.get(
            protocol.protocol_version
        )
        protocol_report["expected_checksum"] = expected_protocol_checksum
        if expected_protocol_checksum is None:
            errors.append(
                "protocol checksum: runtime protocol version is not an approved "
                "checked-in production protocol"
            )
        elif protocol.checksum != expected_protocol_checksum:
            errors.append(
                "protocol checksum: loaded effective checksum does not match the "
                f"checked-in {protocol.protocol_version} RuntimeProtocol"
            )
    else:
        protocol_report = {
            "path": str(Path(args.protocol)) if args.protocol else None,
            "version": None,
            "file_checksum": None,
            "checksum": None,
            "expected_checksum": None,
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
            _validate_confirmatory_gate(args.pilot_gate_report)
        except (OSError, TypeError, ValueError, KeyError) as error:
            errors.append(f"pilot gate: {_error_message(error)}")

    manifests = []
    manifest_records: list[dict[str, Any]] = []
    if parameters is not None:
        for path in args.manifest:
            try:
                resolved_path = (
                    resolve_manifest_path(path).resolve()
                    if args.cell_plan_lock
                    else Path(path)
                )
                manifest = EpisodeManifest.from_path(resolved_path)
                if manifest.evidence_class == "pilot" and not args.allow_pilot:
                    raise ValueError(
                        "pilot evidence requires explicit --allow-pilot and remains "
                        "non-confirmatory"
                    )
                manifest.require_parameters_binding(parameters.file_checksum)
                file_checksum = None
                if args.cell_plan_lock:
                    file_checksum = hashlib.sha256(resolved_path.read_bytes()).hexdigest()
                manifest_records.append(
                    {
                        "resolved_path": str(resolved_path),
                        "episode_id": manifest.episode_id,
                        "file_sha256": file_checksum,
                    }
                )
                manifests.append(
                    {
                        "path": str(resolved_path),
                        "episode_id": manifest.episode_id,
                        "evidence_class": manifest.evidence_class,
                        "checksum": manifest.checksum(),
                        **({"file_sha256": file_checksum} if file_checksum else {}),
                    }
                )
            except (OSError, TypeError, ValueError) as error:
                errors.append(f"manifest {path}: {_error_message(error)}")

    if len(manifest_records) != len({record["resolved_path"] for record in manifest_records}):
        errors.append("manifest: duplicate manifest path")
    if len(manifest_records) != len({record["episode_id"] for record in manifest_records}):
        errors.append("manifest: duplicate manifest episode_id")

    cell_plan = None
    loaded_cell_plan_lock = None
    if active_binding is not None:
        loaded_cell_plan_lock = active_binding.lock.payload
        if not manifest_records:
            errors.append("active release requires at least one manifest")
        else:
            try:
                context = create_verified_execution_context(
                    active_binding,
                    [record["resolved_path"] for record in manifest_records],
                )
                snapshot = revalidate_execution_plan(context)
                canonical_worker_runner_identity(snapshot)
                cell_plan = {
                    "status": "PASS",
                    "schema": CELL_PLAN_LOCK_V2_SCHEMA,
                    "release_id": context.release_id,
                    "release_namespace": context.release_namespace,
                    "manifest_count": len(context.authorized_manifest_ids),
                    "cell_count": len(context.authorized_cells),
                    "cell_plan_id": context.cell_plan_id,
                    "cell_plan_checksum": context.cell_plan_checksum,
                }
            except (OSError, TypeError, ValueError, KeyError) as error:
                errors.append(f"active release preflight: {_error_message(error)}")
    elif args.cell_plan_lock:
        try:
            lock = _load_cell_plan_lock(args.cell_plan_lock)
            loaded_cell_plan_lock = lock
            if protocol is None or parameters is None:
                raise ValueError("cell-plan lock requires a valid protocol and parameters file")
            cell_plan = _validate_cell_plan_lock(
                args.cell_plan_lock,
                lock,
                protocol=protocol,
                parameters=parameters,
                manifest_records=manifest_records,
            )
        except (OSError, TypeError, ValueError, KeyError) as error:
            errors.append(f"cell-plan lock: {_error_message(error)}")

    if (
        protocol is not None
        and protocol.protocol_version == "runtime-confirmatory-v5"
        and active_binding is None
    ):
        errors.append("runtime-confirmatory-v5 requires an active release descriptor")

    if any(item.get("evidence_class") == "confirmatory" for item in manifests):
        if not args.pilot_gate_report:
            errors.append("pilot gate: confirmatory manifests require --pilot-gate-report")

    if protocol is not None:
        solver, solver_errors = _solver_report(protocol)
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

    environment_identity = None
    if (
        protocol is not None
        and protocol.protocol_version == "runtime-confirmatory-v5"
        and loaded_cell_plan_lock is not None
    ):
        try:
            environment_identity = _validate_environment_lock(
                loaded_cell_plan_lock, solver
            )
        except (
            OSError,
            subprocess.SubprocessError,
            TypeError,
            ValueError,
        ) as error:
            errors.append(f"environment identity: {_error_message(error)}")

    git_available = shutil.which("git") is not None
    if not git_available:
        errors.append("setup: git is unavailable")
    if args.require_solver and not solver["solver_available"]:
        errors.append("solver availability: configured solver is unavailable")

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
        "git_available": git_available,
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
        "environment_identity": environment_identity,
        "manifests": manifests,
        "cell_plan": cell_plan,
        "candidate_release": candidate_release,
        "package_integrity": package_integrity,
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
