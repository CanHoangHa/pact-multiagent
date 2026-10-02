#!/usr/bin/env python3
"""Audit a PROPOSED directory deeply without promoting it to an RC.

Runs payload/checksum/row/image checks using the current reproduction verifier.
Missing final roles remain missing; source governance and runtime gates are not
fabricated. Reports are written outside the proposed directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "artifact"))
from pact_artifact.reproduction.package import (  # noqa: E402
    PackageReport, _scan_result_rows, _verify_deep_roles_and_images, sha256_file, verify_package,
)
from review_staging_archive import CONTROLS, _relative  # noqa: E402


def audit(root: Path, report_path: Path) -> dict:
    root, report_path = root.resolve(), report_path.resolve()
    if root == report_path or root in report_path.parents:
        raise ValueError("report must be outside proposed staging")
    if report_path.exists():
        raise FileExistsError("refusing to overwrite an existing report")
    intake = verify_package(root, phase="intake", scan_rows=False)
    manifest_data = (root / "ARTIFACT_MANIFEST.proposed.json").read_bytes()
    manifest = json.loads(manifest_data)
    lock = json.loads((root / "PACKAGE_LOCK.proposed.json").read_text(encoding="utf-8"))
    report = PackageReport(phase="intake", package_root=str(root))
    report.errors.extend(intake.errors)
    report.missing.extend(intake.missing)
    entries = manifest["files"]
    paths = set()
    folded = set()
    sums = {}
    for line in (root / "SHA256SUMS.proposed.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            report.errors.append("invalid checksum line")
            continue
        digest, relative = match.groups()
        relative = _relative(relative)
        if relative in sums:
            report.errors.append(f"duplicate checksum path: {relative}")
        sums[relative] = digest
    for index, entry in enumerate(entries):
        relative = _relative(entry["path"])
        if relative in CONTROLS or relative.casefold() in folded:
            report.errors.append(f"duplicate/control manifest path: {relative}")
        paths.add(relative)
        folded.add(relative.casefold())
        path = root / relative
        if any(parent.is_symlink() for parent in (path, *path.parents) if parent != root and root in parent.parents):
            report.errors.append(f"symlink payload: {relative}")
            continue
        if not path.is_file():
            report.missing.append(relative)
            continue
        actual = sha256_file(path)
        if actual != entry["sha256"] or path.stat().st_size != entry["size_bytes"]:
            report.errors.append(f"payload SHA/size mismatch: {relative}")
        if sums.get(relative) != entry["sha256"]:
            report.errors.append(f"manifest/sums mismatch: {relative}")
        report.checked_files += 1
        report.checked_bytes += path.stat().st_size
        if index % 25 == 0:
            print(f"hash-checked {index + 1}/{len(entries)}", flush=True)
    if set(sums) != paths | {"ARTIFACT_MANIFEST.proposed.json"}:
        report.errors.append("checksum path set mismatch")
    if sums.get("ARTIFACT_MANIFEST.proposed.json") != hashlib.sha256(manifest_data).hexdigest():
        report.errors.append("manifest control SHA mismatch")
    actual_paths = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    if actual_paths != paths | CONTROLS:
        report.errors.append("unmanifested/missing staging files")
    # Missing roles are expected in PROPOSED, not data corruption. Every other
    # error, including image or row identity/count mismatch, remains an error.
    _verify_deep_roles_and_images(root, manifest, lock, report)
    role_missing = [error for error in report.errors if error.startswith("role ") and "; expected " in error]
    report.errors = [error for error in report.errors if error not in role_missing]
    report.missing.extend(role_missing)
    print("Scanning all four families for row counts/identity/duplicates/non-finite values", flush=True)
    _scan_result_rows(root, manifest, lock, report)
    report.finish()
    result = {"schema": "pact.proposed-readiness-audit/v1", "status": report.status, "exit_code": report.exit_code,
              "package_status": "PROPOSED_NOT_RC1", "verification": report.as_dict(),
              "manifest_sha256": hashlib.sha256(manifest_data).hexdigest(),
              "role_counts": dict(sorted(Counter(entry["role"] for entry in entries).items())),
              "not_performed": ["submission freeze", "closure content re-intake", "analysis comparison", "smoke/full benchmark", "paper build", "clean-room"]}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    result = audit(args.package_root, args.report)
    print(json.dumps(result, indent=2, sort_keys=True))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
