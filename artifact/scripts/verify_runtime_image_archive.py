"""Verify that an OCI image archive matches a release manifest digest."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_DIGEST_RE = re.compile(r"^sha256:([0-9a-f]{64})$")
_OCI_INDEX_MEDIA_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
_OCI_MANIFEST_MEDIA_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}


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


def _descriptor_matches_platform(descriptor: Mapping[str, Any]) -> bool:
    platform = descriptor.get("platform")
    return not isinstance(platform, Mapping) or (
        platform.get("os") == "linux" and platform.get("architecture") == "amd64"
    )


def _index_descriptors(payload: bytes, field: str) -> list[dict[str, Any]]:
    value = _json_bytes(payload, field)
    if not isinstance(value, dict) or value.get("schemaVersion") != 2:
        raise ValueError(f"{field} must be an OCI index with schemaVersion 2")
    descriptors = value.get("manifests")
    if not isinstance(descriptors, list) or not all(
        isinstance(item, dict) for item in descriptors
    ):
        raise ValueError(f"{field}.manifests must be a list of descriptors")
    return descriptors


def _resolve_manifest(
    archive: tarfile.TarFile,
    members: dict[str, tarfile.TarInfo],
    root_descriptors: list[dict[str, Any]],
    *,
    expected_manifest_digest: str,
    expected_index_digest: str | None,
) -> tuple[str | None, str, bytes]:
    """Resolve a linux/amd64 manifest through an optional nested OCI index."""

    selected_index_digest: str | None = None
    candidates = root_descriptors
    if expected_index_digest is not None:
        index_matches = [
            item for item in root_descriptors if item.get("digest") == expected_index_digest
        ]
        if len(index_matches) != 1:
            raise ValueError(
                "index.json must contain exactly one descriptor for expected index "
                f"{expected_index_digest}"
            )
        selected_index_digest, index_bytes = _verify_blob(
            archive, members, index_matches[0], "image index"
        )
        candidates = _index_descriptors(index_bytes, "image index")

    direct = [
        item for item in candidates if item.get("digest") == expected_manifest_digest
    ]
    if len(direct) == 1:
        media_type = direct[0].get("mediaType")
        digest, payload = _verify_blob(archive, members, direct[0], "image manifest")
        if media_type in _OCI_INDEX_MEDIA_TYPES:
            # Compatibility with older locks that named the selected index as the
            # manifest digest.  The returned manifest digest is still the actual
            # linux/amd64 child, making the distinction visible to callers.
            selected_index_digest = digest
            nested = _index_descriptors(payload, "image index")
            platform_manifests = [
                item
                for item in nested
                if item.get("mediaType") in _OCI_MANIFEST_MEDIA_TYPES
                and _descriptor_matches_platform(item)
            ]
            if len(platform_manifests) != 1:
                raise ValueError(
                    "image index must contain exactly one linux/amd64 image manifest"
                )
            manifest_digest, manifest_bytes = _verify_blob(
                archive, members, platform_manifests[0], "image manifest"
            )
            return selected_index_digest, manifest_digest, manifest_bytes
        if media_type not in _OCI_MANIFEST_MEDIA_TYPES:
            raise ValueError(f"unsupported image manifest media type: {media_type!r}")
        if not _descriptor_matches_platform(direct[0]):
            raise ValueError("selected image manifest is not linux/amd64")
        return selected_index_digest, digest, payload
    if len(direct) > 1:
        raise ValueError("expected image manifest digest is ambiguous")

    # A new lock can record both the root index and its selected child.  For
    # robustness, find that child even when expected_index_digest was omitted.
    for descriptor in candidates:
        if descriptor.get("mediaType") not in _OCI_INDEX_MEDIA_TYPES:
            continue
        index_digest, index_bytes = _verify_blob(
            archive, members, descriptor, "image index"
        )
        nested = _index_descriptors(index_bytes, "image index")
        matches = [
            item
            for item in nested
            if item.get("digest") == expected_manifest_digest
            and item.get("mediaType") in _OCI_MANIFEST_MEDIA_TYPES
            and _descriptor_matches_platform(item)
        ]
        if len(matches) == 1:
            manifest_digest, manifest_bytes = _verify_blob(
                archive, members, matches[0], "image manifest"
            )
            return index_digest, manifest_digest, manifest_bytes
        if len(matches) > 1:
            raise ValueError("expected nested image manifest digest is ambiguous")
    raise ValueError(
        "archive does not contain the expected manifest for linux/amd64: "
        f"{expected_manifest_digest}"
    )


def verify_runtime_image_archive(
    archive_path: str | Path,
    expected_manifest_digest: str,
    expected_archive_sha256: str | None = None,
    expected_index_digest: str | None = None,
) -> dict[str, Any]:
    """Verify OCI manifest, config, layers, and Docker-save compatibility manifest."""
    path = Path(archive_path)
    if not path.is_file():
        raise ValueError(f"archive does not exist: {path}")

    expected_hex = _digest_hex(expected_manifest_digest, "expected_manifest_digest")
    if expected_index_digest is not None:
        _digest_hex(expected_index_digest, "expected_index_digest")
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
        if not all(isinstance(descriptor, dict) for descriptor in descriptors):
            raise ValueError("index.json manifests must contain only descriptors")
        image_index_digest, manifest_digest, manifest_bytes = _resolve_manifest(
            archive,
            members,
            descriptors,
            expected_manifest_digest=f"sha256:{expected_hex}",
            expected_index_digest=expected_index_digest,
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
        "image_index_digest": image_index_digest,
        "image_manifest_digest": manifest_digest,
        "image_config_digest": config_digest,
        "verified_layer_count": len(verified_layers),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--expected-manifest-digest", required=True)
    parser.add_argument("--expected-index-digest")
    parser.add_argument("--expected-archive-sha256")
    args = parser.parse_args(argv)
    try:
        report = verify_runtime_image_archive(
            args.archive,
            args.expected_manifest_digest,
            expected_archive_sha256=args.expected_archive_sha256,
            expected_index_digest=args.expected_index_digest,
        )
    except (OSError, tarfile.TarError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
