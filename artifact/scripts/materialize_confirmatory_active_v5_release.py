"""Materialize a portable four-shard active-v5 confirmatory runtime release.

This entry point must run inside the immutable execution image.  It measures
the execution environment through ``materialize_cell_plan_lock.build_lock``
instead of accepting host-derived Python, package, solver, revision, or tree
identities.  Existing releases are never overwritten.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Sequence


_CONFIGURED_REPO_ROOT = os.environ.get("PACT_REPO_ROOT")
REPO_ROOT = (
    Path(_CONFIGURED_REPO_ROOT).resolve()
    if _CONFIGURED_REPO_ROOT
    else Path(__file__).resolve().parents[2]
)
ARTIFACT_ROOT = REPO_ROOT / "artifact"
SCRIPTS_ROOT = ARTIFACT_ROOT / "scripts"
for import_root in (ARTIFACT_ROOT, SCRIPTS_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from materialize_cell_plan_lock import build_lock, collect_manifest_records, write_lock
from pact_artifact.coordination.cell_plan_families import (
    CORE_ABLATION_FAMILY,
    ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
    LOG_LINEAR_EXPLORATORY_FAMILY,
    PRIMARY_FAMILY,
    family_inference_class,
)
from pact_artifact.coordination.extension_contract import (
    ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES,
    ESTABLISHED_BASELINE_EXTENSION_REPETITIONS,
    ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS,
    ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256,
    ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256,
    build_established_baseline_extension_contract,
)
from pact_artifact.coordination.protocol import (
    extension_method_registry_checksum,
    load_runtime_protocol,
)
from pact_artifact.coordination.release_contract import (
    build_release_descriptor,
    contract_json_bytes,
    normalize_contract_path,
    validate_release_lock_pair,
)
from pact_artifact.data.confirmatory.log_linear_subset import (
    SELECTION_NAMESPACE,
    sha256_file,
    verify_selection_package,
)


SHARDS = ("01", "02", "03", "04")


def _path(value: str | Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (REPO_ROOT / path).resolve()


def _reference(root: str, suffix: str) -> str:
    return normalize_contract_path(f"{root.rstrip('/')}/{suffix.lstrip('/')}")


def _load_object(path: Path, field: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {field} at {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{field} must contain a JSON object")
    return value


def _copy_release_inputs(
    source_root: Path,
    runlists_root: Path,
    destination: Path,
    *,
    selection_root: Path | None,
    include_archives: bool = True,
) -> None:
    for filename in ("manifest_index.jsonl", "source_metadata.json"):
        shutil.copy2(source_root / filename, destination / filename)
    if include_archives:
        shutil.copytree(source_root / "archives", destination / "archives")
    shutil.copytree(runlists_root, destination / "runlists")
    if selection_root is not None:
        shutil.copytree(selection_root, destination / "selection")


def _verify_established_baseline_selector(
    selection_root: Path,
    source_root: Path,
    selection_lock: dict[str, Any],
) -> None:
    if (
        selection_lock.get("selection_identity_sha256")
        != ESTABLISHED_BASELINE_SELECTION_IDENTITY_SHA256
    ):
        raise ValueError("established-baseline selector identity is not canonical")
    if (
        sha256_file(selection_root / "selection_lock.json")
        != ESTABLISHED_BASELINE_SELECTION_LOCK_SHA256
    ):
        raise ValueError("established-baseline selector lock is not canonical")
    report = _load_object(
        selection_root / "selection_report.json", "selection report"
    )
    policy = report.get("policy")
    counts = report.get("counts")
    source = report.get("source")
    if report.get("status") != "SELECTED_PRE_OUTCOME":
        raise ValueError("established-baseline selector was not frozen pre-outcome")
    if not isinstance(policy, dict) or policy.get("outcome_fields_forbidden") is not True:
        raise ValueError("established-baseline selector is not outcome-independent")
    if policy.get("algorithm") != "stratified_minimum_one_largest_remainder_sha256_v1":
        raise ValueError("established-baseline selector algorithm is not frozen")
    if policy.get("strata") != [
        "source_shard",
        "repository_id",
        "N",
        "interaction_control_class",
    ]:
        raise ValueError("established-baseline selector strata are not frozen")
    if policy.get("seed_slots") != list(
        ESTABLISHED_BASELINE_EXTENSION_SEED_SLOTS
    ) or policy.get("repetitions") != list(
        ESTABLISHED_BASELINE_EXTENSION_REPETITIONS
    ):
        raise ValueError("established-baseline selector controls are not frozen")
    if not isinstance(counts, dict) or counts.get("selected_manifests") != 972:
        raise ValueError("established-baseline selector must contain 972 manifests")
    if set((counts.get("selected_by_shard") or {}).values()) != {243}:
        raise ValueError("established-baseline selector must contain 243 manifests per shard")
    if not isinstance(source, dict) or source.get("manifest_index_sha256") != sha256_file(
        source_root / "manifest_index.jsonl"
    ):
        raise ValueError("established-baseline selector source index mismatch")


def materialize(args: argparse.Namespace) -> dict[str, Any]:
    source_root = _path(args.source_root)
    dataset_root = _path(args.dataset_root)
    protocol_path = _path(args.protocol)
    parameters_path = _path(args.parameters)
    output_root = _path(args.output_root)
    release_root_reference = normalize_contract_path(
        args.release_root_reference, "release_root_reference"
    )
    image_digest = args.image_digest or os.environ.get("PACT_EXECUTION_IMAGE", "")
    runtime_output_root = Path(args.runtime_output_root)
    scope = args.scope
    if scope not in {
        "primary",
        "ablation-core",
        "log-linear-sensitivity",
        "established-baseline-exploratory",
    }:
        raise ValueError(
            "scope must be primary, ablation-core, log-linear-sensitivity, or "
            "established-baseline-exploratory"
        )
    sensitivity_release_revision = getattr(
        args, "sensitivity_release_revision", "r1"
    )
    if sensitivity_release_revision not in {"r1", "r2"}:
        raise ValueError("sensitivity release revision must be r1 or r2")
    if scope != "log-linear-sensitivity" and sensitivity_release_revision != "r1":
        raise ValueError(
            "sensitivity release revision is valid only for log-linear-sensitivity"
        )
    scope_config = {
        "primary": {
            "family": PRIMARY_FAMILY,
            "machine": "runtime-r2",
            "manifests_per_shard": 972,
            "manifest_count": 3888,
        },
        "ablation-core": {
            "family": CORE_ABLATION_FAMILY,
            "machine": "ablation-core-r2",
            "manifests_per_shard": 972,
            "manifest_count": 3888,
        },
        "log-linear-sensitivity": {
            "family": LOG_LINEAR_EXPLORATORY_FAMILY,
            "machine": f"log-linear-sensitivity-{sensitivity_release_revision}",
            "manifests_per_shard": 243,
            "manifest_count": 972,
        },
        "established-baseline-exploratory": {
            "family": ESTABLISHED_BASELINE_EXPLORATORY_FAMILY,
            "machine": "established-baseline-exploratory-r1",
            "manifests_per_shard": 243,
            "manifest_count": 972,
        },
    }[scope]
    cell_plan_family = str(scope_config["family"])
    inference_class = family_inference_class(cell_plan_family)

    selection_root: Path | None = None
    selection_binding: dict[str, Any] | None = None
    if scope in {
        "log-linear-sensitivity",
        "established-baseline-exploratory",
    }:
        if not args.selection_root:
            raise ValueError(f"{scope} requires --selection-root")
        selection_root = _path(args.selection_root)
        selection_lock = verify_selection_package(selection_root)
        if selection_lock.get("selection_namespace") != SELECTION_NAMESPACE:
            raise ValueError("selection package namespace is not canonical")
        selection_binding = {
            "path": _reference(
                release_root_reference, "selection/selection_lock.json"
            ),
            "sha256": sha256_file(selection_root / "selection_lock.json"),
            "selection_identity_sha256": selection_lock[
                "selection_identity_sha256"
            ],
        }
        if scope == "established-baseline-exploratory":
            _verify_established_baseline_selector(
                selection_root, source_root, selection_lock
            )
    elif args.selection_root:
        raise ValueError("--selection-root is valid only for selected exploratory scopes")
    runlists_root = (
        selection_root / "runlists"
        if selection_root is not None
        else source_root / "runlists"
    )

    if output_root.exists():
        raise FileExistsError(f"release output already exists: {output_root}")
    if not dataset_root.is_dir():
        raise FileNotFoundError(f"frozen dataset root does not exist: {dataset_root}")
    for path, field in (
        (source_root / "manifest_index.jsonl", "manifest index"),
        (source_root / "source_metadata.json", "source metadata"),
        (protocol_path, "protocol"),
        (parameters_path, "parameters"),
        (REPO_ROOT / "uv.lock", "package lock"),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"{field} does not exist: {path}")

    protocol = load_runtime_protocol(protocol_path)
    extension_registry_sha256 = (
        {
            method_id: extension_method_registry_checksum(
                protocol,
                bound_method_id=method_id,
                method_config_hash=ESTABLISHED_BASELINE_EXTENSION_CONFIG_HASHES[
                    method_id
                ],
            )
            for method_id in ("alns", "dgls")
        }
        if scope == "established-baseline-exploratory"
        else {}
    )
    source_metadata = _load_object(source_root / "source_metadata.json", "source metadata")
    temporary = output_root.with_name(f".{output_root.name}.tmp-{os.getpid()}")
    if temporary.exists():
        raise FileExistsError(f"temporary release output already exists: {temporary}")
    temporary.mkdir(parents=True)

    all_manifest_ids: set[str] = set()
    releases: list[dict[str, Any]] = []
    implementation_inventory_checksums: set[str] = set()
    try:
        _copy_release_inputs(
            source_root,
            runlists_root,
            temporary,
            selection_root=selection_root,
            include_archives=(
                scope != "established-baseline-exploratory"
            ),
        )
        (temporary / "locks").mkdir()
        (temporary / "releases").mkdir()
        for shard in SHARDS:
            shard_name = f"shard-{shard}"
            runlist = temporary / "runlists" / f"{shard_name}.txt"
            archive = source_root / "archives" / f"manifests-{shard_name}.zip"
            records = collect_manifest_records(
                shard_path=runlist,
                # The authoritative index stores paths relative to the
                # repository root (artifact/data/...), not relative to the
                # frozen dataset directory.  Keep that canonical path scope
                # when reading both extracted manifests and archive members.
                bundle_root=REPO_ROOT,
                archive_path=archive,
            )
            expected_per_shard = int(scope_config["manifests_per_shard"])
            if len(records) != expected_per_shard:
                raise ValueError(
                    f"{shard_name} has {len(records)} manifests; expected "
                    f"{expected_per_shard}"
                )
            manifest_ids = {record["manifest_id"] for record in records}
            overlap = all_manifest_ids.intersection(manifest_ids)
            if overlap:
                raise ValueError(f"confirmatory shards overlap at {sorted(overlap)[0]}")
            all_manifest_ids.update(manifest_ids)

            if scope == "primary":
                release_id = f"confirmatory-active-v5-r2-{shard_name}"
                release_namespace = f"pact/confirmatory/v6/active-v5-r2/{shard_name}"
                cell_plan_id = f"confirmatory-active-v5-r2-primary-{shard_name}"
                run_id = f"confirmatory-v6-active-v5-runtime-r2-{shard_name}-primary"
            elif scope == "ablation-core":
                release_id = f"confirmatory-active-v5-ablation-core-r2-{shard_name}"
                release_namespace = (
                    f"pact/confirmatory/v6/active-v5-ablation-core-r2/{shard_name}"
                )
                cell_plan_id = (
                    f"confirmatory-active-v5-ablation-core-r2-{shard_name}"
                )
                run_id = (
                    f"confirmatory-v6-active-v5-ablation-core-r2-{shard_name}"
                )
            elif scope == "log-linear-sensitivity":
                release_id = (
                    "confirmatory-active-v5-log-linear-sensitivity-"
                    f"{sensitivity_release_revision}-"
                    f"{shard_name}"
                )
                release_namespace = (
                    "pact/confirmatory/v6/active-v5-log-linear-sensitivity-"
                    f"{sensitivity_release_revision}/"
                    f"{shard_name}"
                )
                cell_plan_id = (
                    "confirmatory-active-v5-log-linear-sensitivity-"
                    f"{sensitivity_release_revision}-"
                    f"{shard_name}"
                )
                run_id = (
                    "confirmatory-v6-active-v5-log-linear-sensitivity-"
                    f"{sensitivity_release_revision}-"
                    f"{shard_name}"
                )
            else:
                release_id = (
                    "exploratory-established-baseline-exploratory-r1-"
                    f"{shard_name}"
                )
                release_namespace = (
                    "pact/exploratory/v6/established-baseline-exploratory-r1/"
                    f"{shard_name}"
                )
                cell_plan_id = (
                    "exploratory-established-baseline-exploratory-r1-"
                    f"{shard_name}"
                )
                run_id = (
                    "exploratory-v6-established-baseline-exploratory-r1-"
                    f"{shard_name}"
                )
            result_path = runtime_output_root / "results" / f"{run_id}.csv"
            journal_path = Path(f"{result_path}.journal.jsonl")

            lock_dir = temporary / "locks" / shard_name
            release_dir = temporary / "releases" / shard_name
            lock_dir.mkdir()
            release_dir.mkdir()
            lock_path = lock_dir / "cell_plan_lock.json"
            release_path = release_dir / "release.json"
            lock_reference = _reference(
                release_root_reference, f"locks/{shard_name}/cell_plan_lock.json"
            )
            index_reference = _reference(release_root_reference, "manifest_index.jsonl")

            extension_contract = (
                build_established_baseline_extension_contract(
                    manifest_count=len(records),
                    gamma=float(protocol.primary_gamma),
                    method_registry_sha256=extension_registry_sha256,
                )
                if scope == "established-baseline-exploratory"
                else None
            )
            lock = build_lock(
                shard_path=runlist,
                bundle_root=REPO_ROOT,
                archive_path=archive,
                protocol_path=protocol_path,
                parameters_path=parameters_path,
                cell_plan_family=cell_plan_family,
                cell_plan_id=cell_plan_id,
                release_id=release_id,
                release_namespace=release_namespace,
                manifest_index_path=source_root / "manifest_index.jsonl",
                manifest_index_reference=index_reference,
                partition="confirmatory",
                run_id=run_id,
                machine=str(scope_config["machine"]),
                shard=shard_name,
                output_path=result_path,
                journal_path=journal_path,
                image_digest=image_digest,
                bundle_generation_revision=args.bundle_generation_revision,
                analysis_revision=args.analysis_revision,
                package_lock_path=REPO_ROOT / "uv.lock",
                evidence_class="confirmatory",
                source_metadata=source_metadata,
                repo_root=REPO_ROOT,
                selection_identity=selection_binding,
                additional_provenance=(
                    {"extension_contract": extension_contract}
                    if extension_contract is not None
                    else None
                ),
            )
            write_lock(lock_path, lock)
            release = build_release_descriptor(
                release_id=release_id,
                release_namespace=release_namespace,
                lifecycle="confirmatory",
                protocol_identity={
                    "path": "artifact/configs/runtime_protocol_v5.yaml",
                    "version": protocol.protocol_version,
                    "sha256": protocol.checksum,
                },
                manifest_index_identity={
                    "path": index_reference,
                    "sha256": lock["manifest_index_sha256"],
                },
                partition="confirmatory",
                evidence_class="confirmatory",
                cell_plan_lock_reference={
                    "path": lock_reference,
                    "schema": lock["schema"],
                    "sha256": lock["lock_checksum"],
                },
                cell_plan_id=cell_plan_id,
                cell_plan_family=cell_plan_family,
                cell_plan_checksum=lock["cell_plan_checksum"],
                result_schema_version="pact.result/v5",
                protocol_source=protocol_path,
                source_metadata=source_metadata,
                deterministic_controls=None,
                runtime_image_identity={
                    "status": "immutable_digest",
                    "identity": image_digest,
                },
                inference_class=inference_class,
            )
            validate_release_lock_pair(release, lock, protocol_source=protocol_path)
            implementation_inventory_checksums.add(
                str(
                    lock["cell_plan"]["provenance"]
                    ["method_implementation_inventory_checksum"]
                )
            )
            release_path.write_bytes(contract_json_bytes(release))
            releases.append(
                {
                    "shard": shard_name,
                    "manifest_count": len(records),
                    "cell_count": lock["cell_count"],
                    "extension_cell_count": (
                        None
                        if extension_contract is None
                        else extension_contract["expected_cell_count"]
                    ),
                    "run_id": run_id,
                    "release_checksum": release["release_checksum"],
                    "lock_checksum": lock["lock_checksum"],
                    "output": result_path.as_posix(),
                    "journal": journal_path.as_posix(),
                }
            )

        expected_manifest_count = int(scope_config["manifest_count"])
        if len(all_manifest_ids) != expected_manifest_count:
            raise ValueError(
                f"expected {expected_manifest_count} disjoint manifests, got "
                f"{len(all_manifest_ids)}"
            )
        if len(implementation_inventory_checksums) != 1:
            raise ValueError(
                "release shards do not share one method implementation inventory"
            )
        summary = {
            "schema": "pact.active-v5-confirmatory-release-set/v2",
            "release_root": release_root_reference,
            "execution_image": image_digest,
            "execution_revision": os.environ.get("PACT_BUILD_REVISION", ""),
            "repo_tree_sha256": os.environ.get("PACT_BUILD_TREE_SHA256", ""),
            "manifest_count": len(all_manifest_ids),
            "inference_class": inference_class,
            "release_count": len(releases),
            "extension_cell_count": sum(
                int(release["extension_cell_count"] or 0) for release in releases
            ),
            "method_implementation_inventory_checksum": next(
                iter(implementation_inventory_checksums)
            ),
            "releases": releases,
        }
        if selection_binding is not None:
            summary["selection"] = selection_binding
        (temporary / "release_set.json").write_bytes(contract_json_bytes(summary))
        temporary.replace(output_root)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scope",
        choices=(
            "primary",
            "ablation-core",
            "log-linear-sensitivity",
            "established-baseline-exploratory",
        ),
        required=True,
    )
    parser.add_argument("--source-root", required=True)
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--release-root-reference", required=True)
    parser.add_argument("--runtime-output-root", default="/outputs")
    parser.add_argument("--protocol", default="artifact/configs/runtime_protocol_v5.yaml")
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--image-digest", default=os.environ.get("PACT_EXECUTION_IMAGE", ""))
    parser.add_argument("--bundle-generation-revision", required=True)
    parser.add_argument("--analysis-revision", required=True)
    parser.add_argument("--selection-root")
    parser.add_argument(
        "--sensitivity-release-revision",
        choices=("r1", "r2"),
        default="r1",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    summary = materialize(_parser().parse_args(argv))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
