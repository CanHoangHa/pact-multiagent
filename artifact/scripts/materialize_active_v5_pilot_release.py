"""Create four immutable active-v5 pilot release packages from Pilot-v9."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_ROOT = REPO_ROOT / "artifact"
if str(ARTIFACT_ROOT) not in sys.path:
    sys.path.insert(0, str(ARTIFACT_ROOT))

from materialize_cell_plan_lock import build_lock, collect_manifest_records, write_lock
from pact_artifact.coordination.protocol import load_runtime_protocol
from pact_artifact.coordination.release_contract import (
    build_release_descriptor,
    contract_json_bytes,
    validate_release_lock_pair,
)


OWNERS = {"01": "khang", "02": "nam", "03": "ha", "04": "khanh"}


def _path(value: str | Path, root: Path = REPO_ROOT) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (root / path).resolve()


def _repo_reference(path: Path, field: str) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError as error:
        raise ValueError(f"{field} must be inside the repository root") from error


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_index(path: Path, records: Sequence[dict[str, str]]) -> None:
    rows = [
        {
            "manifest_id": record["manifest_id"],
            "path": record["path"],
            "sha256": record["sha256"],
            "partition": "pilot",
            "evidence_class": "pilot",
        }
        for record in sorted(records, key=lambda item: item["manifest_id"])
    ]
    path.write_text(
        "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def materialize(args: argparse.Namespace) -> dict[str, Any]:
    bundle_root = _path(args.bundle_root)
    archive = _path(args.bundle_zip)
    shards_root = _path(args.shards_root)
    protocol_path = _path(args.protocol)
    parameters_path = _path(args.parameters)
    output_root = _path(args.output_root)
    runtime_output_root = _path(args.runtime_output_root)
    image_digest = args.image_digest or os.environ.get("PACT_EXECUTION_IMAGE", "")
    expected_bundle = args.expected_bundle_sha256.lower()
    if _sha256(archive) != expected_bundle:
        raise ValueError("Pilot-v9 bundle SHA-256 does not match the frozen input")
    if output_root.exists():
        raise FileExistsError(f"release output already exists: {output_root}")

    protocol = load_runtime_protocol(protocol_path)
    source_metadata = {
        "schema": "pact.active-v5-source/v1",
        "manifest_index_schema": "pact.active-v5-manifest-index/v1",
        "protocol_version": protocol.protocol_version,
        "protocol_checksum": protocol.checksum,
        "partition": "pilot",
        "evidence_class": "pilot",
        "lifecycle": "frozen_pilot",
        "freeze_status": "FROZEN",
        "eligibility": "active_v5",
    }
    temporary = output_root.with_name(f".{output_root.name}.tmp-{os.getpid()}")
    if temporary.exists():
        raise FileExistsError(f"temporary release output already exists: {temporary}")
    temporary.mkdir(parents=True)
    all_ids: set[str] = set()
    releases: list[dict[str, Any]] = []
    try:
        for shard, owner in OWNERS.items():
            shard_name = f"shard-{shard}"
            shard_path = shards_root / f"{shard_name}.txt"
            records = collect_manifest_records(
                shard_path=shard_path,
                bundle_root=bundle_root,
                archive_path=archive,
            )
            ids = {record["manifest_id"] for record in records}
            overlap = all_ids.intersection(ids)
            if overlap:
                raise ValueError(f"pilot shards overlap at {sorted(overlap)[0]}")
            all_ids.update(ids)

            release_id = f"pilot-v9-active-v5-{owner}-{shard_name}"
            release_namespace = f"pact/pilot-v9/active-v5/{shard_name}"
            cell_plan_id = f"pilot-v9-primary-{shard_name}"
            run_id = f"pilot-v9-active-v5-{owner}-{shard_name}-primary"
            final_dir = output_root / shard_name
            stage_dir = temporary / shard_name
            stage_dir.mkdir()
            final_index = final_dir / "manifest_index.jsonl"
            stage_index = stage_dir / "manifest_index.jsonl"
            _write_index(stage_index, records)
            final_lock = final_dir / "cell_plan_lock.json"
            stage_lock = stage_dir / "cell_plan_lock.json"
            final_release = final_dir / "release.json"
            result_path = runtime_output_root / "results" / f"{run_id}.csv"
            journal_path = Path(str(result_path) + ".journal.jsonl")
            lock = build_lock(
                shard_path=shard_path,
                bundle_root=bundle_root,
                archive_path=archive,
                protocol_path=protocol_path,
                parameters_path=parameters_path,
                cell_plan_family="primary_gamma",
                cell_plan_id=cell_plan_id,
                release_id=release_id,
                release_namespace=release_namespace,
                manifest_index_path=stage_index,
                manifest_index_reference=_repo_reference(final_index, "manifest index"),
                partition="pilot",
                run_id=run_id,
                machine=owner,
                shard=shard_name,
                output_path=result_path,
                journal_path=journal_path,
                image_digest=image_digest,
                bundle_generation_revision=args.bundle_generation_revision,
                analysis_revision=args.analysis_revision,
                package_lock_path=REPO_ROOT / "uv.lock",
                evidence_class="pilot",
                source_metadata=source_metadata,
                repo_root=REPO_ROOT,
            )
            write_lock(stage_lock, lock)
            release = build_release_descriptor(
                release_id=release_id,
                release_namespace=release_namespace,
                lifecycle="frozen_pilot",
                protocol_identity={
                    "path": _repo_reference(protocol_path, "protocol"),
                    "version": protocol.protocol_version,
                    "sha256": protocol.checksum,
                },
                manifest_index_identity={
                    "path": _repo_reference(final_index, "manifest index"),
                    "sha256": lock["manifest_index_sha256"],
                },
                partition="pilot",
                evidence_class="pilot",
                cell_plan_lock_reference={
                    "path": _repo_reference(final_lock, "cell-plan lock"),
                    "schema": lock["schema"],
                    "sha256": lock["lock_checksum"],
                },
                cell_plan_id=cell_plan_id,
                cell_plan_family="primary_gamma",
                cell_plan_checksum=lock["cell_plan_checksum"],
                result_schema_version="pact.result/v5",
                protocol_source=protocol_path,
                source_metadata=source_metadata,
                deterministic_controls=None,
                runtime_image_identity={
                    "status": "immutable_digest",
                    "identity": image_digest,
                },
            )
            validate_release_lock_pair(release, lock, protocol_source=protocol_path)
            stage_release = stage_dir / "release.json"
            stage_release.write_bytes(contract_json_bytes(release))
            releases.append(
                {
                    "shard": shard_name,
                    "owner": owner,
                    "manifest_count": len(records),
                    "cell_count": lock["cell_count"],
                    "run_id": run_id,
                    "release_path": _repo_reference(final_release, "release"),
                    "release_checksum": release["release_checksum"],
                    "lock_checksum": lock["lock_checksum"],
                    "output": result_path.as_posix(),
                    "journal": journal_path.as_posix(),
                }
            )
        if len(all_ids) != args.expected_manifest_count:
            raise ValueError(
                f"expected {args.expected_manifest_count} disjoint manifests, got {len(all_ids)}"
            )
        summary = {
            "schema": "pact.active-v5-pilot-release-set/v1",
            "evidence_class": "pilot",
            "bundle_sha256": expected_bundle,
            "execution_image": image_digest,
            "execution_revision": os.environ.get("PACT_BUILD_REVISION", ""),
            "repo_tree_sha256": os.environ.get("PACT_BUILD_TREE_SHA256", ""),
            "manifest_count": len(all_ids),
            "release_count": len(releases),
            "releases": releases,
        }
        (temporary / "release_set.json").write_bytes(contract_json_bytes(summary))
        output_root.parent.mkdir(parents=True, exist_ok=True)
        temporary.replace(output_root)
        return summary
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-root", default=".")
    parser.add_argument("--bundle-zip", required=True)
    parser.add_argument("--expected-bundle-sha256", required=True)
    parser.add_argument("--shards-root", required=True)
    parser.add_argument("--protocol", default="artifact/configs/runtime_protocol_v5.yaml")
    parser.add_argument("--parameters", default="artifact/configs/parameters.yaml")
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--runtime-output-root", required=True)
    parser.add_argument("--image-digest", default="")
    parser.add_argument("--bundle-generation-revision", required=True)
    parser.add_argument("--analysis-revision", required=True)
    parser.add_argument("--expected-manifest-count", type=int, default=1080)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    summary = materialize(_parser().parse_args(argv))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
