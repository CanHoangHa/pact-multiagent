"""Validate the external candidate payload referenced by a handoff package."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any, Iterable

from .release_paths import CURRENT_CANDIDATE_RELEASE_TARGET, canonical_candidate_path


_REQUIRED_RELEASE_REPORTS = (
    "candidate_release_binding_report.json",
    "manifest_release_validation_report.json",
)

_TEXT_SUFFIXES = frozenset({".json", ".jsonl", ".md", ".txt", ".yaml", ".yml", ".toml"})
_PACKAGE_CONTROL_FILES = frozenset({"package_manifest.json", "checksums.sha256"})


def canonical_payload_bytes(payload: bytes, suffix: str) -> bytes:
    """Return the bytes covered by the package checksum contract.

    Text files use LF line endings; binary files are hashed byte-for-byte.  The
    validator never writes these bytes back to disk, so a changed package cannot
    be silently repaired while it is being checked.
    """

    if suffix.lower() in _TEXT_SUFFIXES:
        return payload.replace(b"\r\n", b"\n")
    return payload


def _safe_relative_path(value: object, *, source: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{source} path must be a non-empty string")
    if "\\" in value:
        raise ValueError(f"{source} path must use POSIX separators: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"{source} path is not a safe relative path: {value!r}")
    normalized = path.as_posix()
    if normalized != value:
        raise ValueError(f"{source} path is not canonical: {value!r}")
    return normalized


def _parse_checksums(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"cannot read checksum file {path}: {error}") from error
    checksums: dict[str, str] = {}
    for line_number, line in enumerate(lines, start=1):
        if not line or "  " not in line:
            raise ValueError(f"invalid checksum line {line_number} in {path}")
        digest, relative = line.split("  ", 1)
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ValueError(f"invalid SHA-256 on checksum line {line_number} in {path}")
        relative = _safe_relative_path(relative, source=f"checksum line {line_number}")
        if relative in checksums:
            raise ValueError(f"duplicate checksum path: {relative}")
        checksums[relative] = digest
    return checksums


def _filesystem_payload_paths(root: Path) -> set[str]:
    paths: set[str] = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"package contains symlink: {path.relative_to(root).as_posix()}")
        if path.is_dir():
            continue
        relative = _safe_relative_path(path.relative_to(root).as_posix(), source="filesystem")
        if relative not in _PACKAGE_CONTROL_FILES:
            paths.add(relative)
    return paths


def validate_package_closure(
    package_manifest: str | Path,
    *,
    package_root: str | Path | None = None,
) -> dict[str, Any]:
    """Validate one package manifest, checksum file, and payload tree exactly.

    The two control files are intentionally excluded from the payload inventory;
    every other regular file must appear exactly once in both the JSON manifest
    and ``checksums.sha256``.  Payload hashes use the canonical representation
    above without mutating the package.
    """

    manifest_path = Path(package_manifest).resolve()
    root = Path(package_root).resolve() if package_root is not None else manifest_path.parent
    if manifest_path != root / "package_manifest.json":
        raise ValueError("package manifest must be package_manifest.json at package root")
    if not root.is_dir():
        raise FileNotFoundError(f"package root is missing: {root}")
    try:
        package = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read package manifest {manifest_path}: {error}") from error
    if not isinstance(package, dict) or not isinstance(package.get("files"), list):
        raise ValueError("package manifest must contain a files list")

    manifest_entries: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(package["files"]):
        if not isinstance(item, dict):
            raise ValueError(f"package files[{index}] must be an object")
        relative = _safe_relative_path(item.get("path"), source=f"manifest files[{index}]")
        if relative in _PACKAGE_CONTROL_FILES:
            raise ValueError(f"package control file must not be listed as payload: {relative}")
        if relative in manifest_entries:
            raise ValueError(f"duplicate manifest path: {relative}")
        digest = item.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"invalid manifest SHA-256 for {relative}")
        declared_bytes = item.get("bytes")
        if not isinstance(declared_bytes, int) or declared_bytes < 0:
            raise ValueError(f"invalid manifest byte count for {relative}")
        manifest_entries[relative] = {"sha256": digest, "bytes": declared_bytes}

    checksum_path = root / "checksums.sha256"
    if not checksum_path.is_file():
        raise FileNotFoundError(f"package checksum file is missing: {checksum_path}")
    checksum_entries = _parse_checksums(checksum_path)
    manifest_paths = set(manifest_entries)
    checksum_paths = set(checksum_entries)
    filesystem_paths = _filesystem_payload_paths(root)
    if manifest_paths != checksum_paths:
        raise ValueError(
            "manifest/checksum inventory mismatch: "
            f"manifest_only={sorted(manifest_paths - checksum_paths)}, "
            f"checksum_only={sorted(checksum_paths - manifest_paths)}"
        )
    if manifest_paths != filesystem_paths:
        raise ValueError(
            "manifest/filesystem inventory mismatch: "
            f"manifest_only={sorted(manifest_paths - filesystem_paths)}, "
            f"filesystem_only={sorted(filesystem_paths - manifest_paths)}"
        )

    mismatches: dict[str, list[str]] = {}
    for relative, item in manifest_entries.items():
        payload = root / Path(relative)
        if not payload.is_file():
            mismatches.setdefault(relative, []).append("missing")
            continue
        actual_bytes = canonical_payload_bytes(payload.read_bytes(), payload.suffix)
        actual_digest = hashlib.sha256(actual_bytes).hexdigest()
        if item["bytes"] != len(actual_bytes):
            mismatches.setdefault(relative, []).append(
                f"byte count expected {item['bytes']}, found {len(actual_bytes)}"
            )
        if item["sha256"] != actual_digest:
            mismatches.setdefault(relative, []).append(
                f"manifest SHA-256 expected {item['sha256']}, found {actual_digest}"
            )
        if checksum_entries[relative] != actual_digest:
            mismatches.setdefault(relative, []).append(
                f"checksum SHA-256 expected {checksum_entries[relative]}, found {actual_digest}"
            )
    if mismatches:
        details = "\n".join(
            f"- {relative}: {'; '.join(reasons)}"
            for relative, reasons in sorted(mismatches.items())
        )
        raise ValueError(f"package payload mismatches:\n{details}")

    return {
        "status": "PASS",
        "package_manifest": str(manifest_path),
        "package_root": str(root),
        "files": len(manifest_entries),
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _has_symlink_component(root: Path, relative: str) -> bool:
    current = root
    for component in Path(relative).parts:
        current /= component
        if current.is_symlink():
            return True
    return False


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
    requested_manifests: Iterable[str | Path] = (),
) -> dict[str, Any]:
    """Validate the external release contract and every indexed manifest.

    The package carries the authoritative index and reports, while the manifest
    JSON files stay outside Git.  The index checksum and every indexed manifest
    checksum are checked here before any runlist input is consumed.
    """

    # Keep package closure/help/test imports independent from the optional data
    # stack.  PyArrow is needed only when reading the external Parquet index.
    from .workload_revision.core import read_rows

    requested_manifests = tuple(requested_manifests)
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
    expected_index_sha = candidate.get("index_sha256")
    if not _valid_sha256(expected_index_sha):
        raise ValueError("candidate_release.index_sha256 must be a lowercase SHA-256 digest")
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

    rows = read_rows(index, columns=["path", "sha256"])
    if len(rows) != expected_count:
        raise ValueError(
            f"external candidate manifest index count mismatch: expected {expected_count}, found {len(rows)}"
        )
    missing: list[str] = []
    indexed_checksums: dict[str, str] = {}
    for row in rows:
        raw_indexed_path = row.get("path")
        try:
            indexed_path = _safe_relative_path(
                canonical_candidate_path(str(raw_indexed_path)),
                source="manifest index",
            )
        except ValueError as error:
            missing.append(f"invalid index path {raw_indexed_path!r}: {error}")
            continue
        prefix = CURRENT_CANDIDATE_RELEASE_TARGET + "/"
        if not indexed_path.startswith(prefix):
            missing.append(f"outside canonical root: {indexed_path}")
            continue
        indexed_checksum = row.get("sha256")
        if not _valid_sha256(indexed_checksum):
            missing.append(f"invalid index checksum: {indexed_path}")
            continue
        if indexed_path in indexed_checksums:
            missing.append(f"duplicate index path: {indexed_path}")
            continue
        indexed_checksums[indexed_path] = indexed_checksum
        relative = indexed_path[len(prefix):]
        candidate_path = release_root / Path(relative)
        if _has_symlink_component(release_root, relative):
            missing.append(f"indexed manifest is a symlink: {indexed_path}")
            continue
        try:
            candidate_path.resolve().relative_to(release_root.resolve())
        except ValueError:
            missing.append(f"indexed manifest escapes release root: {indexed_path}")
            continue
        if not candidate_path.is_file():
            missing.append(indexed_path)
            continue
        actual_checksum = hashlib.sha256(
            canonical_payload_bytes(candidate_path.read_bytes(), candidate_path.suffix)
        ).hexdigest()
        if actual_checksum != indexed_checksum:
            missing.append(
                f"indexed manifest checksum mismatch: {indexed_path} "
                f"expected {indexed_checksum}, found {actual_checksum}"
            )
    for candidate_path in release_root.rglob("*"):
        if candidate_path.is_symlink():
            missing.append(f"release contains symlink: {candidate_path.relative_to(release_root).as_posix()}")
    if missing:
        raise FileNotFoundError(
            "external candidate manifests missing (first entries): "
            + ", ".join(missing[:5])
        )

    requested_failures: list[str] = []
    for raw_path in requested_manifests:
        requested_path = Path(raw_path).resolve()
        try:
            relative = requested_path.relative_to(root).as_posix()
        except ValueError:
            requested_failures.append(f"requested manifest escapes repository root: {raw_path}")
            continue
        indexed_path = canonical_candidate_path(relative)
        expected_checksum = indexed_checksums.get(indexed_path)
        if expected_checksum is None:
            requested_failures.append(f"requested manifest is absent from verified index: {indexed_path}")
            continue
        if not requested_path.is_file():
            requested_failures.append(f"requested manifest is missing: {indexed_path}")
            continue
        actual_checksum = hashlib.sha256(
            canonical_payload_bytes(requested_path.read_bytes(), requested_path.suffix)
        ).hexdigest()
        if actual_checksum != expected_checksum:
            requested_failures.append(
                f"requested manifest checksum mismatch: {indexed_path} "
                f"expected {expected_checksum}, found {actual_checksum}"
            )
    if requested_failures:
        raise ValueError("requested candidate manifest verification failed: " + "; ".join(requested_failures))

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
        "requested_manifests_verified": len(tuple(requested_manifests)),
    }
