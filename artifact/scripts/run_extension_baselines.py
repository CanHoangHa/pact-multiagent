"""Run additive established baselines on one unchanged manifest set into a new output root.

With ``--release`` the active release and manifest set are revalidated before the
extension run.  Extension cells are deliberately written outside the frozen cell
plan; the primary/ablation registry and its lock are never modified.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import os
import subprocess
import sys
from pathlib import Path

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
from pact_artifact.coordination.protocol import load_runtime_protocol  # noqa: E402
from pact_artifact.coordination.workload.manifest import EpisodeManifest  # noqa: E402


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
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    release_binding = None
    execution_evidence = None
    execution_snapshot = None
    runner_trace_schema = None
    runner_environment = None
    if args.release:
        release_binding = load_active_release(args.release, repo_root=ROOT)
        protocol = release_binding.protocol
        execution_evidence = create_verified_execution_context(
            release_binding,
            [line.strip() for line in Path(args.manifest_list).read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("#")],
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
    output_root = validate_extension_output_root(args.output_root, repo_root=ROOT)
    names = tuple(name.strip() for name in args.methods.split(",") if name.strip())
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

    manifest_paths = [
        raw.strip()
        for raw in Path(args.manifest_list).read_text(encoding="utf-8").splitlines()
        if raw.strip() and not raw.lstrip().startswith("#")
    ]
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
    for raw in manifest_paths:
        manifest_path = Path(raw).resolve()
        manifest = EpisodeManifest.from_path(manifest_path)
        manifest_identities.append({
            "path": str(manifest_path),
            "content_checksum": manifest.checksum(),
            "file_checksum": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        })

    try:
        source_revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        source_revision = "unknown"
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
        "lock_checksum": hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(),
        "config_identity": config_identity,
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "execution_image": os.environ.get("PACT_EXECUTION_IMAGE", "unknown"),
        "alns_version": installed_alns,
        "dgls_reference_repository": "https://github.com/ycdeng-ntu/DGLS",
        "dgls_reference_commit": "0c4bc46f715d735e1b52f48538ae45220e515938",
        "dgls_license_finding": "no explicit reuse license found; clean-room implementation",
    }
    metadata_path = output_root / "extension-metadata.json"
    if metadata_path.exists():
        existing = json.loads(metadata_path.read_text(encoding="utf-8"))
        if existing.get("run_identity") != run_identity:
            raise SystemExit("existing extension batch has incompatible scientific identity")
        if existing.get("status") != "running":
            raise SystemExit("extension output root already contains a completed/failed batch")
        raise SystemExit("resuming an existing extension batch is not supported; choose a new output root")
    if any(output_root.iterdir()) if output_root.exists() else False:
        raise SystemExit("extension output root must be empty for a new batch")

    summaries = []
    metadata = {
        "schema": "pact.established-baseline-extension/v3",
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
        "release": None if release_binding is None else {
            "path": str(release_binding.release_path),
            "release_id": release_binding.release.payload["release_id"],
            "release_checksum": release_binding.release.checksum,
            "execution_evidence_plan_checksum": execution_evidence.plan_checksum,
        },
        "summaries": summaries,
    }
    output_root.mkdir(parents=True, exist_ok=True)

    def write_metadata() -> None:
        temporary = metadata_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        temporary.replace(metadata_path)

    write_metadata()
    if dependency_error is not None:
        metadata["status"] = "failed"
        metadata["error"] = {"type": "DependencyUnavailable", "message": dependency_error}
        write_metadata()
        raise SystemExit(dependency_error)

    try:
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
                        )
                        outcome = runner.run(factories[method_id](), trace_path)
                        row = evaluate_trace(outcome.trace_path, episode)
                        summaries.append({
                            "method": method_id, "episode_id": manifest.episode_id,
                            "gamma": gamma, "seed_slot": seed_slot,
                            "repetition_index": repetition_index, "trace": str(trace_path),
                            "modeled_social_cost": row.modeled_social_cost,
                            "termination": outcome.termination, "decisions": outcome.decisions,
                        })
                        metadata["summaries"] = summaries
                        write_metadata()
            finally:
                # Static DGLS factors are shared only by cells of this manifest;
                # no unbounded cross-manifest residency is allowed.
                clear_static_cache()
    except Exception as error:
        metadata["status"] = "failed"
        metadata["error"] = {"type": type(error).__name__, "message": str(error)}
        write_metadata()
        raise
    metadata["status"] = "completed"
    write_metadata()
    print(json.dumps(summaries, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
