"""Gate 0 vertical slice: frozen manifest -> canonical traces -> episode CSV.

One command exercises the whole confirmatory path:

```text
EpisodeManifest + parameters.yaml
    -> adapt()            (the shared CoordinationInstance)
    -> AllocationRunner   (one method, canonical events.jsonl)
    -> evaluate_trace()   (recomputed episode row)
    -> episode.csv
```

Usage from the repository root:

    python artifact/scripts/run_slice.py --manifest <path> --methods independent_choice

Outputs are labelled with the manifest's own ``evidence_class``.  A manifest built by
``build_d1_report.py`` carries ``builder_smoke``, so the CSV it produces is smoke output
and not an experimental result; the column travels with the row so a downstream table
cannot lose the distinction.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import dataclasses
import hashlib
import json
import multiprocessing
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination import (  # noqa: E402
    ABLATION_METHODS,
    PRIMARY_METHODS,
    RUNNABLE_METHODS,
    AllocationRunner,
    TraceAlreadyExists,
    adapt,
    adapt_legacy,
    append_episode_row,
    evaluate_trace,
    load_parameters,
    rows_to_csv,
)
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    CELL_PLAN_FAMILIES,
    CORE_ABLATION_METHODS,
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    LOG_LINEAR_EXPLORATORY_METHODS,
    SCALAR_PARAMETER_FAMILIES,
    SINGLE_GAMMA_FAMILIES,
    family_inference_class,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    iter_protocol_cells,
    load_runtime_protocol,
    method_registry_checksum,
)
from pact_artifact.coordination.provenance import (  # noqa: E402
    CellKey,
    CellPlanLock,
    canonical_json_sha256,
)
from pact_artifact.coordination.execution_context import (  # noqa: E402
    ActiveReleaseBinding,
    ExecutionPlanSnapshot,
    VerifiedExecutionContext,
    canonical_worker_lock_identity,
    create_verified_execution_context,
    canonical_worker_runner_identity,
    validate_worker_lock_identity,
    load_active_release,
    revalidate_execution_plan,
    verify_execution_cell,
    verify_execution_boundary,
)
from pact_artifact.coordination.release_contract import (  # noqa: E402
    validate_cell_plan_lock_v2,
)
from pact_artifact.coordination.runtime import RuntimeRunSpec  # noqa: E402
from pact_artifact.coordination.resource_contract import (  # noqa: E402
    ResourceContract,
    resource_contract_from_payload,
)
from pact_artifact.coordination.trace import read_trace  # noqa: E402
from pact_artifact.coordination.workload import (  # noqa: E402
    EpisodeManifest,
    resolve_manifest_path,
)
from pact_artifact.data.confirmatory.pilot_gate import OUTPUT_SCHEMA  # noqa: E402
from pact_artifact.runtime_environment import (  # noqa: E402
    assert_runtime_python_identity,
)


ILP_LIFECYCLE_WATCHDOG_GRACE_SECONDS = 2.0
DEFAULT_PROVENANCE_LEDGER = (
    REPO_ROOT / "artifact" / "configs" / "supersession_ledger_v5.json"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--manifest",
        action="append",
        default=[],
        help="episode manifest path; repeat for several episodes",
    )
    parser.add_argument(
        "--manifest-list",
        action="append",
        default=[],
        help="UTF-8 file containing one manifest path per line; blank/# lines ignored",
    )
    parser.add_argument(
        "--methods",
        default="independent_choice",
        help=(
            "comma-separated method names, or a registered method-set alias; "
            f"available names: {sorted(RUNNABLE_METHODS)}"
        ),
    )
    parser.add_argument(
        "--parameters",
        default="artifact/configs/parameters.yaml",
        help="frozen parameter set",
    )
    parser.add_argument(
        "--protocol",
        help="explicit historical or compatibility RuntimeProtocol YAML",
    )
    parser.add_argument(
        "--release",
        help="explicit active-v5 release descriptor; binds protocol, index, and lock",
    )
    parser.add_argument(
        "--compatibility",
        choices=("legacy-manifest",),
        help="explicit historical smoke-only compatibility mode",
    )
    parser.add_argument(
        "--allow-pilot",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--pilot-blinded",
        action="store_true",
        help=(
            "permit pilot evidence with aggregate-only progress output; raw rows "
            "must remain with the results custodian"
        ),
    )
    parser.add_argument("--gamma", type=float, default=None, help="sweep point override")
    parser.add_argument("--run-id", default="slice-001")
    parser.add_argument("--runs-root", default="artifact/runs/raw")
    parser.add_argument("--output", default="artifact/results/episode_level/episode.csv")
    parser.add_argument(
        "--resume",
        action="store_true",
        help=(
            "stream cells and reuse only complete traces with matching runtime "
            "identity; incomplete or mismatched traces fail closed"
        ),
    )
    parser.add_argument(
        "--journal",
        default=None,
        help="durable JSONL checkpoint; defaults to <output>.journal.jsonl",
    )
    parser.add_argument(
        "--pilot-gate-report",
        help="frozen PASS report required for confirmatory manifests",
    )
    parser.add_argument(
        "--cell-plan-lock",
        help="versioned primary or sensitivity cell-plan lock",
    )
    parser.add_argument(
        "--cell-plan-family",
        choices=CELL_PLAN_FAMILIES,
        help="must match the supplied cell-plan lock",
    )
    parser.add_argument(
        "--provenance-ledger",
        default=str(DEFAULT_PROVENANCE_LEDGER),
        help=(
            "lifecycle ledger used to reject superseded runs; defaults to the "
            "checked-in fail-closed v5 ledger"
        ),
    )
    parser.add_argument(
        "--resource-contract",
        help="JSON resource contract; omitted means legacy/unbound execution",
    )
    args = parser.parse_args(argv)
    args.pilot_blinded = args.pilot_blinded or args.allow_pilot
    for list_path in args.manifest_list:
        source = Path(list_path).resolve()
        for raw in source.read_text(encoding="utf-8").splitlines():
            path = raw.strip()
            if path and not path.startswith("#"):
                args.manifest.append(
                    str(resolve_manifest_path(path, base_dir=source.parent))
                )
    if not args.manifest:
        parser.error("at least one --manifest or --manifest-list is required")
    if not args.protocol and not args.release:
        parser.error("active execution requires --release; historical paths require --protocol")
    if args.release and args.compatibility:
        parser.error("active release execution cannot use legacy compatibility mode")
    return args


def _resolve_method_names(value: str) -> list[str]:
    aliases = {
        "primary": list(PRIMARY_METHODS),
        "ablations": list(ABLATION_METHODS),
        "ablation-study": ["pact", *ABLATION_METHODS],
        "ablation-core": list(CORE_ABLATION_METHODS),
        "log-linear-sensitivity": list(LOG_LINEAR_EXPLORATORY_METHODS),
    }
    return aliases.get(
        value, [name.strip() for name in value.split(",") if name.strip()]
    )


def _resource_contract(args: argparse.Namespace) -> ResourceContract | None:
    cached = getattr(args, "_resource_contract", None)
    if cached is not None:
        return cached
    path = getattr(args, "resource_contract", None)
    if not path:
        return None
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    contract = resource_contract_from_payload(payload)
    # A regular run may use PORTABLE/1.  Any non-default or REFERENCE envelope
    # must pass the same admission gate before a method is invoked.
    contract.validate_for_execution()
    args._resource_contract = contract
    return contract


def _active_release_binding(args: argparse.Namespace) -> ActiveReleaseBinding | None:
    cached = getattr(args, "_active_release_binding", None)
    if cached is not None:
        return cached
    release_path = getattr(args, "release", None)
    if not release_path:
        return None
    binding = load_active_release(release_path, repo_root=REPO_ROOT)
    if args.protocol:
        supplied = load_runtime_protocol(args.protocol)
        if supplied.checksum != binding.protocol.checksum:
            raise ValueError("--protocol does not match the active release")
    supplied_lock = getattr(args, "cell_plan_lock", None)
    if supplied_lock and Path(supplied_lock).resolve() != binding.lock_path:
        raise ValueError("--cell-plan-lock does not match the active release")
    args._active_release_binding = binding
    return binding


def _lock_projection(lock: dict, *, include_cell_projection: bool = True) -> dict:
    """Expose only compatibility aliases needed by the existing planner."""

    result = dict(lock)
    if result.get("schema") == "pact.cell-plan-lock/v2":
        result.setdefault("schema_version", result["schema"])
    release = lock.get("release")
    protocol = lock.get("protocol")
    index = lock.get("manifest_index")
    if isinstance(release, Mapping):
        result.setdefault("release_id", release.get("id"))
        result.setdefault("release_namespace", release.get("namespace"))
        result.setdefault("partition", release.get("manifest_partition"))
        result.setdefault("evidence_class", release.get("evidence_class"))
    if "inference_class" in lock:
        result.setdefault("inference_class", lock.get("inference_class"))
    if isinstance(protocol, Mapping):
        result.setdefault("protocol_version", protocol.get("version"))
        result.setdefault("protocol_checksum", protocol.get("sha256"))
    if isinstance(index, Mapping):
        result.setdefault("manifest_index_path", index.get("path"))
        result.setdefault("manifest_index_sha256", index.get("sha256"))
    plan = lock.get("cell_plan", {})
    provenance = plan.get("provenance", {}) if isinstance(plan, Mapping) else {}
    if isinstance(plan, Mapping):
        for source, target in (
            ("cell_plan_id", "cell_plan_id"),
            ("cell_plan_family", "cell_plan_family"),
            ("cell_plan_checksum", "cell_plan_checksum"),
            ("cell_keys", "cell_keys"),
            ("cell_count", "cell_count"),
        ):
            if target not in result and source in plan:
                result[target] = plan[source]
        result.setdefault(
            "inference_class",
            family_inference_class(str(plan.get("cell_plan_family", ""))),
        )
        if include_cell_projection and "gamma_values" not in result:
            result["gamma_values"] = sorted(
                {float(item["gamma"]) for item in plan.get("cell_keys", [])}
            )
        if include_cell_projection and "method_ids" not in result:
            result["method_ids"] = sorted(
                {item["method_id"] for item in plan.get("cell_keys", [])}
            )
        if include_cell_projection and "manifest_ids" not in result:
            result["manifest_ids"] = sorted(
                {item["manifest_id"] for item in plan.get("cell_keys", [])}
            )
    if isinstance(provenance, Mapping):
        for field in (
            "bundle_checksum",
            "manifest_list_checksum",
            "bundle_generation_revision",
            "protocol_checksum",
            "parameters_checksum",
            "parameters_file_checksum",
            "method_registry_checksum",
            "execution_revision",
            "repo_tree_sha256",
            "analysis_revision",
            "trace_schema_version",
            "package_lock_checksum",
            "package_set_checksum",
            "python_implementation",
            "python_version",
            "solver_identity_checksum",
        ):
            if field not in result and field in provenance:
                result[field] = provenance[field]
        if "repo_tree_checksum" not in result and "repo_tree_sha256" in result:
            result["repo_tree_checksum"] = result["repo_tree_sha256"]
        selection = provenance.get("selection_identity")
        if isinstance(selection, Mapping):
            result.setdefault(
                "selection_identity_sha256",
                selection.get("selection_identity_sha256"),
            )
            result.setdefault("selection_lock_checksum", selection.get("sha256"))
    runtime_image = lock.get("runtime_image")
    if (
        isinstance(runtime_image, Mapping)
        and "execution_image" not in result
        and isinstance(runtime_image.get("identity"), str)
    ):
        result["execution_image"] = runtime_image["identity"]
    return result


def _validate_active_v5_resume_journal(
    args: argparse.Namespace,
    binding: ActiveReleaseBinding | None,
    expected_binding: dict | None = None,
) -> None:
    """Validate existing active-v5 journal records before trace inspection.

    A non-empty journal remains authoritative and must match the canonical run
    binding. A missing or empty journal may start fresh or adopt a completed
    trace after validating it against the execution snapshot.
    """

    if binding is None or not getattr(args, "resume", False):
        return
    journal = _journal_path(args)
    if not journal.is_file():
        return
    if expected_binding is not None:
        records = _locked_journal_records(journal, expected_binding)
        next(records, None)


def _active_lock_projection(binding: ActiveReleaseBinding) -> dict:
    projected = _lock_projection(binding.lock.payload)
    projected["release_checksum"] = binding.release.payload["release_checksum"]
    projected["lock_checksum"] = binding.lock.payload["lock_checksum"]
    return projected


def _snapshot_has_lock_binding(snapshot: ExecutionPlanSnapshot | None) -> bool:
    binding = getattr(snapshot, "binding", None)
    return binding is not None and hasattr(binding, "release") and hasattr(binding, "lock")


def _snapshot_lock_projection(
    snapshot: ExecutionPlanSnapshot, *, include_cell_projection: bool = True
) -> dict:
    """Project resume identity only from the immutable verified snapshot."""

    binding = snapshot.binding
    projected = _lock_projection(
        binding.lock.payload, include_cell_projection=include_cell_projection
    )
    projected["release_checksum"] = binding.release.payload["release_checksum"]
    projected["lock_checksum"] = binding.lock.payload["lock_checksum"]
    projected.update(canonical_worker_lock_identity(snapshot))
    return projected


def _canonical_resume_lock(
    snapshot: ExecutionPlanSnapshot | None,
    supplied_lock: dict | None,
) -> dict | None:
    """Validate supplied resume identity, then return snapshot-derived data."""

    if not _snapshot_has_lock_binding(snapshot):
        return supplied_lock
    if supplied_lock is None:
        raise ValueError("snapshot-backed resume requires a supplied lock identity")
    validate_worker_lock_identity(snapshot, supplied_lock)
    return _snapshot_lock_projection(snapshot, include_cell_projection=False)


def _required_lock_value(lock: dict, *names: str):
    for name in names:
        if name in lock:
            return lock[name]
    raise ValueError(
        "cell-plan lock is missing required field " + "/".join(names)
    )


def _load_cell_plan_lock(args: argparse.Namespace) -> dict | None:
    """Load v2 locks for active releases and v1 only for historical paths."""

    path = getattr(args, "cell_plan_lock", None)
    if not path:
        return None
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read cell-plan lock at {path}") from error
    if not isinstance(payload, dict):
        raise ValueError("cell-plan lock must be a JSON object")
    if payload.get("schema") == "pact.cell-plan-lock/v2":
        return validate_cell_plan_lock_v2(payload)
    if payload.get("schema") == "pact.cell-plan-lock/v1":
        if payload.get("lock_version") != 1:
            raise ValueError("cell-plan lock lock_version must be 1")
        normalized = {
            "schema_version": payload["schema"],
            "evidence_class": payload.get("evidence_class", "pilot"),
        }
        for section_name in ("cell_plan", "bundle", "execution", "environment"):
            section = payload.get(section_name, {})
            if not isinstance(section, dict):
                raise ValueError(
                    f"cell-plan lock {section_name} must be an object"
                )
            for key, value in section.items():
                if key in normalized and normalized[key] != value:
                    raise ValueError(
                        f"conflicting cell-plan lock value for {key}"
                    )
                normalized[key] = value
        payload = normalized
    elif payload.get("schema_version") not in {
        "cell-plan-lock-1",
        "pact.cell-plan-lock/v1",
    }:
        raise ValueError("unsupported cell-plan lock schema")
    version = payload.get("schema_version", payload.get("lock_version"))
    if not isinstance(version, str) or not version.strip():
        raise ValueError("cell-plan lock requires a non-empty schema_version")
    family = _required_lock_value(payload, "cell_plan_family", "family")
    if family not in CELL_PLAN_FAMILIES:
        raise ValueError(f"cell_plan_family must be one of {CELL_PLAN_FAMILIES}")
    checksum = _required_lock_value(payload, "cell_plan_checksum")
    if (
        not isinstance(checksum, str)
        or len(checksum) != 64
        or checksum.lower() != checksum
        or any(char not in "0123456789abcdef" for char in checksum)
    ):
        raise ValueError("cell_plan_checksum must be a lowercase SHA-256 digest")
    for field in (
        "cell_plan_id",
        "run_id",
        "execution_revision",
        "trace_schema_version",
    ):
        value = _required_lock_value(payload, field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"cell-plan lock field {field} must be non-empty")
    _required_lock_value(payload, "output", "output_path")
    _required_lock_value(payload, "journal", "journal_path")
    gammas = _required_lock_value(payload, "gamma_values", "gammas")
    if not isinstance(gammas, list) or not gammas:
        raise ValueError("cell-plan lock gamma_values must be a non-empty list")
    try:
        normalized_gammas = tuple(sorted({float(value) for value in gammas}))
    except (TypeError, ValueError) as error:
        raise ValueError("cell-plan lock gamma_values must be numeric") from error
    if any(not (value == value and abs(value) != float("inf")) for value in normalized_gammas):
        raise ValueError("cell-plan lock gamma_values must be finite")
    if family in SINGLE_GAMMA_FAMILIES and len(normalized_gammas) != 1:
        raise ValueError(f"{family} lock must contain exactly one gamma")
    methods = _required_lock_value(payload, "method_ids", "methods")
    manifests = _required_lock_value(payload, "manifest_ids", "manifests")
    if (
        not isinstance(methods, list)
        or not methods
        or any(not isinstance(value, str) for value in methods)
    ):
        raise ValueError("cell-plan lock method_ids must be a non-empty list of strings")
    if (
        not isinstance(manifests, list)
        or not manifests
        or any(not isinstance(value, str) for value in manifests)
    ):
        raise ValueError("cell-plan lock manifest_ids must be a non-empty list of strings")
    if len(set(methods)) != len(methods) or len(set(manifests)) != len(manifests):
        raise ValueError("cell-plan lock methods and manifests must be unique")
    payload["schema_version"] = version
    payload["cell_plan_family"] = family
    payload["gamma_values"] = list(normalized_gammas)
    payload["method_ids"] = list(methods)
    payload["manifest_ids"] = list(manifests)
    aliases = {
        "package_lock_sha256": "package_lock_checksum",
        "package_set_sha256": "package_set_checksum",
        "image_digest": "execution_image",
    }
    for source, destination in aliases.items():
        if source in payload and destination not in payload:
            payload[destination] = payload[source]
    return payload


def _resolve_lock_path(value: str | Path) -> str:
    return str(Path(value).expanduser().resolve())


def _lock_binding(args: argparse.Namespace, lock: dict) -> dict:
    """Return the immutable run binding recorded in a new journal."""

    output = _resolve_lock_path(args.output)
    journal = _resolve_lock_path(_journal_path(args))
    expected_output = lock.get("output", args.output)
    expected_journal = lock.get("journal", _journal_path(args))
    if output != _resolve_lock_path(expected_output):
        raise ValueError(f"output does not match cell-plan lock: {args.output}")
    if journal != _resolve_lock_path(expected_journal):
        raise ValueError(f"journal does not match cell-plan lock: {journal}")
    locked_run_id = lock.get("run_id", args.run_id)
    if args.run_id != locked_run_id:
        raise ValueError(f"run-id does not match cell-plan lock: {args.run_id!r}")
    if args.cell_plan_family is not None and args.cell_plan_family != lock["cell_plan_family"]:
        raise ValueError("cell-plan family does not match cell-plan lock")
    return _json_safe_projection({
        "lock_schema_version": lock["schema_version"],
        "cell_plan_id": lock["cell_plan_id"],
        "cell_plan_family": lock["cell_plan_family"],
        "cell_plan_checksum": lock["cell_plan_checksum"],
        "execution_revision": lock["execution_revision"],
        "trace_schema_version": lock["trace_schema_version"],
        "run_id": locked_run_id,
        "output": output,
        "journal": journal,
        **{
            field: lock[field]
            for field in (
                "bundle_checksum",
                "bundle_generation_revision",
                "manifest_list_checksum",
                "release_id",
                "release_namespace",
                "manifest_index_path",
                "manifest_index_sha256",
                "partition",
                "evidence_class",
                "inference_class",
                "protocol_version",
                "protocol_checksum",
                "parameters_checksum",
                "parameters_checksums",
                "parameters_file_checksum",
                "release_checksum",
                "lock_checksum",
                "lock_version",
                "method_registry_checksum",
                "analysis_revision",
                "execution_image",
                "repo_tree_checksum",
                "package_lock_checksum",
                "package_set_checksum",
                "python_implementation",
                "python_version",
                "solver_identity_checksum",
                "selection_identity_sha256",
                "selection_lock_checksum",
            )
            if field in lock
        },
    })


def _json_safe_projection(value):
    """Project immutable snapshot authority into deterministic JSON values."""

    if isinstance(value, Mapping):
        projected = {}
        keys = tuple(value)
        if any(not isinstance(key, str) for key in keys):
            raise TypeError("journal identity mapping keys must be strings")
        for key in sorted(keys):
            projected[key] = _json_safe_projection(value[key])
        return projected
    if isinstance(value, tuple):
        return [_json_safe_projection(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(
        f"journal identity contains non-JSON value {type(value).__name__}"
    )


def _ledger_records(path: str | Path):
    """Read a JSON object/list or JSONL provenance sidecar."""

    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"cannot read provenance ledger at {source}") from error
    if source.suffix.lower() == ".jsonl":
        records = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"invalid provenance ledger line {line_number}") from error
            records.append(value)
    else:
        try:
            value = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid provenance ledger at {source}") from error
        records = value.get("runs", value) if isinstance(value, dict) else value
        if isinstance(records, dict):
            records = [dict(record, run_id=run_id) for run_id, record in records.items()]
    if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
        raise ValueError("provenance ledger must contain a list of run records")
    return records


def _reject_ledger_run(args: argparse.Namespace) -> None:
    ledger = getattr(args, "provenance_ledger", None) or DEFAULT_PROVENANCE_LEDGER
    for record in _ledger_records(ledger):
        if record.get("run_id") != args.run_id:
            continue
        blocked = (
            record.get("artifact_status") == "superseded"
            or record.get("analysis_eligibility") == "audit_only"
            or record.get("resume_eligible") is False
            or record.get("resumable") is False
        )
        if blocked:
            raise ValueError(
                f"run-id {args.run_id!r} is blocked by provenance ledger "
                "(superseded/audit-only/non-resumable)"
            )


def _validate_locked_cells(args: argparse.Namespace, lock: dict, observed: dict) -> None:
    if observed["methods"] != set(lock["method_ids"]):
        raise ValueError("methods do not match cell-plan lock")
    if observed["manifests"] != set(lock["manifest_ids"]):
        raise ValueError("manifest list does not match cell-plan lock")
    if observed["gammas"] != set(lock["gamma_values"]):
        raise ValueError("gamma values do not match cell-plan lock")
    if "cell_count" in lock and observed["cell_count"] != lock["cell_count"]:
        raise ValueError("cell count does not match cell-plan lock")
    if "cell_keys" in lock:
        expected_keys = set()
        for key in lock["cell_keys"]:
            if isinstance(key, dict):
                expected_keys.add(
                    (
                        key["manifest_id"],
                        key["method_id"],
                        float(key["gamma"]),
                        int(key["seed_slot"]),
                        int(key["repetition_index"]),
                    )
                )
            elif isinstance(key, list):
                expected_keys.add(tuple(key))
            else:
                raise ValueError("invalid cell key in cell-plan lock")
        if expected_keys != observed["cell_keys"]:
            raise ValueError("execution cells do not match cell-plan lock")
    actual_keys = tuple(
        CellKey(
            manifest_id=key[0],
            method_id=key[1],
            gamma=float(key[2]),
            seed_slot=key[3],
            repetition_index=int(key[4]),
        )
        for key in observed["cell_keys"]
    )
    if CellPlanLock.checksum_for(actual_keys) != lock["cell_plan_checksum"]:
        raise ValueError(
            "cell-plan checksum does not match observed execution plan"
        )


def _validate_trace_lock_identity(first, lock: dict) -> None:
    """A new locked schema cannot resume a trace missing its new identity."""

    expected = {
        "schema_version": lock["trace_schema_version"],
        "execution_revision": lock["execution_revision"],
    }
    for field in (
        "release_id",
        "release_checksum",
        "lock_checksum",
        "lock_version",
        "method_registry_checksum",
        "cell_plan_id",
        "cell_plan_family",
        "cell_plan_checksum",
        "bundle_checksum",
        "manifest_list_checksum",
        "bundle_generation_revision",
        "repo_tree_checksum",
        "analysis_revision",
        "execution_image",
        "package_lock_checksum",
        "package_set_checksum",
        "python_implementation",
        "python_version",
        "solver_identity_checksum",
        "inference_class",
        "selection_identity_sha256",
        "selection_lock_checksum",
    ):
        if field in lock:
            expected[field] = lock[field]
    for field, value in expected.items():
        observed = getattr(first, field, None)
        if observed is None:
            metadata = getattr(first, "metadata", {}) or {}
            observed = metadata.get(field)
        if observed != value:
            raise ValueError(
                f"resume identity mismatch for {field}: {observed!r} != {value!r}"
            )


def _validate_frozen_gate_for_confirmatory(args: argparse.Namespace) -> None:
    if not args.pilot_gate_report:
        raise ValueError("confirmatory execution requires --pilot-gate-report")
    try:
        report = json.loads(Path(args.pilot_gate_report).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read pilot gate report at {args.pilot_gate_report}") from error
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


def _parameters_for_cell(parameters, protocol, parameters_path, cell_gamma):
    """Bind parameters to a protocol cell without breaking legacy test doubles."""

    parameter_gamma = getattr(parameters, "gamma", None)
    if parameter_gamma is None:
        if protocol.protocol_version == "runtime-confirmatory-v5":
            raise ValueError(
                "runtime-confirmatory-v5 requires parameters.gamma for each cell"
            )
        return parameters
    if parameter_gamma == cell_gamma:
        return parameters

    cell_parameters = load_parameters(parameters_path, gamma=cell_gamma)
    if (
        protocol.protocol_version == "runtime-confirmatory-v5"
        and getattr(cell_parameters, "gamma", None) != cell_gamma
    ):
        raise ValueError(
            "runtime-confirmatory-v5 parameters.gamma does not match protocol cell gamma"
        )
    return cell_parameters


def iter_execution_plan(args: argparse.Namespace):
    """Yield one bound runtime cell at a time without retaining the shard plan."""

    binding = _active_release_binding(args)
    execution_snapshot = getattr(args, "_verified_execution_snapshot", None)
    if _snapshot_has_lock_binding(execution_snapshot):
        protocol = binding.protocol if binding is not None else load_runtime_protocol(
            args.protocol
        )
        cell_plan_lock = _snapshot_lock_projection(execution_snapshot)
    elif binding is not None:
        protocol = binding.protocol
        cell_plan_lock = _active_lock_projection(binding)
    else:
        if not args.protocol:
            raise ValueError("active execution requires an explicit release descriptor")
        protocol = load_runtime_protocol(args.protocol)
        if protocol.protocol_version == "runtime-confirmatory-v5":
            raise ValueError(
                "runtime-confirmatory-v5 execution requires an explicit release descriptor"
            )
        cell_plan_lock = _load_cell_plan_lock(args)
    parameters = load_parameters(args.parameters, gamma=args.gamma)
    if binding is not None and cell_plan_lock is None:
        raise ValueError("active release does not contain a validated v2 cell-plan lock")
    if protocol.protocol_version == "runtime-confirmatory-v5" and binding is None:
        if not getattr(args, "provenance_ledger", None):
            raise ValueError(
                "runtime-confirmatory-v5 requires --provenance-ledger"
            )
    if cell_plan_lock is not None:
        if (
            cell_plan_lock["cell_plan_family"]
            == ESTABLISHED_BASELINE_EXPLORATORY_FAMILY
        ):
            raise ValueError(
                "established-baseline exploratory releases must be executed by "
                "run_extension_baselines.py"
            )
        expected_protocol = cell_plan_lock.get("protocol_checksum")
        if expected_protocol != protocol.checksum:
            raise ValueError("protocol checksum does not match cell-plan lock")
        expected_registry = cell_plan_lock.get("method_registry_checksum")
        if expected_registry != method_registry_checksum(protocol):
            raise ValueError(
                "method registry checksum does not match cell-plan lock"
            )
        expected_parameter_file = cell_plan_lock.get(
            "parameters_file_checksum"
        )
        if (
            expected_parameter_file is not None
            and expected_parameter_file != parameters.file_checksum
        ):
            raise ValueError(
                "parameters file checksum does not match cell-plan lock"
            )
        if cell_plan_lock["cell_plan_family"] in SCALAR_PARAMETER_FAMILIES:
            expected_parameters = cell_plan_lock.get("parameters_checksum")
            if expected_parameters != parameters.checksum:
                raise ValueError(
                    "parameters checksum does not match primary cell-plan lock"
                )
        else:
            expected_parameters = cell_plan_lock.get("parameters_checksums")
            if not isinstance(expected_parameters, dict):
                raise ValueError(
                    "sensitivity cell-plan lock requires parameters_checksums"
                )
            measured_parameters = {
                f"{float(gamma):g}": load_parameters(
                    args.parameters, gamma=float(gamma)
                ).checksum
                for gamma in cell_plan_lock["gamma_values"]
            }
            if measured_parameters != expected_parameters:
                raise ValueError(
                    "sensitivity parameters checksums do not match gamma cells"
                )
    if args.compatibility:
        for path in args.manifest:
            manifest = EpisodeManifest.from_path(path)
            if manifest.evidence_class not in {"builder_smoke", "synthetic"}:
                raise ValueError(
                    "legacy-manifest compatibility is historical smoke only"
                )
        names = _resolve_method_names(args.methods)
        unknown = [name for name in names if name not in RUNNABLE_METHODS]
        if unknown:
            raise ValueError(f"unknown methods {unknown}")
        seen_manifest_ids = set()
        runs_root = Path(args.runs_root).resolve()
        for path in args.manifest:
            manifest = EpisodeManifest.from_path(path)
            if manifest.episode_id in seen_manifest_ids:
                raise ValueError(
                    f"duplicate planned compatibility episode: {manifest.episode_id}"
                )
            seen_manifest_ids.add(manifest.episode_id)
            episode = adapt_legacy(manifest, parameters)
            for name in names:
                trace_path = trace_path_for(
                    Path(args.runs_root), args.run_id, manifest.episode_id, name
                )
                if runs_root not in trace_path.resolve().parents:
                    raise ValueError("planned trace path escapes runs_root")
                yield (
                    manifest,
                    episode,
                    name,
                    trace_path,
                    None,
                )
        return

    if args.gamma is None:
        gamma_values = (
            tuple(cell_plan_lock["gamma_values"])
            if cell_plan_lock is not None
            else (protocol.primary_gamma,)
        )
    else:
        protocol.validate_gamma(args.gamma)
        if (
            cell_plan_lock is not None
            and args.gamma not in set(cell_plan_lock["gamma_values"])
        ):
            raise ValueError("gamma does not match cell-plan lock")
        gamma_values = (args.gamma,)
    names = _resolve_method_names(args.methods)
    unknown = [name for name in names if name not in RUNNABLE_METHODS]
    if unknown:
        raise ValueError(f"unknown methods {unknown}")
    locked_method_ids = (
        cell_plan_lock.get("method_ids") if cell_plan_lock is not None else None
    )
    if locked_method_ids is not None and set(names) != set(locked_method_ids):
        raise ValueError("methods do not match cell-plan lock")
    seen_manifest_ids = set()
    runs_root = Path(args.runs_root).resolve()
    selected_names = set(names)
    selected_gammas = set(gamma_values)
    preflight_plan_only = bool(getattr(args, "_preflight_plan_only", False))
    locked_cells = None
    if cell_plan_lock is not None and cell_plan_lock.get("schema_version") == "pact.cell-plan-lock/v2":
        locked_cells = {
            (
                item["manifest_id"],
                item["method_id"],
                float(item["gamma"]),
                int(item["seed_slot"]),
                int(item["repetition_index"]),
            )
            for item in cell_plan_lock.get("cell_keys", [])
        }
    for path in args.manifest:
        manifest = EpisodeManifest.from_path(path)
        manifest_file_checksum = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if manifest.episode_id in seen_manifest_ids:
            raise ValueError(f"duplicate planned episode: {manifest.episode_id}")
        seen_manifest_ids.add(manifest.episode_id)
        binder = getattr(manifest, "require_parameters_binding", None)
        if binder is not None:
            binder(parameters.file_checksum)
        allowed_evidence = {"candidate", "synthetic"}
        if args.pilot_blinded:
            allowed_evidence.add("pilot")
        if manifest.evidence_class == "confirmatory":
            _validate_frozen_gate_for_confirmatory(args)
            allowed_evidence.add("confirmatory")
        if manifest.evidence_class not in allowed_evidence:
            raise ValueError(
                f"manifest evidence_class={manifest.evidence_class!r} is not allowed; "
                "pass --pilot-blinded for non-confirmatory pilot evidence"
            )
        task_ids = (
            () if preflight_plan_only else tuple(sorted(manifest.demands()))
        )
        for cell in iter_protocol_cells(protocol, manifest.episode_id):
            if cell.method_id not in selected_names or cell.gamma not in selected_gammas:
                continue
            if locked_cells is not None and (
                cell.episode_id,
                cell.method_id,
                float(cell.gamma),
                int(cell.seed_slot),
                int(cell.repetition_index),
            ) not in locked_cells:
                continue
            cell_parameters = _parameters_for_cell(
                parameters, protocol, args.parameters, cell.gamma
            )
            if preflight_plan_only:
                runtime_spec = cell
                episode = None
            else:
                runtime_spec = RuntimeRunSpec.from_protocol(
                    protocol,
                    episode_id=manifest.episode_id,
                    task_ids=task_ids,
                    method_id=cell.method_id,
                    gamma=cell.gamma,
                    seed_slot=cell.seed_slot,
                    repetition_index=cell.repetition_index,
                )
                if _snapshot_has_lock_binding(execution_snapshot):
                    # The second iterator pass runs after startup preflight.  The
                    # mutable filesystem object is only an assertion here; the
                    # returned manifest is reconstructed from the immutable snapshot
                    # and is the only manifest allowed into adapt().
                    manifest = verify_execution_cell(
                        execution_snapshot,
                        expected_cell=_protocol_cell_key(cell),
                        expected_manifest=manifest,
                        parameters=cell_parameters,
                        expected_manifest_file_checksum=manifest_file_checksum,
                    )
                episode = adapt(
                    manifest, cell_parameters, runtime_spec=runtime_spec
                )
                if dataclasses.is_dataclass(episode) and hasattr(
                    episode, "manifest_file_checksum"
                ):
                    episode = dataclasses.replace(
                        episode, manifest_file_checksum=manifest_file_checksum
                    )
            trace_path = trace_path_for(
                Path(args.runs_root),
                args.run_id,
                manifest.episode_id,
                (
                    f"{cell.method_id}/gamma-{cell.gamma:g}/"
                    f"slot-{cell.seed_slot}/rep-{cell.repetition_index}"
                ),
            )
            resolved_trace = trace_path.resolve()
            if runs_root not in resolved_trace.parents:
                raise ValueError("planned trace path escapes runs_root")
            yield (
                manifest,
                episode,
                cell.method_id,
                trace_path,
                runtime_spec,
            )


def build_execution_plan(args: argparse.Namespace):
    """Compatibility wrapper for small tests and diagnostic callers.

    Production shard execution must use :func:`iter_execution_plan` so the complete
    shard is not retained in memory.
    """

    return list(iter_execution_plan(args))


def validate_existing_trace(
    trace_path: str | Path,
    episode,
    method: str,
    runtime_spec,
    *,
    run_id: str,
    cell_plan_lock: dict | None = None,
    execution_context: VerifiedExecutionContext | None = None,
    execution_snapshot: ExecutionPlanSnapshot | None = None,
    resource_contract: ResourceContract | None = None,
):
    """Validate a resumable trace's identity and terminal structure."""

    selected_spec = runtime_spec or getattr(episode, "runtime_spec", None)
    resume_lock = _canonical_resume_lock(execution_snapshot, cell_plan_lock)
    if _snapshot_has_lock_binding(execution_snapshot) and selected_spec is not None:
        verify_execution_cell(
            execution_snapshot,
            expected_cell=CellKey(
                episode.manifest.episode_id,
                method,
                selected_spec.gamma,
                selected_spec.seed_slot,
                selected_spec.repetition_index,
            ),
            expected_manifest=episode.manifest,
            runtime_spec=selected_spec,
            parameters=getattr(episode, "parameters", None),
            expected_manifest_file_checksum=getattr(
                episode, "manifest_file_checksum", None
            ),
        )
    events = list(read_trace(trace_path))
    if not events:
        raise ValueError(f"cannot resume empty trace: {trace_path}")
    first, last = events[0], events[-1]
    expected = {
        "run_id": run_id,
        "episode_id": episode.manifest.episode_id,
        "method": method,
        "manifest_checksum": episode.manifest.checksum(),
        "parameters_checksum": episode.parameters.checksum,
    }
    if selected_spec is not None:
        expected.update(
            {
                "seed": selected_spec.effective_seed,
                "seed_namespace": selected_spec.seed_namespace,
                "seed_slot": selected_spec.seed_slot,
                "activation_order_checksum": selected_spec.order_checksum,
                "runtime_protocol_version": selected_spec.protocol_version,
                "protocol_checksum": selected_spec.protocol_checksum,
                "repetition_index": selected_spec.repetition_index,
            }
        )
        if execution_snapshot is not None and not _snapshot_has_lock_binding(
            execution_snapshot
        ):
            verify_execution_cell(
                execution_snapshot,
                expected_cell=CellKey(
                    episode.manifest.episode_id,
                    method,
                    selected_spec.gamma,
                    selected_spec.seed_slot,
                    selected_spec.repetition_index,
                ),
                expected_manifest=episode.manifest,
                runtime_spec=selected_spec,
                parameters=getattr(episode, "parameters", None),
                expected_manifest_file_checksum=getattr(
                    episode, "manifest_file_checksum", None
                ),
            )
        elif execution_context is not None:
            verify_execution_boundary(
                execution_context,
                expected_cell=CellKey(
                    episode.manifest.episode_id,
                    method,
                    selected_spec.gamma,
                    selected_spec.seed_slot,
                    selected_spec.repetition_index,
                ),
                expected_manifest=episode.manifest,
                runtime_spec=selected_spec,
                parameters=getattr(episode, "parameters", None),
                expected_manifest_file_checksum=getattr(
                    episode, "manifest_file_checksum", None
                ),
            )
    if resource_contract is not None:
        expected["resource_contract_identity"] = resource_contract.identity
    for field, value in expected.items():
        if getattr(first, field, None) != value:
            raise ValueError(
                f"resume identity mismatch for {field}: "
                f"{getattr(first, field, None)!r} != {value!r}"
            )
    if resume_lock is not None:
        _validate_trace_lock_identity(first, resume_lock)
        assert_runtime_python_identity(
            {
                "implementation": resume_lock.get("python_implementation"),
                "version": resume_lock.get("python_version"),
            }
        )
    if first.event_type != "episode_started" or last.event_type != "episode_finished":
        raise ValueError(
            f"cannot resume incomplete trace: {trace_path} "
            "must start with episode_started and end with episode_finished"
        )
    return evaluate_trace(trace_path, episode)


