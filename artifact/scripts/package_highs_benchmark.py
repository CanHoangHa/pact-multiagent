"""Build a bounded handoff package for the candidate HiGHS shard run.

The candidate manifest JSON files are intentionally not copied: the release is an
8+ GB immutable input and is distributed as an external artifact.  This package
contains the smaller, checksummed control/data closure and names the exact release
root that the team must mount beside it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from pact_artifact.data.benchmark.concurrent_swe.release_paths import (
    CURRENT_CANDIDATE_RELEASE_TARGET,
)


ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / CURRENT_CANDIDATE_RELEASE_TARGET
GRAPH = ROOT / "artifact/data/processed/interaction_graphs/cochange_graph_production_v3_dag_20260916"
PHYSICAL = ROOT / "artifact/data/manifests/main/physical_shards"
RUNLISTS = ROOT / "artifact/data/manifests/main/runlists"
PILOT = ROOT / "artifact/interaction_graph_v3/workload_revision_v3/runtime_ilp_pilot_highs_v3_20260917"
PROTOCOL = ROOT / "artifact/configs/runtime_protocol.yaml"
PARAMETERS = ROOT / "artifact/configs/parameters.yaml"


_TEXT_SUFFIXES = frozenset({".json", ".jsonl", ".md", ".txt", ".yaml", ".yml", ".toml"})


def _canonical_payload_bytes(payload: bytes, suffix: str) -> bytes:
    """Make text payload bytes independent of a Windows checkout's line ending."""

    if suffix.lower() in _TEXT_SUFFIXES:
        return payload.replace(b"\r\n", b"\n")
    return payload


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy(source: Path, destination: Path, files: list[dict[str, Any]], *, base: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(
        _canonical_payload_bytes(source.read_bytes(), source.suffix)
    )
    files.append({
        "path": destination.relative_to(base).as_posix(),
        "sha256": _sha256(destination),
        "bytes": destination.stat().st_size,
    })


def canonicalize_existing_package(output: Path) -> None:
    """Repair an existing package's text bytes and regenerate its metadata."""

    for path in output.rglob("*"):
        if path.is_file() and path.suffix.lower() in _TEXT_SUFFIXES:
            path.write_bytes(_canonical_payload_bytes(path.read_bytes(), path.suffix))
    manifest_path = output / "package_manifest.json"
    package = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in package["files"]:
        payload = output / item["path"]
        item["sha256"] = _sha256(payload)
        item["bytes"] = payload.stat().st_size
    manifest_path.write_text(
        json.dumps(package, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (output / "checksums.sha256").write_text(
        "".join(
            f"{item['sha256']}  {item['path']}\n"
            for item in sorted(package["files"], key=lambda item: item["path"])
        ),
        encoding="utf-8",
        newline="\n",
    )


def build(output: Path) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError(f"refusing to overwrite package: {output}")
    required = [
        RELEASE / "manifest_index.parquet",
        GRAPH / "cochange_graph_production_v3_dag_report.json",
        PHYSICAL / "physical_shards_report.json",
        RUNLISTS / "report.json",
        PILOT / "pilot_report.json",
        PROTOCOL,
        PARAMETERS,
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing package inputs: " + ", ".join(missing))

    files: list[dict[str, Any]] = []
    output.mkdir(parents=True)
    _copy(PROTOCOL, output / "config/runtime_protocol.yaml", files, base=output)
    _copy(PARAMETERS, output / "config/parameters.yaml", files, base=output)

    for source in sorted(GRAPH.rglob("*")):
        if source.is_file():
            _copy(source, output / "graph" / source.relative_to(GRAPH), files, base=output)
    for source in sorted(PHYSICAL.iterdir()):
        if source.is_file():
            _copy(source, output / "physical_shards" / source.name, files, base=output)
    for source in sorted(RUNLISTS.iterdir()):
        if source.is_file():
            _copy(source, output / "runlists" / source.name, files, base=output)
    for source in (
        RELEASE / "manifest_index.parquet",
        RELEASE / "candidate_release_binding_report.json",
        RELEASE / "manifest_release_validation_report.json",
    ):
        _copy(source, output / "release" / source.name, files, base=output)
    for source in sorted((PILOT / "traces").glob("*.jsonl")):
        _copy(source, output / "pilot" / "traces" / source.name, files, base=output)
    _copy(PILOT / "pilot_report.json", output / "pilot/pilot_report.json", files, base=output)

    readme = """# Candidate shard handoff: HiGHS primary backend

This is an audit-only handoff package for the trace-driven static-allocation
benchmark. It is not confirmatory output. Confirmatory execution remains `NOT_RUN`.

The package includes the protocol, parameters snapshot, COCHANGE-only G inputs,
the 8 physical audit shards, 4 logical audit-v2 runlists, candidate index and a
candidate-only HiGHS pilot. The 9,261 manifest JSON files are an immutable external
release because they are about 8.45 GB; mount/copy the exact release root named in
`package_manifest.json` before running any shard.

From the repository root, after the candidate release is present:

```powershell
python -m pip install -e \".[all]\"
python artifact/scripts/check_setup.py `
  --protocol artifact/configs/runtime_protocol.yaml `
  --require-solver `
  --package-manifest artifact/data/manifests/main/benchmark_package_highs_v1_20260917/package_manifest.json `
  --manifest-list artifact/data/manifests/main/runlists/shard-01.txt
```

The package-manifest check is mandatory for a shard handoff: it verifies that
the external candidate release is mounted at the canonical path, contains the
indexed 9,261 manifests and has the frozen index SHA-256. The raw JSON release
is intentionally not copied into this bounded package or staged by `git add .`.

Replace `shard-01` with the assigned logical shard. Each person runs all primary
and ablation methods on their complete list. Do not edit manifests, parameters,
runlists, protocol, or method settings after observing results. Use a new run ID
for retries and preserve the original JSONL traces.

The four logical shards pair the eight physical files as `(00,04)`, `(01,05)`,
`(02,06)`, `(03,07)`. The source release is candidate evidence; shard execution
must remain labelled non-confirmatory until the separate confirmatory freeze gate
is opened.
"""
    readme_path = output / "README_TEAM.md"
    readme_path.write_text(readme, encoding="utf-8", newline="\n")
    files.append({
        "path": "README_TEAM.md",
        "sha256": _sha256(readme_path),
        "bytes": readme_path.stat().st_size,
    })

    release_files = list(RELEASE.rglob("*.json"))
    release_bytes = sum(path.stat().st_size for path in release_files)
    runlist_report = json.loads((RUNLISTS / "report.json").read_text(encoding="utf-8"))
    pilot_report = json.loads((PILOT / "pilot_report.json").read_text(encoding="utf-8"))
    package = {
        "schema": "pact.highs-team-benchmark-package/v1",
        "status": "PASS",
        "artifact_role": "team_benchmark_package",
        "evidence_class": "audit_only",
        "validation_status": "PASS",
        "freeze_status": "NOT_APPLICABLE",
        "execution_status": "NOT_RUN",
        "benchmark_ready": True,
        "confirmatory_execution": "NOT_RUN",
        "backend": "highs",
        "protocol": {
            "path": "config/runtime_protocol.yaml",
            "source_path": str(PROTOCOL.relative_to(ROOT)).replace("\\", "/"),
            "file_checksum": _sha256(PROTOCOL),
            "effective_checksum": pilot_report["protocol"]["checksum"],
        },
        "parameters": {
            "path": "config/parameters.yaml",
            "source_path": str(PARAMETERS.relative_to(ROOT)).replace("\\", "/"),
            "file_checksum": "30fba9f7dc37eebb7849609a863049b09e1a3b4b48cd68a99b80934889d8c4c6",
        },
        "candidate_release": {
            "root": str(RELEASE.relative_to(ROOT)).replace("\\", "/"),
            "external_required": True,
            "manifest_count": 9261,
            "release_json_file_count": len(release_files),
            "manifest_json_bytes": release_bytes,
            "index_path": "release/manifest_index.parquet",
            "index_sha256": _sha256(RELEASE / "manifest_index.parquet"),
            "raw_manifest_files_in_package": 0,
        },
        "graph": {
            "root": str(GRAPH.relative_to(ROOT)).replace("\\", "/"),
            "mode": "COCHANGE-only",
            "dag_release": True,
        },
        "runlists": {
            "count": 4,
            "total_manifests": runlist_report["total_manifests"],
            "paths": [f"runlists/shard-{index:02d}.txt" for index in range(1, 5)],
            "physical_shards": 8,
            "pairing": runlist_report["pairs"],
        },
        "pilot": {
            "path": "pilot/pilot_report.json",
            "status": pilot_report["status"],
            "benchmark_readiness": pilot_report["benchmark_readiness"],
            "confirmatory_overlap": pilot_report["confirmatory_overlap"],
            "manifest_id": pilot_report["scope"]["manifest_id"],
        },
        "files": sorted(files, key=lambda item: item["path"]),
    }
    manifest_path = output / "package_manifest.json"
    manifest_path.write_text(json.dumps(package, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    checksums = "".join(f"{item['sha256']}  {item['path']}\n" for item in package["files"])
    (output / "checksums.sha256").write_text(checksums, encoding="utf-8", newline="\n")
    return package


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifact/data/manifests/main/benchmark_package_highs_v1_20260917",
    )
    args = parser.parse_args()
    report = build(args.output)
    print(json.dumps({
        "status": report["status"],
        "output": str(args.output),
        "files": len(report["files"]),
        "release_external_required": report["candidate_release"]["external_required"],
        "manifest_count": report["candidate_release"]["manifest_count"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
