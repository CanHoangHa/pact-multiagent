from __future__ import annotations

import hashlib
import io
import json
import tarfile

import pytest

from artifact.scripts.verify_runtime_image_archive import verify_runtime_image_archive


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _add_bytes(archive: tarfile.TarFile, name: str, payload: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(payload)
    archive.addfile(info, io.BytesIO(payload))


def _write_archive(path, *, corrupt_config: bool = False) -> tuple[str, str]:
    config = json.dumps(
        {
            "architecture": "amd64",
            "os": "linux",
            "rootfs": {"type": "layers", "diff_ids": []},
        },
        separators=(",", ":"),
    ).encode()
    layer = b"layer bytes"
    config_digest = _digest(config)
    layer_digest = _digest(layer)
    manifest = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {
                "mediaType": "application/vnd.oci.image.config.v1+json",
                "digest": f"sha256:{config_digest}",
                "size": len(config),
            },
            "layers": [
                {
                    "mediaType": "application/vnd.oci.image.layer.v1.tar",
                    "digest": f"sha256:{layer_digest}",
                    "size": len(layer),
                }
            ],
        },
        separators=(",", ":"),
    ).encode()
    manifest_digest = _digest(manifest)
    index = json.dumps(
        {
            "schemaVersion": 2,
            "manifests": [
                {
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "digest": f"sha256:{manifest_digest}",
                    "size": len(manifest),
                }
            ],
        },
        separators=(",", ":"),
    ).encode()
    docker_manifest = json.dumps(
        [
            {
                "Config": f"blobs/sha256/{config_digest}",
                "RepoTags": ["example:test"],
                "Layers": [f"blobs/sha256/{layer_digest}"],
            }
        ],
        separators=(",", ":"),
    ).encode()

    with tarfile.open(path, "w") as archive:
        _add_bytes(archive, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _add_bytes(archive, "index.json", index)
        _add_bytes(archive, "manifest.json", docker_manifest)
        _add_bytes(archive, f"blobs/sha256/{manifest_digest}", manifest)
        config_blob = b"tampered" if corrupt_config else config
        _add_bytes(archive, f"blobs/sha256/{config_digest}", config_blob)
        _add_bytes(archive, f"blobs/sha256/{layer_digest}", layer)
    return f"sha256:{manifest_digest}", f"sha256:{config_digest}"


def _write_nested_archive(path) -> tuple[str, str, str]:
    config = b'{"architecture":"amd64","os":"linux"}'
    layer = b"nested layer"
    config_digest = _digest(config)
    layer_digest = _digest(layer)
    manifest = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {
                "mediaType": "application/vnd.oci.image.config.v1+json",
                "digest": f"sha256:{config_digest}",
                "size": len(config),
            },
            "layers": [
                {
                    "mediaType": "application/vnd.oci.image.layer.v1.tar",
                    "digest": f"sha256:{layer_digest}",
                    "size": len(layer),
                }
            ],
        },
        separators=(",", ":"),
    ).encode()
    manifest_digest = _digest(manifest)
    attestation = b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json"}'
    attestation_digest = _digest(attestation)
    nested_index = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [
                {
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "digest": f"sha256:{manifest_digest}",
                    "size": len(manifest),
                    "platform": {"os": "linux", "architecture": "amd64"},
                },
                {
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "digest": f"sha256:{attestation_digest}",
                    "size": len(attestation),
                    "platform": {"os": "unknown", "architecture": "unknown"},
                },
            ],
        },
        separators=(",", ":"),
    ).encode()
    index_digest = _digest(nested_index)
    root_index = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [
                {
                    "mediaType": "application/vnd.oci.image.index.v1+json",
                    "digest": f"sha256:{index_digest}",
                    "size": len(nested_index),
                }
            ],
        },
        separators=(",", ":"),
    ).encode()
    docker_manifest = json.dumps(
        [
            {
                "Config": f"blobs/sha256/{config_digest}",
                "RepoTags": ["example:nested"],
                "Layers": [f"blobs/sha256/{layer_digest}"],
            }
        ],
        separators=(",", ":"),
    ).encode()
    with tarfile.open(path, "w") as archive:
        _add_bytes(archive, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _add_bytes(archive, "index.json", root_index)
        _add_bytes(archive, "manifest.json", docker_manifest)
        _add_bytes(archive, f"blobs/sha256/{index_digest}", nested_index)
        _add_bytes(archive, f"blobs/sha256/{manifest_digest}", manifest)
        _add_bytes(archive, f"blobs/sha256/{attestation_digest}", attestation)
        _add_bytes(archive, f"blobs/sha256/{config_digest}", config)
        _add_bytes(archive, f"blobs/sha256/{layer_digest}", layer)
    return (
        f"sha256:{index_digest}",
        f"sha256:{manifest_digest}",
        f"sha256:{config_digest}",
    )


def test_verifies_manifest_digest_separately_from_config_digest(tmp_path) -> None:
    archive = tmp_path / "image.tar"
    manifest_digest, config_digest = _write_archive(archive)

    report = verify_runtime_image_archive(archive, manifest_digest)

    assert report["image_manifest_digest"] == manifest_digest
    assert report["image_config_digest"] == config_digest
    assert report["image_manifest_digest"] != report["image_config_digest"]
    assert report["verified_layer_count"] == 1


def test_rejects_archive_without_expected_manifest_digest(tmp_path) -> None:
    archive = tmp_path / "image.tar"
    _write_archive(archive)

    with pytest.raises(ValueError, match="expected manifest"):
        verify_runtime_image_archive(archive, f"sha256:{'f' * 64}")


def test_rejects_corrupt_config_blob(tmp_path) -> None:
    archive = tmp_path / "image.tar"
    manifest_digest, _ = _write_archive(archive, corrupt_config=True)

    with pytest.raises(ValueError, match="image config blob SHA-256 mismatch"):
        verify_runtime_image_archive(archive, manifest_digest)


def test_can_bind_the_archive_byte_checksum(tmp_path) -> None:
    archive = tmp_path / "image.tar"
    manifest_digest, _ = _write_archive(archive)

    with pytest.raises(ValueError, match="archive SHA-256 mismatch"):
        verify_runtime_image_archive(archive, manifest_digest, "0" * 64)


def test_resolves_linux_amd64_manifest_through_nested_index(tmp_path) -> None:
    archive = tmp_path / "nested-image.tar"
    index_digest, manifest_digest, config_digest = _write_nested_archive(archive)

    report = verify_runtime_image_archive(
        archive,
        manifest_digest,
        expected_index_digest=index_digest,
    )

    assert report["image_index_digest"] == index_digest
    assert report["image_manifest_digest"] == manifest_digest
    assert report["image_config_digest"] == config_digest


def test_legacy_index_digest_is_not_reported_as_manifest(tmp_path) -> None:
    archive = tmp_path / "nested-image.tar"
    index_digest, manifest_digest, _ = _write_nested_archive(archive)

    report = verify_runtime_image_archive(archive, index_digest)

    assert report["image_index_digest"] == index_digest
    assert report["image_manifest_digest"] == manifest_digest