def _cell_key(manifest, method: str, runtime_spec) -> tuple:
    if runtime_spec is None:
        return (manifest.episode_id, method)
    return (
        manifest.episode_id,
        method,
        float(runtime_spec.gamma),
        int(runtime_spec.seed_slot),
        int(runtime_spec.repetition_index),
    )


def _protocol_cell_key(cell) -> CellKey:
    return CellKey(
        manifest_id=cell.episode_id,
        method_id=cell.method_id,
        gamma=float(cell.gamma),
        seed_slot=int(cell.seed_slot),
        repetition_index=int(cell.repetition_index),
    )


def _method_for_cell(name: str, runtime_spec, *, episode_id: str):
    """Construct a method with the frozen context required by its backend."""

    factory = RUNNABLE_METHODS[name]
    if name == "ilp" and runtime_spec is not None:
        return factory(
            runtime_protocol=runtime_spec.loaded_protocol,
            episode_id=episode_id,
            seed_slot=runtime_spec.seed_slot,
            repetition_index=runtime_spec.repetition_index,
        )
    return factory()


def _runner_identity(cell_plan_lock: dict | None) -> tuple[str | None, dict[str, str]]:
    if cell_plan_lock is None:
        return None, {}
    environment_fields = (
        "cell_plan_id",
        "cell_plan_family",
        "cell_plan_checksum",
        "bundle_checksum",
        "manifest_list_checksum",
        "bundle_generation_revision",
        "execution_revision",
        "repo_tree_checksum",
        "analysis_revision",
        "execution_image",
        "package_lock_checksum",
        "package_set_checksum",
        "python_implementation",
        "python_version",
        "solver_identity_checksum",
        "inference_class",
    )
    missing = [
        field
        for field in environment_fields
        if not isinstance(cell_plan_lock.get(field), str)
        or not cell_plan_lock[field].strip()
    ]
    if missing:
        raise ValueError(
            f"cell-plan lock lacks trace environment identity {missing}"
        )
    assert_runtime_python_identity(
        {
            "implementation": cell_plan_lock["python_implementation"],
            "version": cell_plan_lock["python_version"],
        }
    )
    optional_fields = (
        "selection_identity_sha256",
        "selection_lock_checksum",
    )
    environment = {field: str(cell_plan_lock[field]) for field in environment_fields}
    environment.update(
        {
            field: str(cell_plan_lock[field])
            for field in optional_fields
            if isinstance(cell_plan_lock.get(field), str)
            and cell_plan_lock[field].strip()
        }
    )
    return (
        str(cell_plan_lock["trace_schema_version"]),
        environment,
    )


