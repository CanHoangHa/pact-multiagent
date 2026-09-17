"""Read-only preflight for one audit shard under the frozen runtime protocol."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "artifact") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "artifact"))

from pact_artifact.coordination import load_parameters  # noqa: E402
from pact_artifact.coordination.protocol import (  # noqa: E402
    load_runtime_protocol,
    method_registry_checksum,
)
from pact_artifact.coordination.workload import EpisodeManifest  # noqa: E402
from pact_artifact.data.benchmark.concurrent_swe.release_paths import (  # noqa: E402
    CURRENT_CANDIDATE_RELEASE_TARGET,
    canonical_candidate_path,
    resolve_candidate_path,
)

APPROVED_CANDIDATE_RELEASE_TARGET = CURRENT_CANDIDATE_RELEASE_TARGET


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(path: Path) -> str:
    payload = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(payload).hexdigest()


def _manifest_paths(manifest_paths: Sequence[Path]) -> list[Path]:
    result = [Path(path) for path in manifest_paths]
    if not result:
        raise ValueError("at least one manifest is required")
    return result


def _read_runlist(path: Path) -> list[Path]:
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        value = raw.strip()
        if not value or value.startswith("#"):
            continue
        normalized = value.replace("\\", "/")
        if "episode_manifests_confirmatory_v3_20260916" in normalized:
            raise ValueError("runlist points at protected confirmatory-v3")
        canonical_path = canonical_candidate_path(normalized)
        if not canonical_path.startswith(APPROVED_CANDIDATE_RELEASE_TARGET + "/"):
            raise ValueError("runlist is not bound to the approved candidate release")
        try:
            manifest_path, _ = resolve_candidate_path(REPO_ROOT, normalized)
        except (FileNotFoundError, ValueError) as error:
            raise ValueError(str(error)) from error
        entries.append(manifest_path)
    if not entries:
        raise ValueError("runlist contains no manifest paths")
    return entries


def _candidate_index() -> dict[str, str]:
    index_path, _ = resolve_candidate_path(
        REPO_ROOT,
        f"{CURRENT_CANDIDATE_RELEASE_TARGET}/manifest_index.parquet",
    )
    try:
        import pandas as pd

        frame = pd.read_parquet(index_path, columns=["path", "sha256"])
    except (ImportError, OSError, ValueError) as error:
        raise ValueError(f"cannot read approved candidate manifest index: {error}") from error
    return {
        canonical_candidate_path(str(row.path)): str(row.sha256)
        for row in frame.itertuples(index=False)
    }


def _validate_candidate_manifest_paths(paths: Sequence[Path]) -> None:
    index = _candidate_index()
    for path in paths:
        try:
            normalized = str(path.resolve().relative_to(REPO_ROOT.resolve())).replace("\\", "/")
        except ValueError as error:
            raise ValueError("manifest is outside the repository root") from error
        normalized = canonical_candidate_path(normalized)
        if not normalized.startswith(APPROVED_CANDIDATE_RELEASE_TARGET + "/"):
            raise ValueError("manifest is outside the approved candidate release")
        expected = index.get(normalized)
        if expected is None:
            raise ValueError(f"manifest is absent from the approved candidate index: {normalized}")
        manifest = EpisodeManifest.from_path(path)
        if manifest.checksum() != expected:
            raise ValueError(
                f"manifest semantic checksum does not match candidate index: {normalized}"
            )


def build_validation_report(args: argparse.Namespace) -> dict[str, Any]:
    protocol_path = Path(args.protocol)
    parameters_path = Path(args.parameters)
    protocol = load_runtime_protocol(protocol_path)
    parameters = load_parameters(parameters_path)
    if args.runlist:
        runlist_path = Path(args.runlist)
        manifests = _read_runlist(runlist_path)
    else:
        manifests = _manifest_paths(args.manifest)
    _validate_candidate_manifest_paths(manifests)
    if parameters.file_checksum != "30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6":
        raise ValueError("parameters file checksum is not the frozen parameters artifact")
    if parameters.gamma != protocol.primary_gamma or parameters.gamma_sweep != protocol.gamma_sweep:
        raise ValueError("parameters gamma binding does not match RuntimeProtocol")

    rows = []
    for path in manifests:
        manifest = EpisodeManifest.from_path(path)
        manifest.require_parameters_binding(parameters.file_checksum)
        if manifest.evidence_class not in {"candidate", "synthetic"}:
            raise ValueError(
                f"production preflight accepts candidate/synthetic manifests only: {path}"
            )
        rows.append({
            "path": str(path),
            "episode_id": manifest.episode_id,
            "manifest_checksum": manifest.checksum(),
            "raw_byte_sha256": _sha256(path),
            "canonical_lf_sha256": _canonical_sha256(path),
            "evidence_class": manifest.evidence_class,
            "task_count": manifest.task_count,
        })

    runlist = None
    if args.runlist:
        runlist = {"path": str(runlist_path), "sha256": _sha256(runlist_path)}

    gamma_values = (protocol.primary_gamma,)
    if args.gamma is not None:
        protocol.validate_gamma(args.gamma)
        gamma_values = (args.gamma,)
    cell_count = (
        len(rows)
        * (len(protocol.primary_methods) + len(protocol.ablation_methods))
        * len(gamma_values)
        * len(protocol.seed_slots)
        * protocol.repetitions
    )
    runs_root = Path(args.runs_root).resolve()
    collisions = []
    for row in rows:
        for method in (*protocol.primary_methods, *protocol.ablation_methods):
            for gamma in gamma_values:
                for slot in protocol.seed_slots:
                    for repetition in range(protocol.repetitions):
                        path = (
                            runs_root / str(args.run_id) / row["episode_id"] / method
                            / f"gamma-{gamma:g}" / f"slot-{slot}" / f"rep-{repetition}"
                            / "events.jsonl"
                        )
                        if path.exists():
                            collisions.append(str(path))
    return {
        "schema": "pact.runtime-protocol-preflight/v1",
        "status": "PASS" if not collisions else "FAIL",
        "trace_count": cell_count,
        "planned_cell_count": cell_count,
        "existing_trace_collisions": collisions,
        "protocol": {
            "path": str(protocol_path),
            "version": protocol.protocol_version,
            "file_checksum": protocol.file_checksum,
            "checksum": protocol.checksum,
            "method_registry_checksum": method_registry_checksum(protocol),
            "primary_methods": list(protocol.primary_methods),
            "ablation_methods": list(protocol.ablation_methods),
            "seed_slots": list(protocol.seed_slots),
            "repetitions": protocol.repetitions,
            "gamma_sweep": list(protocol.gamma_sweep),
        },
        "parameters": {
            "path": str(parameters_path),
            "file_checksum": parameters.file_checksum,
            "effective_checksum": parameters.checksum,
        },
        "manifests": rows,
        "runlist": runlist,
        "evidence_classes": sorted({row["evidence_class"] for row in rows}),
        "execution_status": "NOT_RUN",
    }


def validate_protocol_preflight(
    protocol_path: Path,
    manifest_paths: Sequence[Path],
    *,
    parameters_path: Path,
    runlist_path: Path | None = None,
    runs_root: Path = Path("artifact/runs/raw"),
    run_id: str = "preflight",
) -> dict[str, Any]:
    """Validate one complete input set without invoking a runner or writing output."""

    args = argparse.Namespace(
        protocol=str(protocol_path),
        parameters=str(parameters_path),
        manifest=[str(path) for path in manifest_paths],
        runlist=str(runlist_path) if runlist_path is not None else None,
        runs_root=str(runs_root),
        run_id=run_id,
        gamma=None,
    )
    return build_validation_report(args)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", required=True)
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--manifest", action="append", default=[])
    parser.add_argument("--manifest-list")
    parser.add_argument("--runlist")
    parser.add_argument("--runs-root", default="artifact/runs/raw")
    parser.add_argument("--run-id", default="preflight")
    parser.add_argument("--gamma", type=float)
    args = parser.parse_args(argv)
    runlist_source = args.manifest_list or args.runlist
    if runlist_source:
        # A shard list is also its provenance-bearing runlist.  Validate its
        # release binding before expanding any manifest, rather than treating it
        # as an anonymous list of paths.
        if args.runlist is None:
            args.runlist = runlist_source
        for raw in Path(runlist_source).read_text(encoding="utf-8").splitlines():
            value = raw.strip()
            if value and not value.startswith("#"):
                args.manifest.append(value)
    try:
        report = build_validation_report(args)
    except (OSError, TypeError, ValueError, KeyError) as error:
        print(json.dumps({"schema": "pact.runtime-protocol-preflight/v1", "status": "FAIL", "error": f"{type(error).__name__}: {error}"}, sort_keys=True))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("status") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
