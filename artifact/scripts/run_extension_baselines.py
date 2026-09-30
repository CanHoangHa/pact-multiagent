"""Run additive established baselines on one unchanged manifest set into a new output root.

With ``--release`` the active release and manifest set are revalidated before the
extension run.  Extension cells are deliberately written outside the frozen cell
plan; the primary/ablation registry and its lock are never modified.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import fields
import hashlib
import importlib.metadata
import json
import platform
import os
import sys
from uuid import uuid4
from pathlib import Path

try:  # The confirmatory runner executes inside the pinned Linux image.
    import fcntl
except ImportError:  # pragma: no cover - importability for non-POSIX tooling
    fcntl = None

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "artifact"))

from pact_artifact.coordination import (  # noqa: E402
    ALNSMethod,
    AllocationRunner,
    PactMethod,
    evaluate_trace,
    extension_episode,
    extension_output_path,
    load_parameters,
    validate_extension_output_root,
)
from pact_artifact.coordination.runner import ExtensionExecutionIdentity  # noqa: E402
from pact_artifact.coordination.provenance import canonical_json_sha256  # noqa: E402
from pact_artifact.coordination.source_identity import (  # noqa: E402
    execution_revision, tracked_tree_sha256,
)
from pact_artifact.coordination.trace import RunIdentity, read_trace  # noqa: E402
from pact_artifact.coordination.trace.schema import TRACE_SCHEMA_VERSION  # noqa: E402
from pact_artifact.coordination.baselines.alns import ALNSConfig  # noqa: E402
from pact_artifact.coordination.baselines.dgls import DGLSConfig  # noqa: E402
from pact_artifact.coordination.baselines.dgls import clear_static_cache  # noqa: E402
from pact_artifact.coordination.methods.dgls import DGLSMethod  # noqa: E402
from pact_artifact.coordination.execution_context import (  # noqa: E402
    canonical_worker_runner_identity,
    create_verified_execution_context,
    load_active_release,
    revalidate_execution_plan,
)
from pact_artifact.coordination.cell_plan_families import (  # noqa: E402
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
)
from pact_artifact.coordination.extension_contract import (  # noqa: E402
    ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES,
    ESTABLISHED_BASELINE_EXTENSION_METHODS,
    validate_established_baseline_extension_contract,
)
from pact_artifact.coordination.protocol import (  # noqa: E402
    extension_method_registry_checksum,
    load_runtime_protocol,
)
from pact_artifact.coordination.workload.manifest import EpisodeManifest  # noqa: E402


FROZEN_EXTENSION_CONFIG_HASHES = ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES
CONFIRMATORY_EXTENSION_METHODS = ESTABLISHED_BASELINE_EXTENSION_METHODS
_BATCH_LOCK_NAME = ".extension-batch.lock"


def _validate_method_selection(
    names: tuple[str, ...], *, confirmatory: bool
) -> None:
    if not names or len(names) != len(set(names)):
        raise SystemExit("extension methods must be nonempty and unique")
    if confirmatory and names != CONFIRMATORY_EXTENSION_METHODS:
        raise SystemExit(
            "active confirmatory extension requires methods exactly "
            "pact,alns,dgls in that order"
        )


def _validate_locked_extension_contract(
    lock_payload: dict[str, object],
    *,
    protocol,
    names: tuple[str, ...],
    config_hashes: dict[str, str],
    manifest_count: int,
) -> dict[str, object] | None:
    plan = lock_payload.get("cell_plan")
    if not isinstance(plan, dict):
        raise SystemExit("active release lock lacks a cell plan")
    if plan.get("cell_plan_family") != ESTABLISHED_BASELINE_EXPLORATORY_FAMILY:
        return None
    provenance = plan.get("provenance")
    if not isinstance(provenance, dict):
        raise SystemExit("active release lock lacks cell-plan provenance")
    registries = {
        method_id: extension_method_registry_checksum(
            protocol,
            bound_method_id=method_id,
            method_config_hash=config_hashes[method_id],
        )
        for method_id in ("alns", "dgls")
    }
    contract = validate_established_baseline_extension_contract(
        provenance.get("extension_contract"),
        manifest_count=manifest_count,
        gamma=float(protocol.primary_gamma),
        method_registry_sha256=registries,
    )
    if names != tuple(contract["methods"]):
        raise SystemExit(
            "exploratory established-baseline methods do not match the release lock"
        )
    return contract


def _release_metadata(release_binding, execution_evidence) -> dict[str, object] | None:
    """Build metadata from the validated release and its execution evidence."""

    if release_binding is None:
        return None
    return {
        "path": str(release_binding.release_path),
        "release_id": release_binding.release.payload["release_id"],
        "release_checksum": release_binding.release.checksum,
        "execution_evidence_plan_checksum": execution_evidence.plan_checksum,
        # VerifiedExecutionContext intentionally does not duplicate the family.
        # validate_release_lock_pair already binds this validated release field
        # to the cell-plan lock, so the release descriptor is authoritative here.
        "cell_plan_family": release_binding.release.payload["cell_plan_family"],
        "inference_class": execution_evidence.inference_class,
        "selection_identity_sha256": (
            execution_evidence.selection_identity_sha256
        ),
        "selection_lock_checksum": execution_evidence.selection_lock_checksum,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest-list", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--protocol", default="artifact/configs/runtime_protocol.yaml")
    parser.add_argument(
        "--release",
        help="active release descriptor; required for runtime-confirmatory-v5",
    )
    parser.add_argument("--methods", default="pact,alns")
    parser.add_argument("--alns-config", default="artifact/configs/methods/alns.yaml")
    parser.add_argument("--dgls-config", default="artifact/configs/methods/dgls.yaml")
    parser.add_argument("--seed-slot", type=int, default=0)
    parser.add_argument("--repetition-index", type=int, default=0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--readiness-manifest-list",
        help=(
            "separate outcome-independent stratified smoke list; this produces "
            "readiness-only evidence that cannot be merged into the scientific batch"
        ),
    )
    parser.add_argument(
        "--stop-after-cells",
        type=int,
        help=(
            "readiness-only bound; stop successfully after this many durable cells "
            "and resume the same batch later without this option"
        ),
    )
    return parser.parse_args()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_manifest_list(path: str | Path) -> list[str]:
    return [
        line.strip()
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _package_set_sha256() -> str:
    packages = sorted(
        (distribution.metadata["Name"].lower().replace("_", "-"), distribution.version)
        for distribution in importlib.metadata.distributions()
        if distribution.metadata.get("Name")
    )
    return canonical_json_sha256(packages)


def _read_journal(path: Path) -> dict[tuple[object, ...], dict[str, object]]:
    completed: dict[tuple[object, ...], dict[str, object]] = {}
    if not path.exists():
        return completed
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"invalid extension journal line {line_number}") from error
            if not isinstance(record, dict) or record.get("status") != "completed":
                raise ValueError(f"invalid extension journal record {line_number}")
            key = record.get("cell_key")
            if (not isinstance(key, list) or len(key) != 5
                    or not isinstance(key[0], str) or not isinstance(key[1], str)
                    or not isinstance(key[2], (int, float)) or isinstance(key[2], bool)
                    or not isinstance(key[3], int) or isinstance(key[3], bool)
                    or not isinstance(key[4], int) or isinstance(key[4], bool)):
                raise ValueError(f"invalid extension journal cell key {line_number}")
            cell = tuple(key)
            if cell in completed:
                raise ValueError(f"duplicate extension journal cell {cell}")
            completed[cell] = record
    return completed


def _append_journal(path: Path, record: dict[str, object]) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def _exclusive_batch_lock(output_root: Path):
    """Hold a non-blocking single-writer lock for one extension output root."""

    if fcntl is None:
        raise SystemExit("extension batch locking requires the pinned POSIX runtime")
    lock_path = output_root / _BATCH_LOCK_NAME
    stream = lock_path.open("a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SystemExit(
                f"extension output root already has an active writer: {output_root}"
            ) from error
        stream.seek(0)
        stream.truncate()
        stream.write(json.dumps({"pid": os.getpid()}, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
        yield
    finally:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()


def _validate_completed_trace(path: Path, runner: AllocationRunner, episode, expected_hash: str | None) -> dict[str, object]:
    if not path.is_file():
        raise ValueError(f"completed extension trace is missing: {path}")
    observed_hash = _sha256_file(path)
    if expected_hash is not None and observed_hash != expected_hash:
        raise ValueError(f"extension trace checksum mismatch: {path}")
    first = last = terminal = None
    for event in read_trace(path):
        if first is None:
            first = event
        if event.event_type in {"method_converged", "method_terminated"}:
            terminal = event
        last = event
    if first is None or first.event_type != "episode_started" or last.event_type != "episode_finished":
        raise ValueError(f"extension trace is incomplete: {path}")
    if last.metadata.get("status") != "completed":
        raise ValueError(f"extension trace did not complete: {path}")
    expected = runner.identity_for(runner.runtime_spec.method_id)
    for field in fields(RunIdentity):
        name = field.name
        if first.schema_version != TRACE_SCHEMA_VERSION and name not in {
            "run_id", "episode_id", "method", "seed", "manifest_checksum",
            "parameters_checksum", "seed_namespace", "seed_slot",
            "activation_order_checksum", "runtime_protocol_version",
            "protocol_checksum", "repetition_index", "construction_seed",
            "construction_activation_order_checksum", "trace_schema_version",
        }:
            continue
        if name == "trace_schema_version":
            actual = first.schema_version
        else:
            actual = getattr(first, name)
        if actual != getattr(expected, name):
            raise ValueError(f"extension trace identity mismatch for {name}: {path}")
    row = evaluate_trace(path, episode)
    if terminal is None:
        raise ValueError(f"extension trace has no method terminal event: {path}")
    return {
        "trace_sha256": observed_hash,
        "modeled_social_cost": row.modeled_social_cost,
        "termination": terminal.metadata["termination"],
        "decisions": terminal.metadata["decisions"],
    }


def main() -> int:
    args = parse_args()
    if args.stop_after_cells is not None and args.stop_after_cells < 1:
        raise SystemExit("--stop-after-cells must be positive")
    if args.stop_after_cells is not None and args.readiness_manifest_list:
        raise SystemExit(
            "--stop-after-cells cannot be combined with a stratified readiness list"
        )
    output_root = validate_extension_output_root(args.output_root, repo_root=ROOT)
    output_root.mkdir(parents=True, exist_ok=True)
    with _exclusive_batch_lock(output_root):
        return _main_locked(args, output_root)


def _main_locked(args: argparse.Namespace, output_root: Path) -> int:
    release_binding = None
    execution_evidence = None
    execution_snapshot = None
    runner_trace_schema = None
    runner_environment = None
    authority_manifest_paths = _read_manifest_list(args.manifest_list)
    if args.release:
        release_binding = load_active_release(args.release, repo_root=ROOT)
        protocol = release_binding.protocol
        execution_evidence = create_verified_execution_context(
            release_binding,
            authority_manifest_paths,
            parameters_path=args.parameters,
        )
        # Revalidate once at startup.  The extension solver receives only the
        # canonical manifest objects below; it never receives release authority.
        execution_snapshot = revalidate_execution_plan(execution_evidence)
        runner_trace_schema, runner_environment = canonical_worker_runner_identity(
            execution_snapshot
        )
    else:
        protocol = load_runtime_protocol(args.protocol)
    if protocol.protocol_version == "runtime-confirmatory-v5" and release_binding is None:
        raise SystemExit("runtime-confirmatory-v5 requires --release")
    parameters_path = Path(args.parameters)
    names = tuple(name.strip() for name in args.methods.split(",") if name.strip())
    _validate_method_selection(names, confirmatory=release_binding is not None)
    dependency_error = None
    installed_alns = None
    if "alns" in names:
        try:
            installed_alns = importlib.metadata.version("alns")
        except importlib.metadata.PackageNotFoundError as error:
            dependency_error = "ALNS extension requested but alns==7.0.0 is not installed"
        if installed_alns is not None and installed_alns != "7.0.0":
            dependency_error = f"ALNS extension requires alns==7.0.0, found {installed_alns}"
    alns_config = ALNSConfig.from_yaml(args.alns_config)
    dgls_config = DGLSConfig.from_yaml(args.dgls_config)
    factories = {
        "pact": PactMethod,
        "alns": lambda: ALNSMethod(config=alns_config),
        "dgls": lambda: DGLSMethod(config=dgls_config),
    }
    unknown = sorted(set(names) - set(factories))
    if unknown:
        raise SystemExit(f"unknown extension methods: {unknown}")
    if release_binding is not None:
        observed_config_hashes = {
            "alns": alns_config.config_hash,
            "dgls": dgls_config.config_hash,
        }
        for method_id in set(names) & set(FROZEN_EXTENSION_CONFIG_HASHES):
            expected_hash = FROZEN_EXTENSION_CONFIG_HASHES[method_id]
            if observed_config_hashes[method_id] != expected_hash:
                raise SystemExit(
                    f"confirmatory {method_id} config hash is not frozen: "
                    f"expected {expected_hash}, found {observed_config_hashes[method_id]}"
                )

    manifest_paths = (
        _read_manifest_list(args.readiness_manifest_list)
        if args.readiness_manifest_list
        else authority_manifest_paths
    )
    if not manifest_paths or len({str(Path(raw).resolve()) for raw in manifest_paths}) != len(manifest_paths):
        raise SystemExit("extension manifest list must be nonempty and unique")
    authority_resolved = {str(Path(raw).resolve()) for raw in authority_manifest_paths}
    requested_resolved = {str(Path(raw).resolve()) for raw in manifest_paths}
    if not requested_resolved.issubset(authority_resolved):
        raise SystemExit("readiness manifest list is outside the release-authorized set")
    extension_contract = (
        None
        if release_binding is None
        else _validate_locked_extension_contract(
            release_binding.lock.payload,
            protocol=protocol,
            names=names,
            config_hashes=observed_config_hashes,
            manifest_count=len(authority_manifest_paths),
        )
    )
    if release_binding is not None:
        locked_cells = release_binding.lock.payload["cell_keys"]
        cell_controls = tuple(
            sorted(
                {
                    (
                        float(cell["gamma"]),
                        int(cell["seed_slot"]),
                        int(cell["repetition_index"]),
                    )
                    for cell in locked_cells
                }
            )
        )
    else:
        cell_controls = ((protocol.primary_gamma, args.seed_slot, args.repetition_index),)

    manifest_identities = []
    manifest_ids: set[str] = set()
    for raw in manifest_paths:
        manifest_path = Path(raw).resolve()
        manifest = EpisodeManifest.from_path(manifest_path)
        if manifest.episode_id in manifest_ids:
            raise SystemExit(f"duplicate extension episode ID: {manifest.episode_id}")
        manifest_ids.add(manifest.episode_id)
        manifest_identities.append({
            "path": str(manifest_path),
            "content_checksum": manifest.checksum(),
            "file_checksum": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        })

    source_revision = execution_revision(ROOT)
    source_tree = tracked_tree_sha256(ROOT)
    package_lock_checksum = _sha256_file(ROOT / "uv.lock")
    execution_image = os.environ.get("PACT_EXECUTION_IMAGE", "")
    package_set_checksum = _package_set_sha256()
    extension_identity = None
    if release_binding is not None:
        extension_identity = ExtensionExecutionIdentity(
            revision=source_revision,
            tree_sha256=source_tree,
            image_id=execution_image,
            package_lock_sha256=package_lock_checksum,
            package_set_sha256=package_set_checksum,
        )
    config_identity = {
        "alns": {"hash": alns_config.config_hash, "path": str(Path(args.alns_config))},
        "dgls": {"hash": dgls_config.config_hash, "path": str(Path(args.dgls_config))},
    }
    run_identity = {
        "protocol_checksum": protocol.checksum,
        "methods": list(names),
        "manifest_paths": manifest_paths,
        "manifest_identities": manifest_identities,
        "cell_controls": [list(control) for control in cell_controls],
        "source_revision": source_revision,
        "repo_tree_sha256": source_tree,
        "lock_checksum": package_lock_checksum,
        "package_set_checksum": package_set_checksum,
        "config_identity": config_identity,
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "execution_image": execution_image or "unknown",
        "alns_version": installed_alns,
        "dgls_reference_repository": "https://github.com/ycdeng-ntu/DGLS",
        "dgls_reference_commit": "0c4bc46f715d735e1b52f48538ae45220e515938",
        "dgls_license_finding": "no explicit reuse license found; clean-room implementation",
        "batch_kind": (
            "stratified_readiness_smoke"
            if args.readiness_manifest_list
            else "scientific_extension"
        ),
        "readiness_manifest_list_sha256": (
            _sha256_file(Path(args.readiness_manifest_list))
            if args.readiness_manifest_list
            else None
        ),
    }
    metadata_path = output_root / "extension-metadata.json"
    journal_path = output_root / "extension-cells.journal.jsonl"
    readiness_sample_path = output_root / "extension-readiness-sample.json"
    if metadata_path.exists():
        if not args.resume:
            raise SystemExit("existing extension batch requires --resume")
        existing = json.loads(metadata_path.read_text(encoding="utf-8"))
        if existing.get("schema") != "pact.established-baseline-extension/v4":
            raise SystemExit("existing extension batch uses an incompatible metadata schema")
        if existing.get("run_identity") != run_identity:
            raise SystemExit("existing extension batch has incompatible scientific identity")
    elif any(path.name != _BATCH_LOCK_NAME for path in output_root.iterdir()):
        raise SystemExit("extension output root must be empty for a new batch")

    completed = _read_journal(journal_path)
    if (
        args.stop_after_cells is not None
        and len(completed) > args.stop_after_cells
    ):
        raise SystemExit(
            "--stop-after-cells is below the batch's durable completed-cell count"
        )
    expected_keys = {
        (episode_id, method_id, gamma, seed_slot, repetition_index)
        for episode_id in manifest_ids
        for method_id in names
        for gamma, seed_slot, repetition_index in cell_controls
    }
    if set(completed) - expected_keys:
        raise SystemExit("extension journal contains cells outside the requested batch")
    expected_count = len(manifest_paths) * len(cell_controls) * len(names)
    if (
        extension_contract is not None
        and not args.readiness_manifest_list
        and expected_count != extension_contract["expected_cell_count"]
    ):
        raise SystemExit(
            "exploratory established-baseline cell count does not match release lock"
        )
    metadata = {
        "schema": "pact.established-baseline-extension/v4",
        "status": "running",
        "run_identity": run_identity,
        "protocol_version": protocol.protocol_version,
        "protocol_checksum": protocol.checksum,
        "methods": list(names),
        "cell_controls": [
            {"gamma": gamma, "seed_slot": seed_slot, "repetition_index": repetition_index}
            for gamma, seed_slot, repetition_index in cell_controls
        ],
        "method_configs": {
            "alns": {**alns_config.to_json(), "config_hash": alns_config.config_hash},
            "dgls": {**dgls_config.to_json(), "config_hash": dgls_config.config_hash},
        },
        "manifest_paths": manifest_paths,
        "manifest_identities": manifest_identities,
        "release": _release_metadata(release_binding, execution_evidence),
        "extension_contract": extension_contract,
        "journal": journal_path.name,
        "expected_cells": expected_count,
        "completed_cells": len(completed),
        "stop_after_cells": args.stop_after_cells,
        "batch_kind": run_identity["batch_kind"],
    }

    def write_metadata() -> None:
        temporary = metadata_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        temporary.replace(metadata_path)

    def finish_readiness_sample() -> int:
        metadata["status"] = "readiness_sample_completed"
        metadata["completed_cells"] = len(completed)
        write_metadata()
        readiness_sample = {
            "schema": "pact.established-baseline-readiness-sample/v1",
            "status": "completed",
            "completed_cells": len(completed),
            "expected_cells": expected_count,
            "stop_after_cells": args.stop_after_cells,
            "journal": journal_path.name,
            "journal_sha256": _sha256_file(journal_path),
            "run_identity_sha256": canonical_json_sha256(run_identity),
        }
        temporary = readiness_sample_path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(readiness_sample, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(readiness_sample_path)
        print(json.dumps({
            "status": metadata["status"],
            "completed_cells": len(completed),
            "expected_cells": expected_count,
            "readiness_sample": readiness_sample_path.name,
        }, sort_keys=True))
        return 0

    write_metadata()
    if dependency_error is not None:
        metadata["status"] = "failed"
        metadata["error"] = {"type": "DependencyUnavailable", "message": dependency_error}
        write_metadata()
        raise SystemExit(dependency_error)

    try:
        validated_prior_cells = 0
        for raw in manifest_paths:
            manifest = EpisodeManifest.from_path(raw)
            try:
                for gamma, seed_slot, repetition_index in cell_controls:
                    for method_id in names:
                        parameters = load_parameters(parameters_path, gamma=gamma)
                        episode = extension_episode(
                            manifest, parameters, protocol, method_id=method_id,
                            seed_slot=seed_slot, repetition_index=repetition_index,
                            solver_config=(
                                {"method_config_hash": (alns_config.config_hash if method_id == "alns" else dgls_config.config_hash)}
                                if method_id in {"alns", "dgls"}
                                else None
                            ),
                        )
                        trace_path = extension_output_path(
                            output_root, manifest.episode_id, method_id,
                            gamma=gamma, seed_slot=seed_slot, repetition_index=repetition_index,
                        )
                        runner = AllocationRunner(
                            episode,
                            run_id=(f"extension-{manifest.episode_id}-{method_id}-"
                                    f"gamma-{gamma:g}-slot-{seed_slot}-rep-{repetition_index}"),
                            runtime_spec=episode.runtime_spec,
                            allow_confirmatory=True,
                            execution_snapshot=execution_snapshot,
                            trace_schema_version=runner_trace_schema,
                            environment_identity=runner_environment,
                            extension_identity=extension_identity,
                        )
                        key = (manifest.episode_id, method_id, gamma, seed_slot, repetition_index)
                        prior = completed.get(key)
                        relative_trace = trace_path.relative_to(output_root).as_posix()
                        if prior is not None:
                            if prior.get("trace") != relative_trace:
                                raise ValueError(f"extension journal trace path mismatch: {key}")
                            validated = _validate_completed_trace(
                                trace_path, runner, episode, prior.get("trace_sha256")
                            )
                            for field in ("modeled_social_cost", "termination", "decisions"):
                                if prior.get(field) != validated[field]:
                                    raise ValueError(f"extension journal summary mismatch for {field}: {key}")
                            validated_prior_cells += 1
                            if (
                                args.stop_after_cells is not None
                                and validated_prior_cells >= args.stop_after_cells
                            ):
                                return finish_readiness_sample()
                            continue
                        if trace_path.exists():
                            # A crash after the durable trace but before journal append
                            # leaves an orphan. Adopt it only after full validation.
                            validated = _validate_completed_trace(trace_path, runner, episode, None)
                        else:
                            attempt_path = trace_path.with_name(
                                f"{trace_path.name}.attempt-{uuid4().hex}"
                            )
                            outcome = runner.run(factories[method_id](), attempt_path)
                            validated = _validate_completed_trace(outcome.trace_path, runner, episode, None)
                            if trace_path.exists():
                                raise ValueError(f"extension trace appeared during execution: {trace_path}")
                            outcome.trace_path.rename(trace_path)
                        record = {
                            "status": "completed", "cell_key": list(key),
                            "trace": relative_trace, **validated,
                        }
                        _append_journal(journal_path, record)
                        completed[key] = record
                        if (
                            args.stop_after_cells is not None
                            and len(completed) >= args.stop_after_cells
                        ):
                            return finish_readiness_sample()
            finally:
                # Static DGLS factors are shared only by cells of this manifest;
                # no unbounded cross-manifest residency is allowed.
                clear_static_cache()
    except Exception as error:
        metadata["status"] = "failed"
        metadata["error"] = {"type": type(error).__name__, "message": str(error)}
        metadata["completed_cells"] = len(completed)
        write_metadata()
        raise
    metadata["status"] = (
        "readiness_smoke_completed"
        if args.readiness_manifest_list
        else "completed"
    )
    metadata.pop("error", None)
    metadata["completed_cells"] = len(completed)
    write_metadata()
    print(json.dumps({"status": metadata["status"], "completed_cells": len(completed), "expected_cells": expected_count}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