def _isolated_ilp_worker(
    episode,
    trace_path: str,
    runtime_spec,
    run_id: str,
    cell_plan_lock: dict | None,
    execution_evidence: dict | None,
    connection,
    resource_contract_payload: dict | None = None,
    execution_snapshot: ExecutionPlanSnapshot | None = None,
) -> None:
    """Run one production ILP cell in a disposable process.

    PuLP builds a large cyclic object graph for N=32.  A long-lived shard process
    may retain that allocator heap even after the Python objects are unreachable.
    Process isolation makes reclamation an operating-system guarantee without
    changing the frozen method, solver controls, trace, or evaluator.
    """

    try:
        if execution_snapshot is not None and not isinstance(
            execution_snapshot, ExecutionPlanSnapshot
        ):
            raise ValueError("ILP worker received an invalid execution snapshot")
        execution_context = None
        if execution_snapshot is None and execution_evidence is not None:
            # Compatibility for older direct worker callers.  The active shard
            # path passes execution_snapshot and never enters this branch.
            execution_context = VerifiedExecutionContext.from_payload(execution_evidence)
            execution_snapshot = verify_execution_boundary(
                execution_context,
                expected_cell=CellKey(
                    episode.manifest.episode_id,
                    "ilp",
                    runtime_spec.gamma,
                    runtime_spec.seed_slot,
                    runtime_spec.repetition_index,
                ),
                expected_manifest=episode.manifest,
                runtime_spec=runtime_spec,
                parameters=getattr(episode, "parameters", None),
                expected_manifest_file_checksum=getattr(
                    episode, "manifest_file_checksum", None
                ),
            )
        if execution_snapshot is None and isinstance(cell_plan_lock, dict):
            if any(
                cell_plan_lock.get(field) == "pact.cell-plan-lock/v2"
                for field in ("schema", "schema_version", "lock_schema_version")
            ):
                raise ValueError(
                    "active v5 worker requires a verified execution snapshot"
                )
        if execution_snapshot is not None:
            if isinstance(execution_snapshot, ExecutionPlanSnapshot):
                verify_execution_cell(
                    execution_snapshot,
                    expected_cell=CellKey(
                        episode.manifest.episode_id,
                        "ilp",
                        runtime_spec.gamma,
                        runtime_spec.seed_slot,
                        runtime_spec.repetition_index,
                    ),
                    expected_manifest=episode.manifest,
                    runtime_spec=runtime_spec,
                    parameters=getattr(episode, "parameters", None),
                    expected_manifest_file_checksum=getattr(
                        episode, "manifest_file_checksum", None
                    ),
                )
            validate_worker_lock_identity(execution_snapshot, cell_plan_lock)
            trace_schema_version, environment_identity = (
                canonical_worker_runner_identity(execution_snapshot)
            )
        else:
            trace_schema_version, environment_identity = _runner_identity(
                cell_plan_lock
            )
        runner = AllocationRunner(
            episode,
            run_id=run_id,
            runtime_spec=runtime_spec,
            trace_schema_version=trace_schema_version,
            environment_identity=environment_identity,
            execution_context=execution_context,
            execution_snapshot=execution_snapshot,
            resource_contract=(
                None
                if resource_contract_payload is None
                else resource_contract_from_payload(resource_contract_payload)
            ),
        )
        runner.run(
            _method_for_cell(
                "ilp",
                runtime_spec,
                episode_id=episode.manifest.episode_id,
            ),
            trace_path,
        )
        connection.send({"ok": True})
    except Exception as error:
        try:
            connection.send(
                {"ok": False, "error": type(error).__name__}
            )
        except (BrokenPipeError, EOFError, OSError):
            pass
    finally:
        connection.close()


