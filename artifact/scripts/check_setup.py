"""Preflight a teammate machine before assigning confirmatory run cells."""

from __future__ import annotations

import argparse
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
)
from pact_artifact.coordination.workload import (  # noqa: E402
    EpisodeManifest,
    resolve_manifest_path,
)


# This is the canonical checksum of the checked-in runtime protocol.  A YAML
# map may be transported with different formatting or line endings, but a
# changed effective control must not silently become a new production protocol.
EXPECTED_PROTOCOL_CHECKSUM = "5f63f9b2f8dd214045a5016c52c2dabfbdba21511d88666a0197b5d21aecb33d"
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
    args = parser.parse_args(argv)

    for list_path in args.manifest_list:
        source = Path(list_path).resolve()
        for raw in source.read_text(encoding="utf-8").splitlines():
            path = raw.strip()
            if path and not path.startswith("#"):
                args.manifest.append(
                    str(resolve_manifest_path(path, base_dir=source.parent))
                )

    errors: list[str] = []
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
