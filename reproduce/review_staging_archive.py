#!/usr/bin/env python3
"""Audit a proposed staging ZIP without extracting or promoting it to RC1.

This is a byte-integrity review, not final package verification, closure intake,
analysis reproduction, or a benchmark smoke run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any


SHA_RE = re.compile(r"^[0-9a-f]{64}$")
CONTROLS = {"ARTIFACT_MANIFEST.proposed.json", "SHA256SUMS.proposed.txt"}


def _relative(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError("path must be a normalized relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("path must be a normalized relative POSIX path")
    return value


def _hash(stream) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def review_archive(path: Path, *, metadata_only: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    missing: list[str] = []
    checked_files = checked_bytes = 0
    with zipfile.ZipFile(path) as archive:
        candidates = [
            item.filename
            for item in archive.infolist()
            if PurePosixPath(item.filename).name == "ARTIFACT_MANIFEST.proposed.json"
        ]
        # Historical control files are payloads, not competing active roots.
        # Choose the unique manifest that encloses every other manifest.
        candidates = [candidate for candidate in candidates if all(
            other.startswith(candidate.removesuffix("ARTIFACT_MANIFEST.proposed.json"))
            for other in candidates
        )]
        if len(candidates) != 1:
            raise ValueError("ZIP must contain exactly one proposed artifact manifest")
        prefix = candidates[0].removesuffix("ARTIFACT_MANIFEST.proposed.json")
        actual: dict[str, zipfile.ZipInfo] = {}
        for item in archive.infolist():
            if item.is_dir():
                continue
            if not item.filename.startswith(prefix):
                errors.append(f"file outside staging root: {item.filename}")
                continue
            relative = _relative(item.filename[len(prefix):])
            folded = relative.casefold()
            if folded in actual:
                errors.append(f"duplicate/case-colliding ZIP file: {relative}")
            actual[folded] = item
        manifest = json.loads(archive.read(prefix + "ARTIFACT_MANIFEST.proposed.json"))
        if not isinstance(manifest, dict) or manifest.get("schema") != "pact.replication-artifact-manifest/v1":
            raise ValueError("incompatible artifact manifest schema")
        files = manifest.get("files")
        if not isinstance(files, list) or not all(isinstance(item, dict) for item in files):
            raise ValueError("artifact manifest files must be a list of objects")
        sums: dict[str, str] = {}
        sums_text = archive.read(prefix + "SHA256SUMS.proposed.txt").decode("utf-8")
        for number, line in enumerate(sums_text.splitlines(), 1):
            match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
            if match is None:
                errors.append(f"invalid checksum line {number}")
                continue
            digest, relative = match.groups()
            relative = _relative(relative)
            if relative in sums:
                errors.append(f"duplicate checksum path: {relative}")
            sums[relative] = digest
        listed: set[str] = set()
        listed_folded: set[str] = set()
        for item in files:
            relative = _relative(item.get("path"))
            if relative in CONTROLS:
                errors.append(f"manifest must not hash control file: {relative}")
            if relative.casefold() in listed_folded:
                errors.append(f"duplicate/case-colliding manifest path: {relative}")
                continue
            listed.add(relative)
            listed_folded.add(relative.casefold())
            expected_hash = item.get("sha256")
            expected_size = item.get("size_bytes")
            if not isinstance(expected_hash, str) or not SHA_RE.fullmatch(expected_hash):
                errors.append(f"invalid manifest SHA-256: {relative}")
            if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size < 0:
                errors.append(f"invalid manifest size: {relative}")
            info = actual.get(relative.casefold())
            if info is None or info.filename != prefix + relative:
                missing.append(relative)
                continue
            if info.file_size != expected_size:
                errors.append(f"size mismatch: {relative}")
            if sums.get(relative) != expected_hash:
                errors.append(f"manifest/checksum-list disagreement: {relative}")
            if not metadata_only:
                with archive.open(info) as stream:
                    observed = _hash(stream)
                checked_files += 1
                checked_bytes += info.file_size
                if observed != expected_hash:
                    errors.append(f"payload SHA-256 mismatch: {relative}")
        expected_sums = listed | {"ARTIFACT_MANIFEST.proposed.json"}
        if set(sums) != expected_sums:
            errors.append("checksum-list path set differs from manifest plus manifest control")
        manifest_hash = hashlib.sha256(archive.read(prefix + "ARTIFACT_MANIFEST.proposed.json")).hexdigest()
        if sums.get("ARTIFACT_MANIFEST.proposed.json") != manifest_hash:
            errors.append("artifact manifest control SHA-256 mismatch")
        for info in actual.values():
            relative = info.filename[len(prefix):]
            if relative not in listed | CONTROLS:
                errors.append(f"unmanifested ZIP payload: {relative}")
            if "__pycache__" in PurePosixPath(relative).parts or relative.endswith(".pyc"):
                warnings.append(f"non-portable Python cache in staging: {relative}")

        lock = json.loads(archive.read(prefix + "PACKAGE_LOCK.proposed.json"))
        if not isinstance(lock, dict):
            raise ValueError("proposed package lock must be an object")
        source = lock.get("submission_source", {})
        if not isinstance(source, dict) or source.get("tree_sha256") in {None, "", "TBD"}:
            missing.append("submission_source.tree_sha256")
        if lock.get("unresolved_blockers"):
            warnings.append("Review unresolved_blockers against current reports; do not infer resolution from populated fields alone")
        role_counts = dict(sorted(Counter(str(item.get("role")) for item in files).items()))
        required_roles = {
            "primary_episode_csv": 4,
            "core_ablation_episode_csv": 4,
            "log_linear_episode_csv": 4,
            "log_linear_cell_plan_lock": 4,
            "established_episode_csv": 4,
            "operator_closure_archive": 16,
            "frozen_inputs_archive": 1,
            "runtime_protocol": 1,
            "docker_image_tar": 4,
            "expected_primary_summary": 1,
            "expected_core_ablation_summary": 1,
            "expected_log_linear_summary": 1,
            "expected_pact_reference_report": 1,
            "expected_established_summary": 1,
            "smoke_contract": 1,
            "full_rerun_contract": 1,
        }
        for role, count in required_roles.items():
            if role_counts.get(role, 0) != count:
                missing.append(f"required role {role}: expected {count}, found {role_counts.get(role, 0)}")
        for kind, role in (("smoke", "smoke_contract"), ("full", "full_rerun_contract")):
            for entry in files:
                if entry.get("role") != role:
                    continue
                contract = json.loads(archive.read(prefix + _relative(entry["path"])))
                if not isinstance(contract, dict):
                    errors.append(f"{role} must be an object")
                    continue
                if contract.get("schema") != "pact.replication-rerun-contract/v1" or contract.get("kind") != kind:
                    errors.append(f"{role} schema/kind mismatch")
                if contract.get("submission_commit") != source.get("commit"):
                    errors.append(f"{role} submission commit mismatch")
                if not isinstance(contract.get("steps"), list) or not contract["steps"]:
                    errors.append(f"{role} has no execution steps")
                if not isinstance(contract.get("postconditions"), dict):
                    errors.append(f"{role} has no postconditions object")
    return {
        "schema": "pact.staging-zip-review/v1",
        "archive": str(path.resolve()),
        "status": "INVALID" if errors else "INCOMPLETE" if missing else "BYTE_REVIEW_PASS_NOT_RC1",
        "package_status": "PROPOSED_NOT_RC1",
        "verification_scope": "metadata_only" if metadata_only else "manifested_payload_sha256_and_zip_crc",
        "checked_files": checked_files,
        "checked_bytes": checked_bytes,
        "manifest_entries": len(files),
        "role_counts": role_counts,
        "errors": errors,
        "missing": missing,
        "warnings": warnings,
        "not_performed": ["closure content verification", "Docker OCI verification", "analysis reproduction", "smoke/full benchmark", "paper build", "clean-room verification"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--metadata-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.report and args.report.resolve() == args.archive.resolve():
            raise ValueError("report must not overwrite the input ZIP")
        result = review_archive(args.archive, metadata_only=args.metadata_only)
        payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.report:
            if args.report.exists():
                raise ValueError("refusing to overwrite an existing report")
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(payload, encoding="utf-8", newline="\n")
        print(payload, end="")
        return 2 if result["errors"] else 3 if result["missing"] else 0
    except (OSError, ValueError, KeyError, UnicodeError, zipfile.BadZipFile) as exc:
        print(f"REVIEW ERROR: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