def _requires_cell_isolation(name: str, runtime_spec) -> bool:
    """Return whether a cell needs production ILP process isolation."""

    return name == "ilp" and runtime_spec is not None


def _ilp_lifecycle_watchdog_seconds(runtime_spec) -> float:
    """Bound the disposable process that owns model construction and solving.

    The solver report enforces the frozen process budget from the start of model
    construction.  This outer grace is only for process startup/result transport and
    guarantees a wedged builder cannot block an entire shard indefinitely.
    """

    try:
        process_limit = float(runtime_spec.solver_config["process_time_limit_seconds"])
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(
            "production ILP cell lacks process_time_limit_seconds"
        ) from error
    if process_limit <= 0:
        raise ValueError("ILP process_time_limit_seconds must be positive")
    return process_limit + ILP_LIFECYCLE_WATCHDOG_GRACE_SECONDS


def _run_missing_cell(
    episode,
    name: str,
    trace_path: Path,
    runtime_spec,
    *,
    run_id: str,
    cell_plan_lock: dict | None = None,
    execution_context: VerifiedExecutionContext | None = None,
    execution_snapshot: ExecutionPlanSnapshot | None = None,
    resource_contract: ResourceContract | None = None,
):
    """Execute a missing cell, isolating production ILP allocator state."""

    # RuntimeRunSpec deliberately contains immutable mapping proxies.  POSIX fork
    # preserves those objects without serializing (and copy-on-write avoids a second
    # N=32 episode in memory).  Windows has no fork, so native compatibility keeps the
    # prior in-process path; the frozen distributed benchmark runs in Linux Docker.
    can_fork = "fork" in multiprocessing.get_all_start_methods()
    if not _requires_cell_isolation(name, runtime_spec) or not can_fork:
        if execution_snapshot is not None:
            trace_schema_version, environment_identity = canonical_worker_runner_identity(
                execution_snapshot
            )
        else:
            trace_schema_version, environment_identity = _runner_identity(
                cell_plan_lock
            )
        runner = AllocationRunner(
            episode,
            run_id=run_id,
            runtime_spec=runtime_spec,
            trace_schema_version=trace_schema_version,
            environment_identity=environment_identity,
            execution_context=execution_context,
            execution_snapshot=execution_snapshot,
            resource_contract=resource_contract,
        )
        outcome = runner.run(
            _method_for_cell(
                name,
                runtime_spec,
                episode_id=episode.manifest.episode_id,
            ),
            trace_path,
        )
        return evaluate_trace(outcome.trace_path, episode)

    context = multiprocessing.get_context("fork")
    parent_connection, child_connection = context.Pipe(duplex=False)
    process = context.Process(
        target=_isolated_ilp_worker,
        args=(
            episode,
            str(trace_path),
            runtime_spec,
            run_id,
            cell_plan_lock,
            (
                None
                if execution_snapshot is not None or execution_context is None
                else execution_context.to_payload()
            ),
            child_connection,
            None if resource_contract is None else resource_contract.to_payload(),
            execution_snapshot,
        ),
        name="pact-ilp-cell-worker",
    )
    try:
        process.start()
        child_connection.close()
        watchdog_seconds = _ilp_lifecycle_watchdog_seconds(runtime_spec)
        process.join(timeout=watchdog_seconds)
        if process.is_alive():
            process.terminate()
            process.join(timeout=1.0)
            if process.is_alive():
                process.kill()
                process.join(timeout=1.0)
            raise ValueError(
                "isolated ILP cell exceeded the full-lifecycle watchdog "
                f"({watchdog_seconds:g}s including supervision grace)"
            )
        exit_code = process.exitcode
        if exit_code != 0:
            raise ValueError(
                f"isolated ILP cell exited with code {exit_code}"
            )
        payload = (
            parent_connection.recv()
            if parent_connection.poll(0.5)
            else None
        )
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            error_name = (
                payload.get("error", "MissingResult")
                if isinstance(payload, dict)
                else "MissingResult"
            )
            raise ValueError(f"isolated ILP cell failed: {error_name}")
        return evaluate_trace(trace_path, episode)
    finally:
        try:
            child_connection.close()
        except OSError:
            pass
        try:
            parent_connection.close()
        except OSError:
            pass
        if process.is_alive():
            process.terminate()
            process.join(timeout=1.0)
            if process.is_alive():
                process.kill()
                process.join(timeout=1.0)
        try:
            process.close()
        except (OSError, ValueError):
            pass


