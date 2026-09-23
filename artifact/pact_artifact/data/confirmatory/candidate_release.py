"""Canonical non-self-referential identities for a Candidate-G40 payload."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import zipfile
from typing import Any, Mapping


INVENTORY_SCHEMA = "pact.candidate-g40-payload-inventory/v1"
PROVENANCE_SCHEMA = "pact.candidate-g40-provenance/v1"
RELEASE_SCHEMA = "pact.candidate-g40-release/v1"
PROVENANCE_FILENAME = "candidate_provenance.json"


class CandidateReleaseError(ValueError):
    """A Candidate-G40 payload cannot be identified or verified safely."""


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_json_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tracked_tree_sha256(repository_root: str | Path) -> str:
    """Canonical tracked-tree identity, owned by the Candidate release boundary."""

    root = Path(repository_root)
    try:
        output = subprocess.run(
            ["git", "ls-files", "-s", "-z"],
            cwd=root,
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise CandidateReleaseError("cannot read tracked Git tree") from error
    return hashlib.sha256(output).hexdigest()


def payload_inventory(
    roots: Mapping[str, str | Path],
    *,
    excluded_names: frozenset[str] = frozenset({PROVENANCE_FILENAME}),
) -> list[dict[str, Any]]:
    """Return one stable inventory for payload files only, never its descriptor."""

    entries: list[dict[str, Any]] = []
    for label, raw_root in sorted(roots.items()):
        root = Path(raw_root).resolve()
        if not root.is_dir():
            raise CandidateReleaseError(f"payload root does not exist: {root}")
        for path in sorted(root.rglob("*")):
            if path.is_dir():
                continue
            if path.is_symlink():
                raise CandidateReleaseError(f"payload cannot contain symlink: {path}")
            if path.name in excluded_names:
                continue
            relative = path.relative_to(root).as_posix()
            entries.append(
                {
                    "path": f"{label}/{relative}",
                    "sha256": sha256_file(path),
                    "size_bytes": path.stat().st_size,
                }
            )
    if not entries:
        raise CandidateReleaseError("Candidate payload inventory is empty")
    paths = [str(entry["path"]) for entry in entries]
    if len(paths) != len(set(paths)):
        raise CandidateReleaseError("Candidate payload inventory has duplicate paths")
    return sorted(entries, key=lambda entry: str(entry["path"]))


def candidate_payload_root(entries: list[dict[str, Any]]) -> str:
    if not entries:
        raise CandidateReleaseError("Candidate payload inventory is empty")
    return canonical_json_sha256({"schema": INVENTORY_SCHEMA, "files": entries})


def ordered_membership_sha256(rows: list[dict[str, Any]]) -> str:
    """Hash only the frozen ordered cohort identity, never presentation metadata."""

    normalized = []
    for rank, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or int(row.get("candidate_rank", 0)) != rank:
            raise CandidateReleaseError("membership ranks must be contiguous")
        normalized.append(
            {
                "candidate_rank": rank,
                "repository_id": str(row.get("repository_id", "")),
                "base_commit_full": str(row.get("base_commit_full", "")),
                "source_partition": str(row.get("source_partition", "")),
                "reserve_rank": row.get("reserve_rank"),
            }
        )
    if not normalized or any(not row["repository_id"] or not row["base_commit_full"] for row in normalized):
        raise CandidateReleaseError("membership rows are incomplete")
    return canonical_json_sha256({"schema": "pact.candidate-g40-membership/v1", "rows": normalized})


def build_provenance_manifest(roots: Mapping[str, str | Path]) -> dict[str, Any]:
    inventory = payload_inventory(roots)
    return {
        "schema": PROVENANCE_SCHEMA,
        "candidate_payload_root": candidate_payload_root(inventory),
        "inventory_schema": INVENTORY_SCHEMA,
        "files": inventory,
    }


def write_provenance_manifest(path: str | Path, roots: Mapping[str, str | Path]) -> dict[str, Any]:
    destination = Path(path)
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite provenance manifest: {destination}")
    manifest = build_provenance_manifest(roots)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def verify_candidate_payload(
    roots: Mapping[str, str | Path],
    provenance_path: str | Path,
    *,
    expected_payload_root: str | None = None,
) -> dict[str, Any]:
    source = Path(provenance_path)
    try:
        manifest = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise CandidateReleaseError(f"cannot read provenance manifest: {source}") from error
    if not isinstance(manifest, dict) or manifest.get("schema") != PROVENANCE_SCHEMA:
        raise CandidateReleaseError("invalid Candidate provenance schema")
    declared_files = manifest.get("files")
    declared_root = manifest.get("candidate_payload_root")
    if not isinstance(declared_files, list) or not isinstance(declared_root, str):
        raise CandidateReleaseError("Candidate provenance is incomplete")
    actual_files = payload_inventory(roots)
    actual_root = candidate_payload_root(actual_files)
    if declared_files != actual_files or declared_root != actual_root:
        raise CandidateReleaseError("Candidate payload differs from provenance inventory")
    if expected_payload_root is not None and expected_payload_root != actual_root:
        raise CandidateReleaseError("Candidate payload differs from external release root")
    return {
        "schema": PROVENANCE_SCHEMA,
        "status": "PASS",
        "candidate_payload_root": actual_root,
        "files": len(actual_files),
    }


def verify_candidate_bundle(
    bundle_path: str | Path,
    roots: Mapping[str, str | Path],
    provenance_path: str | Path,
) -> dict[str, Any]:
    """Require the ZIP to contain exactly the canonical payload plus provenance."""

    bundle = Path(bundle_path)
    payload = verify_candidate_payload(roots, provenance_path)
    manifest = json.loads(Path(provenance_path).read_text(encoding="utf-8-sig"))
    expected = {str(row["path"]): row for row in manifest["files"]}
    provenance_member = f"graph/{PROVENANCE_FILENAME}"
    try:
        with zipfile.ZipFile(bundle) as archive:
            files = [info for info in archive.infolist() if not info.is_dir()]
            names = [info.filename for info in files]
            if len(names) != len(set(names)):
                raise CandidateReleaseError("Candidate bundle has duplicate members")
            if any(
                "\\" in name
                or name.startswith("/")
                or ".." in Path(name).parts
                for name in names
            ):
                raise CandidateReleaseError("Candidate bundle has an unsafe member path")
            if set(names) != set(expected) | {provenance_member}:
                raise CandidateReleaseError("Candidate bundle inventory differs from payload")
            for name, row in expected.items():
                content = archive.read(name)
                if len(content) != int(row["size_bytes"]) or hashlib.sha256(content).hexdigest() != row["sha256"]:
                    raise CandidateReleaseError(f"Candidate bundle member differs: {name}")
            if archive.read(provenance_member) != Path(provenance_path).read_bytes():
                raise CandidateReleaseError("Candidate bundle provenance differs from source")
    except (OSError, zipfile.BadZipFile, KeyError) as error:
        raise CandidateReleaseError(f"cannot verify Candidate bundle: {bundle}") from error
    return {
        **payload,
        "bundle_sha256": sha256_file(bundle),
        "bundle_files": len(expected) + 1,
    }


def build_release_descriptor(
    *,
    candidate_payload_root: str,
    bundle_sha256: str,
    ordered_membership_sha256: str,
    decision_semantic_sha256: str,
    builder_revision: str,
    builder_tracked_tree_sha256: str,
    git_version: str,
    source_input_sha256: Mapping[str, str],
    algorithm_versions: Mapping[str, str],
) -> dict[str, Any]:
    required_hashes = {
        "candidate_payload_root": candidate_payload_root,
        "bundle_sha256": bundle_sha256,
        "ordered_membership_sha256": ordered_membership_sha256,
        "decision_semantic_sha256": decision_semantic_sha256,
        "builder_tracked_tree_sha256": builder_tracked_tree_sha256,
    }
    if any(len(value) != 64 for value in required_hashes.values()):
        raise CandidateReleaseError("release descriptor requires SHA-256 identities")
    if len(builder_revision) != 40:
        raise CandidateReleaseError("release descriptor requires a full builder revision")
    if not source_input_sha256 or any(len(value) != 64 for value in source_input_sha256.values()):
        raise CandidateReleaseError("release descriptor requires source input checksums")
    if not algorithm_versions or any(not value for value in algorithm_versions.values()):
        raise CandidateReleaseError("release descriptor requires algorithm versions")
    return {
        "schema": RELEASE_SCHEMA,
        "status": "CANDIDATE_NOT_FROZEN",
        "candidate_payload_root": candidate_payload_root,
        "bundle_sha256": bundle_sha256,
        "ordered_membership_sha256": ordered_membership_sha256,
        "decision_semantic_sha256": decision_semantic_sha256,
        "builder_revision": builder_revision,
        "builder_tracked_tree_sha256": builder_tracked_tree_sha256,
        "dirty_tree": False,
        "git_version": git_version,
        "git_replace_policy": "IGNORE_REPLACE_REFS",
        "source_input_sha256": dict(sorted(source_input_sha256.items())),
        "algorithm_versions": dict(sorted(algorithm_versions.items())),
    }


def write_release_descriptor(path: str | Path, descriptor: dict[str, Any]) -> None:
    destination = Path(path)
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite release descriptor: {destination}")
    if descriptor.get("schema") != RELEASE_SCHEMA:
        raise CandidateReleaseError("cannot write an invalid release descriptor")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(descriptor, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def verify_release_descriptor(
    path: str | Path,
    *,
    candidate_payload_root: str,
    ordered_membership_sha256: str,
    decision_semantic_sha256: str,
) -> dict[str, Any]:
    source = Path(path)
    try:
        descriptor = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise CandidateReleaseError(f"cannot read release descriptor: {source}") from error
    if not isinstance(descriptor, dict) or descriptor.get("schema") != RELEASE_SCHEMA:
        raise CandidateReleaseError("invalid Candidate release descriptor")
    expected = {
        "candidate_payload_root": candidate_payload_root,
        "ordered_membership_sha256": ordered_membership_sha256,
        "decision_semantic_sha256": decision_semantic_sha256,
        "status": "CANDIDATE_NOT_FROZEN",
        "dirty_tree": False,
        "git_replace_policy": "IGNORE_REPLACE_REFS",
    }
    if any(descriptor.get(key) != value for key, value in expected.items()):
        raise CandidateReleaseError("release descriptor does not bind Candidate semantics")
    source_hashes = descriptor.get("source_input_sha256")
    algorithms = descriptor.get("algorithm_versions")
    if (
        not isinstance(source_hashes, dict)
        or not source_hashes
        or any(not isinstance(value, str) or len(value) != 64 for value in source_hashes.values())
        or not isinstance(algorithms, dict)
        or not algorithms
        or any(not isinstance(value, str) or not value for value in algorithms.values())
        or not isinstance(descriptor.get("bundle_sha256"), str)
        or len(descriptor["bundle_sha256"]) != 64
        or not isinstance(descriptor.get("builder_revision"), str)
        or len(descriptor["builder_revision"]) != 40
        or not isinstance(descriptor.get("builder_tracked_tree_sha256"), str)
        or len(descriptor["builder_tracked_tree_sha256"]) != 64
    ):
        raise CandidateReleaseError("release descriptor is structurally incomplete")
    return descriptor


__all__ = [
    "CandidateReleaseError",
    "PROVENANCE_FILENAME",
    "build_provenance_manifest",
    "build_release_descriptor",
    "candidate_payload_root",
    "canonical_json_sha256",
    "ordered_membership_sha256",
    "payload_inventory",
    "tracked_tree_sha256",
    "verify_candidate_payload",
    "verify_candidate_bundle",
    "verify_release_descriptor",
    "write_release_descriptor",
    "write_provenance_manifest",
]
