"""Validate the external candidate payload referenced by a handoff package."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .release_paths import CURRENT_CANDIDATE_RELEASE_TARGET, canonical_candidate_path


_REQUIRED_RELEASE_REPORTS = (
    "candidate_release_binding_report.json",
    "manifest_release_validation_report.json",
)


def validate_package_files(package_manifest: str | Path) -> dict[str, Any]:
    """Verify every bounded package payload before trusting its release metadata."""

    manifest_path = Path(package_manifest).resolve()
    try:
        package = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read benchmark package manifest {manifest_path}: {error}") from error
    if not isinstance(package, dict) or not isinstance(package.get("files"), list):
        raise ValueError("benchmark package manifest must contain a files list")

    package_root = manifest_path.parent
    seen: set[str] = set()
    verified: list[tuple[str, str]] = []
    for item in package["files"]:
        if not isinstance(item, dict):
            raise ValueError("benchmark package files entries must be objects")
        relative = str(item.get("path", "")).replace("\\", "/")
        if not relative or relative in seen:
            raise ValueError(f"invalid or duplicate package path: {relative!r}")
        seen.add(relative)
        payload = _repo_relative_path(package_root, relative)
        if not payload.is_file():
            raise FileNotFoundError(f"benchmark package payload is missing: {relative}")
        expected_size = item.get("bytes")
        if expected_size != payload.stat().st_size:
            raise ValueError(
                f"benchmark package size mismatch for {relative}: "
                f"expected {expected_size}, found {payload.stat().st_size}"
            )
        expected_sha = str(item.get("sha256", ""))
        actual_sha = _sha256(payload)
        if expected_sha != actual_sha:
            raise ValueError(
                f"benchmark package SHA-256 mismatch for {relative}: "
                f"expected {expected_sha}, found {actual_sha}"
            )
        verified.append((relative, actual_sha))

    checksum_path = package_root / "checksums.sha256"
    try:
        declared = checksum_path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read benchmark package checksums: {checksum_path}") from error
    expected_lines = [f"{digest}  {relative}" for relative, digest in sorted(verified)]
    if declared != expected_lines:
        raise ValueError("checksums.sha256 does not exactly match package_manifest.json")
    return {
        "status": "PASS",
        "package_manifest": str(manifest_path),
        "verified_files": len(verified),
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_relative_path(repo_root: Path, relative: str) -> Path:
    candidate = (repo_root / Path(relative)).resolve()
    try:
        candidate.relative_to(repo_root.resolve())
    except ValueError as error:
        raise ValueError(f"external release path escapes repository root: {relative}") from error
    return candidate


def validate_external_candidate_release(
    package_manifest: str | Path,
    *,
    repo_root: str | Path,
) -> dict[str, Any]:
    """Validate the external release contract without hashing every manifest.

    The package carries the authoritative index and reports, while the manifest
    JSON files stay outside Git.  The index checksum is therefore checked here;
    individual manifest checksums remain bound by the index and are checked by
    the runlist/release validators as each input is consumed.
    """

    package_path = Path(package_manifest).resolve()
    root = Path(repo_root).resolve()
    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read benchmark package manifest {package_path}: {error}") from error
    if not isinstance(package, dict):
        raise ValueError("benchmark package manifest must be a JSON object")

    candidate = package.get("candidate_release")
    if not isinstance(candidate, dict):
        raise ValueError("benchmark package manifest has no candidate_release object")
    if candidate.get("external_required") is not True:
        raise ValueError("candidate_release.external_required must be true")
    if candidate.get("raw_manifest_files_in_package") != 0:
        raise ValueError("external candidate package must not contain raw manifest JSON files")

    declared_root = str(candidate.get("root", "")).replace("\\", "/")
    resolved_root = canonical_candidate_path(declared_root)
    if resolved_root != CURRENT_CANDIDATE_RELEASE_TARGET:
        raise ValueError(
            "candidate release root is not the canonical external root: "
            f"{declared_root!r} (expected {CURRENT_CANDIDATE_RELEASE_TARGET!r})"
        )
    release_root = _repo_relative_path(root, resolved_root)
    if not release_root.is_dir():
        raise FileNotFoundError(
            "external candidate release is missing: "
            f"{resolved_root}; acquire/mount the immutable release before running"
        )

    expected_count = candidate.get("manifest_count")
    expected_index_sha = str(candidate.get("index_sha256", ""))
    if not isinstance(expected_count, int) or expected_count <= 0:
        raise ValueError("candidate_release.manifest_count must be a positive integer")
    index = release_root / "manifest_index.parquet"
    if not index.is_file():
        raise FileNotFoundError(f"external candidate index is missing: {index}")
    actual_index_sha = _sha256(index)
    if actual_index_sha != expected_index_sha:
        raise ValueError(
            "external candidate index SHA-256 mismatch: "
            f"expected {expected_index_sha}, found {actual_index_sha}"
        )

    try:
        from .workload_revision.core import read_rows
    except ImportError as error:
        raise ValueError(
            "external candidate index validation requires the data extra: "
            "install with `python -m pip install -e '.[data]'`"
        ) from error
    rows = read_rows(index, columns=["path"])
    if len(rows) != expected_count:
        raise ValueError(
            f"external candidate manifest index count mismatch: expected {expected_count}, found {len(rows)}"
        )
    missing: list[str] = []
    for row in rows:
        indexed_path = canonical_candidate_path(str(row.get("path", "")))
        prefix = CURRENT_CANDIDATE_RELEASE_TARGET + "/"
        if not indexed_path.startswith(prefix):
            missing.append(f"outside canonical root: {indexed_path}")
            continue
        relative = indexed_path[len(prefix):]
        if not (release_root / Path(relative)).is_file():
            missing.append(indexed_path)
    if missing:
        raise FileNotFoundError(
            "external candidate manifests missing (first entries): "
            + ", ".join(missing[:5])
        )

    for report_name in _REQUIRED_RELEASE_REPORTS:
        if not (release_root / report_name).is_file():
            raise FileNotFoundError(f"external candidate release report is missing: {release_root / report_name}")

    json_count = sum(1 for path in release_root.rglob("*.json") if path.is_file())
    expected_json_count = candidate.get("release_json_file_count")
    if expected_json_count != json_count:
        raise ValueError(
            "external candidate JSON file count mismatch: "
            f"expected {expected_json_count}, found {json_count}"
        )
    return {
        "status": "PASS",
        "package_manifest": str(package_path),
        "declared_root": declared_root,
        "resolved_root": resolved_root,
        "external_required": True,
        "manifest_count": len(rows),
        "release_json_file_count": json_count,
        "index_sha256": actual_index_sha,
        "raw_manifest_files_in_package": 0,
    }