def _journal_path(args: argparse.Namespace) -> Path:
    return Path(args.journal) if args.journal else Path(f"{args.output}.journal.jsonl")


def _append_journal_record(
    path: Path,
    key: tuple,
    row: dict,
    *,
    run_binding: dict | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"cell_key": list(key), "row": row}
    if run_binding is not None:
        payload["run_binding"] = dict(run_binding)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _journal_records(path: Path):
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                raise ValueError(f"journal line {line_number} is blank")
            try:
                record = json.loads(line)
                key = tuple(record["cell_key"])
                row = record["row"]
            except (TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
                raise ValueError(f"invalid journal record at line {line_number}") from error
            if not isinstance(row, dict):
                raise ValueError(f"journal row at line {line_number} is not an object")
            yield key, row


def _locked_journal_records(path: Path, expected_binding: dict):
    """Read only journals carrying the complete new run binding."""

    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                raise ValueError(f"journal line {line_number} is blank")
            try:
                record = json.loads(line)
                key = tuple(record["cell_key"])
                row = record["row"]
                binding = record["run_binding"]
            except (TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
                raise ValueError(
                    "locked resume requires a journal run_binding on every record "
                    f"(line {line_number})"
                ) from error
            if not isinstance(row, dict) or not isinstance(binding, dict):
                raise ValueError(f"invalid locked journal record at line {line_number}")
            if binding != expected_binding:
                raise ValueError(
                    f"resume journal binding mismatch at line {line_number}"
                )
            yield key, row


def _rebuild_csv_from_journal(
    journal: Path,
    output: Path,
    *,
    expected_binding: dict | None = None,
) -> None:
    if not journal.exists():
        return
    temporary = output.with_name(output.name + ".rebuild.tmp")
    records = (
        _locked_journal_records(journal, expected_binding)
        if expected_binding is not None
        else _journal_records(journal)
    )
    rows_to_csv((row for _key, row in records), temporary)
    os.replace(temporary, output)


def _preflight_streaming_plan(args: argparse.Namespace) -> tuple[int, int, list[Path]]:
    """Validate a plan without retaining its manifests, episodes, or specs."""

    binding = _active_release_binding(args)
    lock = (
        _active_lock_projection(binding)
        if binding is not None
        else _load_cell_plan_lock(args)
    )
    if lock is not None:
        _lock_binding(args, lock)
    _reject_ledger_run(args)
    seen: set[tuple] = set()
    occupied_count = 0
    occupied_sample: list[Path] = []
    planned_count = 0
    observed_methods: set[str] = set()
    observed_manifests: set[str] = set()
    observed_gammas: set[float] = set()
    if binding is not None:
        args._preflight_plan_only = True
    try:
        for manifest, _episode, method, trace_path, runtime_spec in iter_execution_plan(args):
            key = _cell_key(manifest, method, runtime_spec)
            if key in seen:
                raise ValueError(f"duplicate execution cell: {key!r}")
            seen.add(key)
            planned_count += 1
            observed_methods.add(method)
            observed_manifests.add(manifest.episode_id)
            if runtime_spec is not None:
                observed_gammas.add(float(runtime_spec.gamma))

            paths = [trace_path]
            legacy_path = (
                Path(args.runs_root) / args.run_id / manifest.episode_id / method / "events.jsonl"
            )
            if legacy_path != trace_path:
                paths.append(legacy_path)
            for path in paths:
                if path.exists():
                    occupied_count += 1
                    if len(occupied_sample) < 5:
                        occupied_sample.append(path)
    finally:
        if binding is not None:
            del args._preflight_plan_only
    if lock is not None:
        observed = {
            "methods": observed_methods,
            "manifests": observed_manifests,
            "gammas": observed_gammas,
            "cell_count": planned_count,
            "cell_keys": seen,
        }
        _validate_locked_cells(args, lock, observed)
    if binding is not None:
        requested_cells = tuple(
            CellKey(
                manifest_id=key[0],
                method_id=key[1],
                gamma=key[2],
                seed_slot=key[3],
                repetition_index=key[4],
            )
            for key in seen
        )
        args._verified_execution_context = create_verified_execution_context(
            binding,
            args.manifest,
            requested_cells,
            parameters_path=args.parameters,
        )
        expected_manifest_checksums = lock.get("manifest_checksums")
        if expected_manifest_checksums is not None:
            observed_manifest_checksums = {
                str(record["path"]): str(record["sha256"])
                for record in args._verified_execution_context.authorized_manifest_records
            }
            if expected_manifest_checksums != observed_manifest_checksums:
                raise ValueError("manifest checksums do not match cell-plan lock")
        # Revalidate the complete release/cell plan exactly once. All later
        # cell and worker boundaries use this verified authorization snapshot.
        args._verified_execution_snapshot = revalidate_execution_plan(
            args._verified_execution_context
        )
    return planned_count, occupied_count, occupied_sample


def _run_resumable(args: argparse.Namespace) -> int:
    resource_contract = _resource_contract(args)
    binding = _active_release_binding(args)
    lock = (
        _active_lock_projection(binding)
        if binding is not None
        else _load_cell_plan_lock(args)
    )
    execution_context = getattr(args, "_verified_execution_context", None)
    execution_snapshot = getattr(args, "_verified_execution_snapshot", None)
    if binding is not None and not isinstance(
        execution_snapshot, ExecutionPlanSnapshot
    ):
        raise ValueError("active execution requires a verified execution snapshot")
    if _snapshot_has_lock_binding(execution_snapshot):
        # Validate the caller-visible projection once, then discard it.  All
        # journal and resume provenance below is derived from the immutable
        # snapshot, before any trace is read or CSV is rebuilt.
        lock = _canonical_resume_lock(execution_snapshot, lock)
    run_binding = _lock_binding(args, lock) if lock is not None else None
    _validate_active_v5_resume_journal(args, binding, run_binding)
    _reject_ledger_run(args)
    journal = _journal_path(args)
    output = Path(args.output)
    if (
        (not journal.exists() or not journal.stat().st_size)
        and output.exists()
        and output.stat().st_size
    ):
        print(
            "resume failed: output exists without its journal; choose a new output "
            "path or restore the matching journal",
            file=sys.stderr,
        )
        return 2
    _rebuild_csv_from_journal(
        journal, output, expected_binding=run_binding
    )
    records = iter(
        (_locked_journal_records(journal, run_binding) if lock is not None else _journal_records(journal))
        or ()
    )
    expected_record = next(records, None)
    cells = 0
    evidence_classes = set()
    try:
        for manifest, episode, name, trace_path, runtime_spec in iter_execution_plan(args):
            key = _cell_key(manifest, name, runtime_spec)
            if expected_record is not None:
                recorded_key, recorded_row = expected_record
                if recorded_key != key:
                    raise ValueError(
                        "resume journal order/key mismatch: "
                        f"{recorded_key!r} != {key!r}"
                    )
                row = validate_existing_trace(
                    trace_path,
                    episode,
                    name,
                    runtime_spec,
                    run_id=args.run_id,
                    cell_plan_lock=lock,
                    execution_context=execution_context,
                    execution_snapshot=execution_snapshot,
                    resource_contract=resource_contract,
                )
                if row.as_dict() != recorded_row:
                    raise ValueError(
                        f"resume journal row does not match trace: {trace_path}"
                    )
                expected_record = next(records, None)
            else:
                legacy_path = (
                    Path(args.runs_root) / args.run_id / manifest.episode_id / name / "events.jsonl"
                )
                if legacy_path.exists() and legacy_path != trace_path:
                    raise ValueError(
                        f"legacy trace collides with resumable cell: {legacy_path}"
                    )
                if trace_path.exists():
                    row = validate_existing_trace(
                        trace_path,
                        episode,
                        name,
                        runtime_spec,
                        run_id=args.run_id,
                        cell_plan_lock=lock,
                        execution_context=execution_context,
                        execution_snapshot=execution_snapshot,
                        resource_contract=resource_contract,
                    )
                else:
                    row = _run_missing_cell(
                        episode,
                        name,
                        trace_path,
                        runtime_spec,
                        run_id=args.run_id,
                        cell_plan_lock=lock,
                        execution_context=execution_context,
                        execution_snapshot=execution_snapshot,
                        resource_contract=resource_contract,
                    )
                row_dict = row.as_dict()
                _append_journal_record(
                    journal,
                    key,
                    row_dict,
                    run_binding=run_binding,
                )
                append_episode_row(row_dict, output)
            evidence_classes.add(manifest.evidence_class)
            cells += 1
    except TraceAlreadyExists as error:
        print(f"resume failed: {error}", file=sys.stderr)
        return 3
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"resume failed: {error}", file=sys.stderr)
        return 2
    if expected_record is not None:
        print(
            "resume failed: journal contains records outside the requested plan",
            file=sys.stderr,
        )
        return 2
    print(f"completed cells : {cells}")
    print(f"checkpoint      : {journal}")
    print(f"episode rows    : {output}")
    print(f"evidence        : {sorted(evidence_classes)}")
    return 0


def trace_path_for(runs_root: Path, run_id: str, episode_id: str, method: str) -> Path:
    """Where one (episode, method) run writes its canonical trace."""

    return runs_root / run_id / episode_id / method / "events.jsonl"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.resume:
        try:
            _preflight_streaming_plan(args)
        except (OSError, TypeError, ValueError, KeyError) as error:
            print(f"preflight failed: {error}", file=sys.stderr)
            return 2
        return _run_resumable(args)
    try:
        planned_count, occupied_count, occupied_sample = _preflight_streaming_plan(args)
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(f"preflight failed: {error}", file=sys.stderr)
        return 2
    if occupied_count:
        print(
            f"{occupied_count} of {planned_count} planned traces already exist under "
            f"run id {args.run_id!r}:",
            file=sys.stderr,
        )
        for path in occupied_sample:
            print(f"  {path}", file=sys.stderr)
        if occupied_count > len(occupied_sample):
            print(f"  ... and {occupied_count - len(occupied_sample)} more", file=sys.stderr)
        print(
            "\nNothing was run and no trace was written. Raw traces are append-only: "
            "pass a new --run-id. Derived CSV under artifact/results/ may be "
            "regenerated freely.",
            file=sys.stderr,
        )
        return 3
    return _run_resumable(args)


if __name__ == "__main__":
    raise SystemExit(main())
