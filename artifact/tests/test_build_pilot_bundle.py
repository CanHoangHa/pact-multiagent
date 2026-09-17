from __future__ import annotations

import zipfile

from scripts.build_pilot_bundle import ZIP_EPOCH, build_bundle


def test_bundle_is_byte_stable_and_has_one_versioned_root(tmp_path):
    source = tmp_path / "pilot_manifests_v-test"
    source.mkdir()
    (source / "b.txt").write_bytes(b"b\n")
    (source / "a.txt").write_bytes(b"a\n")
    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"

    assert build_bundle(source, first) == build_bundle(source, second)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive:
        assert archive.namelist() == [
            "pilot_manifests_v-test/a.txt",
            "pilot_manifests_v-test/b.txt",
        ]
        assert {entry.date_time for entry in archive.infolist()} == {ZIP_EPOCH}
