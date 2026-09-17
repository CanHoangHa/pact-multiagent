from __future__ import annotations

import hashlib

from artifact.scripts.run_resource_smoke_v2 import _canonical_lf_sha256


def test_manifest_checksum_uses_canonical_lf_bytes(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(b'{\r\n  "episode_id": "example"\r\n}\r\n')

    expected = hashlib.sha256(
        b'{\n  "episode_id": "example"\n}\n'
    ).hexdigest()

    assert _canonical_lf_sha256(manifest) == expected
