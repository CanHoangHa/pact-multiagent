"""Verify that an OCI image archive matches a release manifest digest."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
from pathlib import Path
from typing import Any


_DIGEST_RE = re.compile(r"^sha256:([0-9a-f]{64})$")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest_hex(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a sha256 digest")
    match = _DIGEST_RE.fullmatch(value)
    if not match:
        raise ValueError(f"{field} must be a sha256:<64 lowercase hex> digest")
    return match.group(1)


def _json_bytes(payload: bytes, field: str) -> Any:
    try:
        return json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{field} is not valid JSON") from exc


def _archive_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _members(archive: tarfile.TarFile) -> dict[str, tarfile.TarInfo]:
    result: dict[str, tarfile.TarInfo] = {}
    for member in archive.getmembers():
        if member.name in result:
            raise ValueError(f"archive contains duplicate member {member.name!r}")
        if member.isfile():
            result[member.name] = member
    return result


def _read_member(
    archive: tarfile.TarFile, members: dict[str, tarfile.TarInfo], name: str
) -> bytes:
    member = members.get(name)
    if member is None:
        raise ValueError(f"archive is missing {name}")
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError(f"archive member {name} is not a readable file")
    with stream:
        return stream.read()


def _verify_blob(
    archive: tarfile.TarFile,
    members: dict[str, tarfile.TarInfo],
    descriptor: Any,
    field: str,
) -> tuple[str, bytes]:
    if not isinstance(descriptor, dict):
        raise ValueError(f"{field} must be an object")
    digest_hex = _digest_hex(descriptor.get("digest"), f"{field}.digest")
    name = f"blobs/sha256/{digest_hex}"
    payload = _read_member(archive, members, name)
    actual = _sha256(payload)
    if actual != digest_hex:
        raise ValueError(f"{field} blob SHA-256 mismatch: {actual} != {digest_hex}")
    size = descriptor.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size != len(payload):
        raise ValueError(f"{field} blob size mismatch")
    return f"sha256:{digest_hex}", payload


def verify_runtime_image_archive(
    archive_path: str | Path,
    expected_manifest_digest: str,
    expected_archive_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify OCI manifest, config, layers, and Docker-save compatibility manifest."""
    path = Path(archive_path)
    if not path.is_file():
        raise ValueError(f"archive does not exist: {path}")

    expected_hex = _digest_hex(expected_manifest_digest, "expected_manifest_digest")
    archive_sha = _archive_sha256(path)
    if expected_archive_sha256 is not None:
        expected_archive_sha256 = expected_archive_sha256.lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_archive_sha256):
            raise ValueError("expected_archive_sha256 must be 64 hexadecimal characters")
        if archive_sha != expected_archive_sha256:
            raise ValueError(
                f"archive SHA-256 mismatch: {archive_sha} != {expected_archive_sha256}"
            )

    try:
        archive = tarfile.open(path, mode="r:*")
    except (tarfile.TarError, OSError) as exc:
        raise ValueError(f"cannot read image archive: {exc}") from exc

    with archive:
        members = _members(archive)
        index = _json_bytes(_read_member(archive, members, "index.json"), "index.json")
        if not isinstance(index, dict) or index.get("schemaVersion") != 2:
            raise ValueError("index.json must be an OCI image index with schemaVersion 2")
        descriptors = index.get("manifests")
        if not isinstance(descriptors, list):
            raise ValueError("index.json manifests must be a list")
        matches = [
            descriptor
            for descriptor in descriptors
            if isinstance(descriptor, dict)
            and descriptor.get("digest") == f"sha256:{expected_hex}"
        ]
        if len(matches) != 1:
            raise ValueError(
                "index.json must contain exactly one descriptor for expected manifest "
                f"sha256:{expected_hex}"
            )

        manifest_digest, manifest_bytes = _verify_blob(
            archive, members, matches[0], "image manifest"
        )
        manifest = _json_bytes(manifest_bytes, "image manifest")
        if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 2:
            raise ValueError("image manifest must have schemaVersion 2")
        config_digest, _ = _verify_blob(
            archive, members, manifest.get("config"), "image config"
        )
        layer_descriptors = manifest.get("layers")
        if not isinstance(layer_descriptors, list):
            raise ValueError("image manifest layers must be a list")
        verified_layers = [
            _verify_blob(archive, members, descriptor, f"layer {index}")[0]
            for index, descriptor in enumerate(layer_descriptors)
        ]

        docker_manifest = _json_bytes(
            _read_member(archive, members, "manifest.json"), "manifest.json"
        )
        if not isinstance(docker_manifest, list):
            raise ValueError("manifest.json must be a Docker image manifest list")
        expected_config_path = f"blobs/sha256/{config_digest.removeprefix('sha256:')}"
        expected_layer_paths = [
            f"blobs/sha256/{digest.removeprefix('sha256:')}"
            for digest in verified_layers
        ]
        compatible = [
            entry
            for entry in docker_manifest
            if isinstance(entry, dict)
            and entry.get("Config") == expected_config_path
            and entry.get("Layers") == expected_layer_paths
        ]
        if len(compatible) != 1:
            raise ValueError(
                "manifest.json must contain exactly one entry whose Config and Layers "
                "match the selected OCI manifest"
            )

    return {
        "archive_path": str(path),
        "archive_sha256": archive_sha,
        "image_manifest_digest": manifest_digest,
        "image_config_digest": config_digest,
        "verified_layer_count": len(verified_layers),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--expected-manifest-digest", required=True)
    parser.add_argument("--expected-archive-sha256")
    args = parser.parse_args(argv)
    try:
        report = verify_runtime_image_archive(
            args.archive,
            args.expected_manifest_digest,
            expected_archive_sha256=args.expected_archive_sha256,
        )
    except (OSError, tarfile.TarError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
