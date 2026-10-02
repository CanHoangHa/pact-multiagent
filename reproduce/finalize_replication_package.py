#!/usr/bin/env python3
"""Freeze a verified proposal into a source-bound immutable replication RC.

The proposal is never modified. Every manifested payload is rehashed while it
is copied into a new directory. Final controls are then generated without
self-referential checksums and the resulting package is verified in final
mode before this command returns success.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "artifact"))
sys.path.insert(0, str(ROOT / "reproduce"))

from pact_artifact.coordination.source_identity import tracked_tree_sha256  # noqa: E402
from pact_artifact.reproduction.package import sha256_file, verify_package  # noqa: E402

from build_rerun_contracts import write_contracts  # noqa: E402
from prepare_staging_revision import json_bytes  # noqa: E402

PILOT_GATE_SHA256 = "837f8f23a0d7294a71733dd0a572d738a8bf7dde99eb265d01244459737f733b"
CONTROL_FILES = {
    "ARTIFACT_MANIFEST.proposed.json",
    "SHA256SUMS.proposed.txt",
}
REMAPPED_PROPOSAL_FILES = {
    "PACKAGE_LOCK.proposed.json": "reports/pre-finalization/PACKAGE_LOCK.proposed.json",
    "RAW_AVAILABILITY.proposed.json": "reports/pre-finalization/RAW_AVAILABILITY.proposed.json",
    "README-HANDOFF.txt": "reports/pre-finalization/README-HANDOFF.txt",
}


def _relative(value: str) -> str:
    if not value or "\\" in value:
        raise ValueError(f"unsafe package path: {value!r}")
    raw_parts = value.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise ValueError(f"unsafe package path: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute():
        raise ValueError(f"unsafe package path: {value!r}")
    return path.as_posix()


def _git(source: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=source, check=True, capture_output=True, text=True
    )
    return completed.stdout.strip()


def _clean_source_identity(source: Path) -> tuple[str, str]:
    commit = _git(source, "rev-parse", "HEAD")
    if _git(source, "status", "--porcelain"):
        raise ValueError("submission source must be a clean checkout")
    if len(commit) != 40 or any(char not in "0123456789abcdef" for char in commit):
        raise ValueError("submission source commit is not an exact lowercase Git SHA")
    return commit, tracked_tree_sha256(source)


def _entry(path: Path, relative: str, role: str, **identity: Any) -> dict[str, Any]:
    return {
        "path": _relative(relative),
        "role": role,
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        **identity,
    }


def _copy_verified(
    source_root: Path,
    output_root: Path,
    item: dict[str, Any],
    *,
    destination: str | None = None,
    role: str | None = None,
) -> dict[str, Any]:
    original = _relative(str(item["path"]))
    relative = _relative(destination or original)
    source = source_root.joinpath(*PurePosixPath(original).parts)
    target = output_root.joinpath(*PurePosixPath(relative).parts)
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"proposal payload is missing or a symlink: {original}")
    if source.stat().st_size != item.get("size_bytes") or sha256_file(source) != item.get("sha256"):
        raise ValueError(f"proposal payload differs from its manifest: {original}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"duplicate final payload path: {relative}")
    shutil.copyfile(source, target)
    if target.stat().st_size != item["size_bytes"] or sha256_file(target) != item["sha256"]:
        raise ValueError(f"copied payload verification failed: {relative}")
    copied = dict(item)
    copied["path"] = relative
    if role is not None:
        copied["role"] = role
    return copied


def _write_payload(
    output_root: Path,
    entries: dict[str, dict[str, Any]],
    relative: str,
    data: bytes,
    role: str,
    **identity: Any,
) -> Path:
    relative = _relative(relative)
    path = output_root.joinpath(*PurePosixPath(relative).parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"refusing to overwrite final payload: {relative}")
    path.write_bytes(data)
    entries[relative] = _entry(path, relative, role, **identity)
    return path


def _final_lock(
    proposed: dict[str, Any],
    *,
    commit: str,
    tree_sha256: str,
    archive_path: str,
    archive_sha256: str,
    package_version: str,
) -> dict[str, Any]:
    lock = json.loads(json.dumps(proposed))
    lock["status"] = "LOCKED"
    lock["package_version"] = package_version
    lock["submission_source"] = {
        "commit": commit,
        "tree_sha256": tree_sha256,
        "status": "LOCKED",
        "source_archive_path": archive_path,
        "source_archive_sha256": archive_sha256,
        "planned_final_tag": proposed.get("submission_source", {}).get(
            "planned_final_tag", "fse2027-submission-v1"
        ),
    }
    lock.pop("unresolved_blockers", None)
    return lock


def finalize(
    proposal: Path,
    output: Path,
    source: Path,
    pilot_gate: Path,
    *,
    package_version: str,
    deep_verify: bool,
) -> dict[str, Any]:
    proposal, output, source, pilot_gate = (
        proposal.resolve(), output.resolve(), source.resolve(), pilot_gate.resolve()
    )
    if output.exists():
        raise FileExistsError("final output directory must be new")
    if output == proposal or proposal in output.parents:
        raise ValueError("final output must be outside the immutable proposal")
    if sha256_file(pilot_gate) != PILOT_GATE_SHA256:
        raise ValueError("pilot gate SHA-256 differs from the frozen released gate")

    commit, tree = _clean_source_identity(source)
    proposed_lock = json.loads(
        (proposal / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8")
    )
    if proposed_lock.get("status") != "PROPOSED":
        raise ValueError("input package is not a proposal")
    manifest_bytes = (proposal / "ARTIFACT_MANIFEST.proposed.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("schema") != "pact.replication-artifact-manifest/v1":
        raise ValueError("proposal artifact manifest schema is incompatible")

    output.mkdir(parents=True)
    entries: dict[str, dict[str, Any]] = {}
    for item in manifest.get("files", []):
        original = _relative(str(item.get("path", "")))
        destination = REMAPPED_PROPOSAL_FILES.get(original)
        role = "historical_intake_metadata" if destination else None
        copied = _copy_verified(
            proposal, output, item, destination=destination, role=role
        )
        if copied["path"] in entries:
            raise ValueError(f"duplicate copied payload: {copied['path']}")
        entries[copied["path"]] = copied

    for name in sorted(CONTROL_FILES, key=str.encode):
        path = proposal / name
        _write_payload(
            output,
            entries,
            f"reports/pre-finalization/{name}",
            path.read_bytes(),
            "historical_intake_metadata",
        )

    # Preserve the exact clean source tree independently of the Git remote.
    source_archive_relative = f"source/submission-source-{commit[:12]}.zip"
    source_archive = output.joinpath(*PurePosixPath(source_archive_relative).parts)
    source_archive.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "archive", "--format=zip", f"--output={source_archive}", commit],
        cwd=source,
        check=True,
    )
    source_archive_sha = sha256_file(source_archive)
    entries[source_archive_relative] = _entry(
        source_archive,
        source_archive_relative,
        "submission_source_archive",
        source_revision=commit,
        repo_tree_sha256=tree,
    )

    # The finalizer itself is part of the portable tooling surface.
    finalizer_relative = "reproduce/finalize_replication_package.py"
    finalizer_source = source / finalizer_relative
    finalizer_target = output / finalizer_relative
    if finalizer_relative not in entries:
        finalizer_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(finalizer_source, finalizer_target)
        entries[finalizer_relative] = _entry(
            finalizer_target, finalizer_relative, "reproduction_tooling"
        )

    pilot_relative = "shared/pilot/pilot-v9-gate-decision.json"
    _write_payload(
        output,
        entries,
        pilot_relative,
        pilot_gate.read_bytes(),
        "frozen_pilot_gate",
    )

    contracts_root = output / "reproduce/contracts"
    contract_report = write_contracts(
        contracts_root, source=source, submission_commit=commit
    )
    for kind, role in (("smoke", "smoke_contract"), ("full", "full_rerun_contract")):
        relative = f"reproduce/contracts/{kind}_rerun_contract.json"
        entries[relative] = _entry(output / relative, relative, role)
    contract_report_relative = "reproduce/contracts/report.json"
    entries[contract_report_relative] = _entry(
        output / contract_report_relative,
        contract_report_relative,
        "package_metadata",
    )

    lock = _final_lock(
        proposed_lock,
        commit=commit,
        tree_sha256=tree,
        archive_path=source_archive_relative,
        archive_sha256=source_archive_sha,
        package_version=package_version,
    )
    _write_payload(
        output, entries, "PACKAGE_LOCK.json", json_bytes(lock), "package_lock"
    )
    _write_payload(
        output,
        entries,
        "RAW_AVAILABILITY.json",
        (proposal / "RAW_AVAILABILITY.proposed.json").read_bytes(),
        "raw_availability",
    )
    readme = (
        f"PACT immutable replication package {package_version}\n"
        f"Submission source commit: {commit}\n"
        f"Tracked-tree SHA-256: {tree}\n"
        "Run reproduce/verify_package.py --package-root <this-directory> --phase final.\n"
        "Then follow reproduce/PERSON3_CLEAN_ROOM.md for analysis and smoke.\n"
        "A later manuscript change requires a new source commit and a new package RC.\n"
    ).encode("utf-8")
    _write_payload(output, entries, "README-HANDOFF.txt", readme, "package_metadata")

    finalization = {
        "schema": "pact.replication-finalization/v1",
        "status": "FINAL_CONTROLS_CREATED",
        "package_version": package_version,
        "source_commit": commit,
        "tree_sha256": tree,
        "proposal_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "source_archive_sha256": source_archive_sha,
        "pilot_gate_sha256": PILOT_GATE_SHA256,
        "contracts": contract_report,
        "proposal_modified": False,
        "full_benchmark_executed": False,
    }
    _write_payload(
        output,
        entries,
        "reports/FINALIZATION.json",
        json_bytes(finalization),
        "package_metadata",
    )

    final_manifest = {
        "schema": "pact.replication-artifact-manifest/v1",
        "files": sorted(entries.values(), key=lambda item: item["path"].encode()),
    }
    manifest_raw = json_bytes(final_manifest)
    (output / "ARTIFACT_MANIFEST.json").write_bytes(manifest_raw)
    sums = {item["path"]: item["sha256"] for item in final_manifest["files"]}
    sums["ARTIFACT_MANIFEST.json"] = hashlib.sha256(manifest_raw).hexdigest()
    sums_raw = "".join(
        f"{sums[path]}  {path}\n" for path in sorted(sums, key=str.encode)
    ).encode("utf-8")
    (output / "SHA256SUMS.txt").write_bytes(sums_raw)

    verification = verify_package(output, phase="final", scan_rows=deep_verify)
    result = {
        "schema": "pact.replication-finalization-report/v1",
        "status": "PASS" if verification.exit_code == 0 else "FAIL",
        "package_root": str(output),
        "package_version": package_version,
        "source_commit": commit,
        "tree_sha256": tree,
        "artifact_manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "sha256sums_sha256": hashlib.sha256(sums_raw).hexdigest(),
        "verification": verification.as_dict(),
    }
    report_path = output.parent / f"{output.name}.finalization-report.json"
    report_path.write_bytes(json_bytes(result))
    if verification.exit_code:
        raise ValueError(f"final package verification failed: {verification.as_dict()}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--pilot-gate", type=Path, required=True)
    parser.add_argument("--package-version", default="rc1")
    parser.add_argument("--deep-verify", action="store_true")
    args = parser.parse_args()
    result = finalize(
        args.proposal_root,
        args.output_root,
        args.source_root,
        args.pilot_gate,
        package_version=args.package_version,
        deep_verify=args.deep_verify,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
